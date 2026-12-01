from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.services import assign_seat, can_use_feature, provision_grant
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Membership, MembershipPermission, Organization
from apps.organizations.policy import ALL_PERMISSIONS, ROLE_PERMISSIONS
from apps.organizations.selectors import effective_permissions, membership_for
from apps.organizations.services import (
    accept_invitation,
    change_membership,
    create_organization,
    invite_existing_user,
    set_membership_access,
)
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def set_access(owner, org, membership, role="member", overrides=None):
    return set_membership_access(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role=role,
        overrides=overrides or {},
    )


def test_no_membership_allows_only_account_and_onboarding(client, owner, feature):
    assert client.get(reverse("me")).status_code == 200
    response = client.get(reverse("accounts:organizations"))
    assert response.status_code == 200 and response.data["count"] == 0
    assert client.get(reverse("organizations")).data["count"] == 0
    assert client.get(reverse("products")).status_code == 403
    assert client.post(reverse("organizations"), {"name": "Self signup"}).status_code == 405
    assert not Organization.objects.exists()


def test_invitation_is_the_member_onboarding_path(client, owner, outsider, org, feature):
    _, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=outsider.id)
    client.force_authenticate(outsider)
    assert client.get(reverse("products")).status_code == 403
    assert client.post(reverse("invitation-accept"), {"token": token}).status_code == 200
    response = client.get(reverse("accounts:organizations"))
    assert response.data["count"] == 1
    assert response.data["results"][0]["permissions"] == ["sections.view"]
    assert client.get(reverse("products")).status_code == 200
    assert not SeatAssignment.objects.exists()


def test_ordinary_or_unprivileged_staff_cannot_provision(owner):
    for is_staff in [False, True]:
        owner.is_staff = is_staff
        owner.save()
        with pytest.raises(PermissionDenied):
            create_organization(actor=owner, owner=owner, name="No")
    assert not Organization.objects.exists()


def test_explicit_central_permission_provisions_owner_without_joining_operator(owner, outsider):
    outsider.is_staff = True
    outsider.save()
    outsider.user_permissions.add(Permission.objects.get(codename="provision_organization"))
    org = create_organization(actor=outsider, owner=owner, name="Provisioned")
    assert Membership.objects.get(organization=org).user_id == owner.id
    assert Membership.objects.get(organization=org).role == "owner"
    assert OutboxEvent.objects.get(organization=org).event_type == "organization.created"


def test_inactive_initial_owner_rejected(owner, platform_operator):
    owner.is_active = False
    owner.save()
    with pytest.raises(DomainError) as exc:
        create_organization(actor=platform_operator, owner=owner, name="No")
    assert exc.value.code == "inactive_owner"


def test_provision_command_enforces_operator_permission(owner, platform_operator):
    output = StringIO()
    call_command(
        "provision_organization",
        operator=platform_operator.username,
        owner=owner.username,
        name="Managed",
        stdout=output,
    )
    assert Organization.objects.get(name="Managed")
    assert "Organization:" in output.getvalue()
    with pytest.raises(CommandError):
        call_command(
            "provision_organization", operator=owner.username, owner=owner.username, name="No"
        )
    assert Organization.objects.count() == 1


@pytest.mark.parametrize("role", list(ROLE_PERMISSIONS))
def test_role_presets_are_enforced_on_existing_read_routes(
    client, owner, org, member, membership, grant, role
):
    set_access(owner, org, membership, role=role)
    client.force_authenticate(member)
    routes = [
        (reverse("memberships", args=[org.id]), "members.view"),
        (reverse("audit", args=[org.id]), "audit.view"),
        (reverse("grants", args=[org.id]), "seats.view"),
        (reverse("seats", args=[org.id, grant.id]), "seats.view"),
        (reverse("sections", args=[org.id]), "sections.view"),
        (reverse("access-options", args=[org.id]), "access.manage"),
    ]
    for url, permission in routes:
        assert client.get(url).status_code == (200 if permission in ROLE_PERMISSIONS[role] else 403)


def test_allow_and_deny_overrides_apply_to_real_apis_and_services(
    client, owner, org, member, membership, outsider
):
    set_access(owner, org, membership, role="admin", overrides={"members.invite": False})
    client.force_authenticate(member)
    assert (
        client.post(
            reverse("invitations", args=[org.id]), {"user_id": str(outsider.id)}
        ).status_code
        == 403
    )
    with pytest.raises(PermissionDenied):
        invite_existing_user(actor=member, organization_id=org.id, user_id=outsider.id)
    set_access(owner, org, membership, overrides={"audit.view": True})
    assert client.get(reverse("audit", args=[org.id])).status_code == 200
    assert client.get(reverse("memberships", args=[org.id])).status_code == 403


def test_same_user_has_independent_roles_and_overrides_per_organization(
    client, owner, outsider, org, platform_operator
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Second")
    other_membership = Membership.objects.create(organization=other, user=owner)
    set_access(outsider, other, other_membership, overrides={"sections.view": False})
    assert client.get(reverse("memberships", args=[org.id])).status_code == 200
    assert client.get(reverse("memberships", args=[other.id])).status_code == 403
    assert client.get(reverse("sections", args=[other.id])).status_code == 403
    context = client.get(reverse("accounts:organizations"))
    assert "no-store" in context["Cache-Control"]
    contexts = {item["organization_id"]: item for item in context.data["results"]}
    assert set(contexts[str(org.id)]["permissions"]) == ALL_PERMISSIONS
    assert contexts[str(other.id)]["permissions"] == []
    assert contexts[str(other.id)]["role"] == "member"


def test_staff_flags_do_not_override_tenant_permissions(client, platform_operator, org):
    client.force_authenticate(platform_operator)
    assert client.get(reverse("memberships", args=[org.id])).status_code == 404
    assert client.get(reverse("products")).status_code == 403
    membership = Membership.objects.create(organization=org, user=platform_operator)
    assert client.get(reverse("memberships", args=[org.id])).status_code == 403
    assert effective_permissions(membership) == {"sections.view"}


def test_access_replacement_is_idempotent_and_unknown_fields_rejected(
    client, owner, org, membership
):
    url = reverse("membership-access", args=[org.id, membership.id])
    data = {"role": "auditor", "overrides": {"sections.view": False}}
    response = client.put(url, data, format="json")
    assert response.status_code == 200
    assert response.data["effective_permissions"] == ["audit.view"]
    count = OutboxEvent.objects.count()
    assert client.put(url, data, format="json").status_code == 200
    assert OutboxEvent.objects.count() == count
    assert client.get(url).data["overrides"] == {"sections.view": False}
    assert client.put(url, {**data, "is_superuser": True}, format="json").status_code == 400


@pytest.mark.parametrize("overrides", [{"unknown": True}, {"seats.manage": "nonsense"}, []])
def test_invalid_override_payload_rejected_without_changes(client, org, membership, overrides):
    response = client.put(
        reverse("membership-access", args=[org.id, membership.id]),
        {"role": "member", "overrides": overrides},
        format="json",
    )
    assert response.status_code == 400
    assert not MembershipPermission.objects.exists()


def test_owner_cannot_lose_authority_via_override_or_last_owner_demotion(client, owner, org):
    target = Membership.objects.get(organization=org, user=owner)
    url = reverse("membership-access", args=[org.id, target.id])
    assert (
        client.put(
            url, {"role": "owner", "overrides": {"access.manage": False}}, format="json"
        ).status_code
        == 400
    )
    assert client.put(url, {"role": "member", "overrides": {}}, format="json").status_code == 409
    assert effective_permissions(target) == ALL_PERMISSIONS


def test_delegated_manager_cannot_self_escalate_promote_owner_or_grant_unheld_permissions(
    owner, org, member, membership, outsider
):
    target = Membership.objects.create(organization=org, user=outsider)
    set_access(owner, org, membership, overrides={"access.manage": True, "audit.view": True})
    for target_id, role, overrides in [
        (membership.id, "member", {"access.manage": True, "seats.manage": True}),
        (target.id, "owner", {}),
        (target.id, "admin", {}),
        (target.id, "member", {"seats.manage": True}),
    ]:
        with pytest.raises(PermissionDenied):
            set_membership_access(
                actor=member,
                organization_id=org.id,
                membership_id=target_id,
                role=role,
                overrides=overrides,
            )
    set_membership_access(
        actor=member,
        organization_id=org.id,
        membership_id=target.id,
        role="member",
        overrides={"audit.view": True},
    )
    assert effective_permissions(target) == {"sections.view", "audit.view"}


def test_delegated_member_manager_cannot_suspend_stronger_peer(
    owner, org, member, membership, outsider
):
    target = Membership.objects.create(organization=org, user=outsider)
    set_access(owner, org, membership, role="member_manager")
    set_access(owner, org, target, overrides={"access.manage": True})
    with pytest.raises(PermissionDenied):
        change_membership(
            actor=member,
            organization_id=org.id,
            membership_id=target.id,
            role="member",
            is_active=False,
        )
    target.refresh_from_db()
    assert target.is_active


def test_inviter_can_invite_but_not_assign_seats(owner, org, member, membership, outsider, grant):
    set_access(owner, org, membership, role="member_manager")
    _, token = invite_existing_user(actor=member, organization_id=org.id, user_id=outsider.id)
    assert accept_invitation(actor=outsider, token=token).role == "member"
    with pytest.raises(PermissionDenied):
        assign_seat(actor=member, organization_id=org.id, grant_id=grant.id, user_id=outsider.id)


def test_suspend_clears_overrides_and_seats_reactivation_requires_fresh_invitation(
    owner, org, member, membership, grant
):
    set_access(owner, org, membership, overrides={"audit.view": True})
    assign_seat(actor=owner, organization_id=org.id, grant_id=grant.id, user_id=member.id)
    change_membership(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="member",
        is_active=False,
    )
    assert not MembershipPermission.objects.exists()
    assert not SeatAssignment.objects.exists()
    with pytest.raises(DomainError) as exc:
        change_membership(
            actor=owner,
            organization_id=org.id,
            membership_id=membership.id,
            role="member",
            is_active=True,
        )
    assert exc.value.code == "invitation_required"
    _, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    accepted = accept_invitation(actor=member, token=token)
    assert effective_permissions(accepted) == {"sections.view"}
    assert not SeatAssignment.objects.exists()


def test_cross_org_access_edit_is_404(client, owner, org, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    target = Membership.objects.get(organization=other, user=outsider)
    response = client.put(
        reverse("membership-access", args=[org.id, target.id]),
        {"role": "member", "overrides": {}},
        format="json",
    )
    assert response.status_code == 404
    target.refresh_from_db()
    assert target.role == "owner"


def test_permission_change_and_event_roll_back_together(owner, org, membership, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("outbox down")

    monkeypatch.setattr(OutboxEvent.objects, "create", fail)
    with pytest.raises(RuntimeError):
        set_access(owner, org, membership, role="auditor", overrides={"members.view": True})
    membership.refresh_from_db()
    assert membership.role == "member"
    assert not MembershipPermission.objects.exists()


def test_unknown_and_duplicate_permission_rows_rejected_by_database(membership):
    with pytest.raises(IntegrityError), transaction.atomic():
        MembershipPermission.objects.create(membership=membership, code="unknown", is_allowed=True)
    MembershipPermission.objects.create(membership=membership, code="audit.view", is_allowed=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        MembershipPermission.objects.create(
            membership=membership, code="audit.view", is_allowed=False
        )


def test_organization_sections_are_licensed_products_not_automatic_user_access(
    client, owner, org, grant, feature
):
    from apps.catalog.models import Product

    Product.objects.create(code="unlicensed", name="Not installed")
    response = client.get(reverse("sections", args=[org.id]))
    assert response.status_code == 200
    assert len(response.data) == 1 and response.data[0]["code"] == "hiflow"
    assert response.data[0]["can_access"] is False  # Owner still needs a seat.
    assert response.data[0]["features"][0]["licensed"] is True
    assign_seat(actor=owner, organization_id=org.id, grant_id=grant.id, user_id=owner.id)
    assert client.get(reverse("sections", args=[org.id])).data[0]["can_access"] is True
    FeatureGrant.objects.filter(pk=grant.id).update(revoked_at=timezone.now())
    assert client.get(reverse("sections", args=[org.id])).data[0]["can_access"] is False
    assert not can_use_feature(
        user=owner, organization_id=org.id, product_code="hiflow", feature_code="projects"
    )


def test_product_manager_can_allocate_but_does_not_gain_product_access(
    client, owner, org, member, membership, grant
):
    set_access(owner, org, membership, role="product_manager")
    client.force_authenticate(member)
    response = client.put(reverse("seat", args=[org.id, grant.id, owner.id]))
    assert response.status_code == 200
    assert client.get(reverse("sections", args=[org.id])).data[0]["can_access"] is False
    assert not can_use_feature(
        user=member, organization_id=org.id, product_code="hiflow", feature_code="projects"
    )


def test_multi_feature_section_aggregates_only_current_users_assignments(client, owner, org, grant):
    from apps.catalog.models import Feature

    feature = Feature.objects.create(product=grant.feature.product, code="reports", name="Reports")
    provision_grant(
        organization_id=org.id,
        feature=feature,
        reference="second-feature",
        seat_limit=1,
        starts_at=grant.starts_at,
        ends_at=grant.ends_at,
    )
    assign_seat(actor=owner, organization_id=org.id, grant_id=grant.id, user_id=owner.id)
    section = client.get(reverse("sections", args=[org.id])).data[0]
    assert section["can_access"] is True
    assert len(section["features"]) == 2
    statuses = {item["code"]: item["can_access"] for item in section["features"]}
    assert statuses == {"projects": True, "reports": False}


def test_inactive_membership_disappears_from_context_and_loses_business_access(
    client, owner, org, member, membership
):
    change_membership(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="member",
        is_active=False,
    )
    client.force_authenticate(member)
    assert client.get(reverse("accounts:organizations")).data["count"] == 0
    assert client.get(reverse("products")).status_code == 403
    assert client.get(reverse("sections", args=[org.id])).status_code == 404
    assert client.get(reverse("me")).status_code == 200


def test_permissions_are_fresh_for_each_request_and_role_changes_clear_overrides(
    client, owner, org, member, membership
):
    set_access(owner, org, membership, overrides={"audit.view": True})
    client.force_authenticate(member)
    assert client.get(reverse("audit", args=[org.id])).status_code == 200
    set_access(owner, org, membership, overrides={})
    assert client.get(reverse("audit", args=[org.id])).status_code == 403
    set_access(owner, org, membership, overrides={"seats.manage": True})
    change_membership(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="auditor",
        is_active=True,
    )
    assert not MembershipPermission.objects.exists()
    assert effective_permissions(membership_for(user=member, organization_id=org.id)) == {
        "sections.view",
        "audit.view",
    }


def test_demo_bootstrap_requires_operator_and_uses_invitation_flow(
    platform_operator, monkeypatch, settings
):
    settings.DEBUG = True
    monkeypatch.setattr(
        "apps.organizations.management.commands.bootstrap_demo.getpass",
        lambda prompt: "demo-password-12345",
    )
    call_command("bootstrap_demo", operator=platform_operator.username, stdout=StringIO())
    owner = get_user_model().objects.get(username="demo-owner")
    member = get_user_model().objects.get(username="demo-owner-member")
    assert not owner.is_staff and not member.is_staff
    assert Membership.objects.get(user=member).role == "member"
    assert OutboxEvent.objects.filter(event_type="invitation.accepted").count() == 1
