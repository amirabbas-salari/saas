import uuid
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, IntegrityError
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.catalog.models import Feature
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.policy import grant_status
from apps.entitlements.selectors import active_grants, sections_for
from apps.entitlements.services import (
    assign_seat,
    can_use_feature,
    provision_grant,
    provision_grant_as_operator,
    release_seat,
    revoke_grant,
    revoke_grant_as_operator,
)
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Membership
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


@pytest.fixture
def params(org, feature):
    start = timezone.now()
    return dict(
        organization_id=org.pk,
        feature=feature,
        reference="manual:new",
        seat_limit=2,
        starts_at=start,
        ends_at=start + timedelta(days=30),
    )


def access_url(org, feature):
    return reverse("feature-access", args=[org.pk, feature.pk])


def counts():
    return FeatureGrant.objects.count(), AuditEntry.objects.count(), OutboxEvent.objects.count()


def test_operator_provision_and_revoke_are_audited_idempotently(platform_operator, params):
    before = counts()
    grant = provision_grant_as_operator(actor=platform_operator, **params)
    assert not SeatAssignment.objects.exists()
    event = OutboxEvent.objects.get(event_type="entitlement.provisioned")
    assert event.payload["feature_id"] == str(grant.feature_id)
    assert event.payload["seat_limit"] == 2 and "reference" not in event.payload
    audit = AuditEntry.objects.get(action="entitlement.provisioned")
    assert audit.actor_id == platform_operator.pk
    assert counts() == tuple(value + 1 for value in before)
    same = provision_grant_as_operator(actor=platform_operator, **params)
    assert same.pk == grant.pk and counts() == tuple(value + 1 for value in before)
    revoked = revoke_grant_as_operator(
        actor=platform_operator, organization_id=grant.organization_id, grant_id=grant.pk
    )
    revoked_at = revoked.revoked_at
    revoke_grant_as_operator(
        actor=platform_operator, organization_id=grant.organization_id, grant_id=grant.pk
    )
    replay = provision_grant_as_operator(actor=platform_operator, **params)
    assert replay.revoked_at == revoked_at
    assert AuditEntry.objects.get(action="entitlement.revoked").actor_id == platform_operator.pk
    assert OutboxEvent.objects.filter(event_type="entitlement.revoked").count() == 1


@pytest.mark.parametrize("actor_kind", ["anonymous", "owner", "staff", "inactive", "nonstaff_perm"])
def test_central_write_requires_active_staff_and_permission(owner, params, actor_kind):
    actor = owner
    if actor_kind == "anonymous":
        actor = AnonymousUser()
    elif actor_kind in {"staff", "inactive"}:
        owner.is_staff = True
        if actor_kind == "inactive":
            owner.is_active = False
            owner.is_superuser = True
        owner.save()
    elif actor_kind == "nonstaff_perm":
        owner.user_permissions.add(Permission.objects.get(codename="manage_entitlements"))
    before = counts()
    with pytest.raises(PermissionDenied):
        provision_grant_as_operator(actor=actor, **params)
    with pytest.raises(PermissionDenied):
        revoke_grant_as_operator(
            actor=actor, organization_id=params["organization_id"], grant_id=uuid.uuid4()
        )
    assert counts() == before


def test_delegated_central_permission_does_not_require_membership(outsider, params):
    outsider.is_staff = True
    outsider.save()
    outsider.user_permissions.add(Permission.objects.get(codename="manage_entitlements"))
    grant = provision_grant_as_operator(actor=outsider, **params)
    assert grant.pk
    assert not Membership.objects.filter(user=outsider).exists()
    revoke_grant_as_operator(
        actor=outsider, organization_id=grant.organization_id, grant_id=grant.pk
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("reference", None),
        ("reference", ""),
        ("reference", " "),
        ("reference", " trailing "),
        ("reference", "a" * 161),
        ("reference", "x\x00y"),
        ("reference", 1),
        ("seat_limit", True),
        ("seat_limit", False),
        ("seat_limit", 0),
        ("seat_limit", -1),
        ("seat_limit", 1.5),
        ("seat_limit", "2"),
        ("seat_limit", None),
        ("seat_limit", 2147483648),
        ("starts_at", None),
        ("starts_at", "2026-11-30T00:00:00Z"),
        ("starts_at", datetime(2026, 11, 30)),
        ("ends_at", None),
        ("ends_at", datetime(2026, 12, 1)),
        ("feature", None),
    ],
)
def test_invalid_internal_provision_inputs_have_no_side_effects(params, field, value):
    before = counts()
    with pytest.raises(DomainError) as error:
        provision_grant(**{**params, field: value})
    assert error.value.code == "invalid_grant" and error.value.status == 400
    assert counts() == before


def test_invalid_period_and_unsaved_feature(params):
    for replacement in (
        {"ends_at": params["starts_at"]},
        {"ends_at": params["starts_at"] - timedelta(seconds=1)},
        {"feature": Feature(code="unsaved", name="Unsaved")},
    ):
        with pytest.raises(DomainError):
            provision_grant(**{**params, **replacement})


def test_reference_conflict_across_organizations(params, platform_operator, outsider):
    first = provision_grant(**params)
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    before = counts()
    with pytest.raises(DomainError) as error:
        provision_grant(**{**params, "organization_id": other.pk})
    assert error.value.code == "reference_conflict" and counts() == before
    assert FeatureGrant.objects.get().pk == first.pk


def test_second_reference_never_replaces_even_revoked_grant(params):
    grant = provision_grant(**params)
    for revoke in (False, True):
        if revoke:
            revoke_grant(organization_id=grant.organization_id, grant_id=grant.pk)
        with pytest.raises(DomainError) as error:
            provision_grant(**{**params, "reference": "new-reference"})
        assert error.value.code == "grant_exists"
    assert FeatureGrant.objects.count() == 1


def test_unrelated_database_integrity_error_is_not_masked(params):
    before = counts()
    with patch(
        "apps.entitlements.services.FeatureGrant.objects.create",
        side_effect=IntegrityError("other"),
    ):
        with pytest.raises(IntegrityError):
            provision_grant(**params)
    assert counts() == before


@pytest.mark.parametrize("operation", ["provision", "revoke", "assign", "release"])
def test_event_failure_rolls_back_entitlement_operations(params, owner, operation):
    grant = provision_grant(**params) if operation != "provision" else None
    if operation == "release":
        assign_seat(
            actor=owner, organization_id=grant.organization_id, grant_id=grant.pk, user_id=owner.pk
        )
    before = counts()
    with patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            if operation == "provision":
                provision_grant(**params)
            elif operation == "revoke":
                revoke_grant(organization_id=grant.organization_id, grant_id=grant.pk)
            else:
                function = assign_seat if operation == "assign" else release_seat
                function(
                    actor=owner,
                    organization_id=grant.organization_id,
                    grant_id=grant.pk,
                    user_id=owner.pk,
                )
    assert counts() == before
    if grant:
        grant.refresh_from_db()
        assert grant.revoked_at is None
    assert SeatAssignment.objects.count() == (1 if operation == "release" else 0)


def test_boundaries_are_consistent_between_policy_query_gate_and_api(
    client, owner, org, grant, feature
):
    assign_seat(actor=owner, organization_id=org.pk, grant_id=grant.pk, user_id=owner.pk)
    for at, expected in [
        (grant.starts_at - timedelta(microseconds=1), "scheduled"),
        (grant.starts_at, "active"),
        (grant.ends_at - timedelta(microseconds=1), "active"),
        (grant.ends_at, "expired"),
    ]:
        with patch("django.utils.timezone.now", return_value=at):
            assert grant_status(grant) == expected
            assert active_grants(FeatureGrant.objects.all()).exists() == (expected == "active")
            assert can_use_feature(
                user=owner, organization_id=org.pk, product_code="hiflow", feature_code="projects"
            ) == (expected == "active")
            detail = client.get(reverse("grant", args=[org.pk, grant.pk]))
            assert detail.data["status"] == expected
            access = client.get(access_url(org, feature))
            assert access.data["can_access"] == (expected == "active")
            assert access.data["reason"] == ("allowed" if expected == "active" else expected)
    grant.revoked_at = grant.starts_at - timedelta(days=1)
    grant.save()
    assert grant_status(grant, at=grant.starts_at) == "revoked"


def test_detail_capacity_and_reference_not_exposed(client, owner, org, grant):
    url = reverse("grant", args=[org.pk, grant.pk])
    data = client.get(url).data
    assert data["seats_used"] == 0 and data["seats_available"] == 1 and data["status"] == "active"
    assert "provision_reference" not in data
    assign_seat(actor=owner, organization_id=org.pk, grant_id=grant.pk, user_id=owner.pk)
    data = client.get(url).data
    assert data["seats_used"] == 1 and data["seats_available"] == 0
    revoke_grant(organization_id=org.pk, grant_id=grant.pk)
    data = client.get(url).data
    assert data["seats_used"] == 1 and data["seats_available"] == 0 and data["status"] == "revoked"
    assert "status" not in client.get(reverse("grants", args=[org.pk])).data["results"][0]


def test_access_is_own_snapshot_not_arbitrary_user(
    client, owner, org, member, membership, grant, feature
):
    url = access_url(org, feature)
    assert client.get(url).data["reason"] == "seat_required"
    assign_seat(actor=owner, organization_id=org.pk, grant_id=grant.pk, user_id=member.pk)
    assert client.get(url, {"user_id": str(member.pk)}).data["reason"] == "seat_required"
    client.force_authenticate(member)
    assert client.get(url).data["reason"] == "allowed"
    assert client.get(reverse("grant", args=[org.pk, grant.pk])).status_code == 403
    assert "no-store" in client.get(url)["Cache-Control"]


def test_existing_unlicensed_and_unknown_features(client, org, feature):
    response = client.get(access_url(org, feature))
    assert response.status_code == 200
    assert response.data == {
        "feature_id": str(feature.pk),
        "licensed": False,
        "assigned": False,
        "can_access": False,
        "reason": "unlicensed",
    }
    assert client.get(reverse("feature-access", args=[org.pk, uuid.uuid4()])).status_code == 404


@pytest.mark.parametrize(
    "identity", ["anonymous", "outsider", "superuser", "inactive_member", "inactive_user"]
)
def test_read_is_tenant_safe_without_central_bypass(
    client, owner, outsider, platform_operator, org, grant, feature, identity
):
    actor = owner
    if identity == "anonymous":
        actor = None
    elif identity == "outsider":
        actor = outsider
    elif identity == "superuser":
        actor = platform_operator
    elif identity == "inactive_member":
        Membership.objects.filter(user=owner).update(is_active=False)
    elif identity == "inactive_user":
        owner.is_active = False
        owner.save()
    client.force_authenticate(actor)
    for url in [reverse("grant", args=[org.pk, grant.pk]), access_url(org, feature)]:
        response = client.get(url)
        assert response.status_code == (403 if identity == "anonymous" else 404)
        assert "no-store" in response["Cache-Control"]


def test_grant_detail_cannot_use_other_organization_id(
    client, owner, outsider, platform_operator, org, grant
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    Membership.objects.create(user=owner, organization=other, role="owner")
    assert client.get(reverse("grant", args=[other.pk, grant.pk])).status_code == 404
    assert client.get(reverse("grant", args=[org.pk, uuid.uuid4()])).status_code == 404


def test_can_use_feature_checks_database_user_state_not_stale_object(owner, org, grant):
    assign_seat(actor=owner, organization_id=org.pk, grant_id=grant.pk, user_id=owner.pk)
    type(owner).objects.filter(pk=owner.pk).update(is_active=False)
    assert owner.is_active  # Old in-memory object must not authorize the disabled identity.
    assert not can_use_feature(
        user=owner, organization_id=org.pk, product_code="hiflow", feature_code="projects"
    )


def test_database_outage_never_grants_access(owner, org):
    with patch("apps.entitlements.services.Membership.objects.filter", side_effect=DatabaseError):
        with pytest.raises(DatabaseError):
            can_use_feature(
                user=owner, organization_id=org.pk, product_code="hiflow", feature_code="projects"
            )


def test_new_routes_are_read_only(client, org, grant, feature):
    for url in [reverse("grant", args=[org.pk, grant.pk]), access_url(org, feature)]:
        for method in ("post", "put", "patch", "delete"):
            assert getattr(client, method)(url, {}, format="json").status_code == 405


def test_real_session_seat_mutations_require_csrf(owner, org, grant):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("seat", args=[org.pk, grant.pk, owner.pk])
    assert browser.put(url).status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    assert browser.put(url, HTTP_X_CSRFTOKEN=token).status_code == 200
    assert browser.delete(url).status_code == 403
    assert browser.delete(url, HTTP_X_CSRFTOKEN=token).status_code == 204


def test_sections_query_count_does_not_scale_with_features(
    owner, org, grant, django_assert_num_queries
):
    for index in range(12):
        feature = Feature.objects.create(product=grant.feature.product, code=f"f{index}", name="F")
        provision_grant(
            organization_id=org.pk,
            feature=feature,
            reference=f"manual:{index}",
            seat_limit=1,
            starts_at=grant.starts_at,
            ends_at=grant.ends_at,
        )
    # Membership + permission overrides + all features/products/own assignment flags.
    with django_assert_num_queries(3):
        sections = sections_for(user=owner, organization_id=org.pk)
        assert len(sections[0]["features"]) == 13


def command_args(params, actor):
    return [
        "--operator",
        actor.username,
        "--organization",
        str(params["organization_id"]),
        "--feature",
        str(params["feature"].pk),
        "--reference",
        params["reference"],
        "--seat-limit",
        str(params["seat_limit"]),
        "--starts-at",
        params["starts_at"].isoformat(),
        "--ends-at",
        params["ends_at"].isoformat(),
    ]


def test_cli_provision_replay_revoke(params, platform_operator):
    output = StringIO()
    for _ in range(2):
        call_command(
            "provision_entitlement", *command_args(params, platform_operator), stdout=output
        )
    grant = FeatureGrant.objects.get()
    assert "No payment verified; no seat assigned" in output.getvalue()
    assert AuditEntry.objects.filter(action="entitlement.provisioned").count() == 1
    for _ in range(2):
        call_command(
            "revoke_entitlement",
            "--operator",
            platform_operator.username,
            "--organization",
            str(grant.organization_id),
            "--grant",
            str(grant.pk),
            stdout=output,
        )
    assert AuditEntry.objects.filter(action="entitlement.revoked").count() == 1
    assert not SeatAssignment.objects.exists()


@pytest.mark.parametrize(
    "flag,value",
    [
        ("--starts-at", "not-a-date"),
        ("--starts-at", "2026-11-30T00:00:00"),
        ("--ends-at", "2026-99-99T00:00:00Z"),
        ("--organization", "not-a-uuid"),
        ("--feature", str(uuid.uuid4())),
        ("--organization", str(uuid.uuid4())),
        ("--seat-limit", "0"),
        ("--seat-limit", "1.2"),
        ("--operator", "unknown"),
    ],
)
def test_cli_invalid_inputs(params, platform_operator, flag, value):
    args = command_args(params, platform_operator)
    args[args.index(flag) + 1] = value
    before = counts()
    with pytest.raises(CommandError):
        call_command("provision_entitlement", *args)
    assert counts() == before


def test_cli_unauthorized_and_missing_revoke_target(params, owner, platform_operator):
    with pytest.raises(CommandError, match="manage_entitlements"):
        call_command("provision_entitlement", *command_args(params, owner))
    with pytest.raises(CommandError):
        call_command(
            "revoke_entitlement",
            "--operator",
            platform_operator.username,
            "--organization",
            str(params["organization_id"]),
            "--grant",
            str(uuid.uuid4()),
        )


def test_revoke_wrong_scope_has_no_effect(params, platform_operator, outsider):
    grant = provision_grant(**params)
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    with pytest.raises(Http404):
        revoke_grant_as_operator(
            actor=platform_operator, organization_id=other.pk, grant_id=grant.pk
        )
    grant.refresh_from_db()
    assert grant.revoked_at is None


def test_demo_operator_missing_entitlement_permission_rolls_back_everything(
    owner, monkeypatch, settings
):
    from django.contrib.auth import get_user_model

    from apps.catalog.models import CatalogChange, Product
    from apps.organizations.models import Organization

    settings.DEBUG = True
    owner.is_staff = True
    owner.save()
    owner.user_permissions.add(
        *Permission.objects.filter(codename__in=["provision_organization", "manage_catalog"])
    )
    monkeypatch.setattr(
        "apps.organizations.management.commands.bootstrap_demo.getpass",
        lambda prompt: "demo-password-12345",
    )
    with pytest.raises(CommandError, match="manage_entitlements"):
        call_command("bootstrap_demo", operator=owner.username, stdout=StringIO())
    assert not get_user_model().objects.filter(username__startswith="demo-owner").exists()
    assert not Organization.objects.exists()
    assert not Product.objects.exists() and not CatalogChange.objects.exists()
    assert counts() == (0, 0, 0)
