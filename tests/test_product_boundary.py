from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import CatalogChange, Feature
from apps.catalog.services import synchronize_catalog
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.services import provision_grant, revoke_grant
from apps.integrations.entitlement_sync import (
    acknowledge_product_entitlements,
    export_product_entitlements,
)
from apps.integrations.identities import bind_organization_identity
from apps.integrations.models import OutboxEvent, ProductEntitlementSync
from apps.organizations.models import MembershipPermission
from apps.organizations.policy import ALL_PERMISSIONS
from apps.organizations.services import set_membership_access
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def manifest(feature, **changes):
    return {
        "products": [
            {
                "code": feature.product.code,
                "name": feature.product.name,
                "features": [{"code": feature.code, "name": feature.name} | changes],
            }
        ]
    }


@pytest.fixture
def mapped(org, grant, feature, platform_operator):
    synchronize_catalog(
        actor=platform_operator,
        manifest=manifest(
            feature, service_feature_id="hiflow.task_manager", description="Manage tasks"
        ),
    )
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="hf-company-12",
    )
    return dict(organization_id=org.pk, product_id=feature.product_id)


def test_feature_projection_is_not_product_permission_definition(
    feature, org, platform_operator, client
):
    synchronize_catalog(
        actor=platform_operator,
        manifest=manifest(feature, service_feature_id="hiflow.tasks", description="Task manager"),
    )
    data = client.get(reverse("feature", args=[feature.product_id, feature.pk])).data
    assert data["service_feature_id"] == "hiflow.tasks" and data["description"] == "Task manager"
    assert not {"permissions", "roles", "users"} & data.keys()
    with pytest.raises(DomainError):
        synchronize_catalog(
            actor=platform_operator, manifest=manifest(feature, permissions=["task.delete"])
        )


def test_new_feature_cannot_be_invented_without_service_id(feature, platform_operator):
    m = manifest(feature)
    m["products"][0]["features"][0]["code"] = "new"
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=m)
    assert not Feature.objects.filter(code="new").exists()


@pytest.mark.parametrize("value", [None, "", " space", "http://x", "x@y", "a" * 161, "a\n", 1])
def test_remote_feature_identity_validation(feature, platform_operator, value):
    with pytest.raises(DomainError):
        synchronize_catalog(
            actor=platform_operator, manifest=manifest(feature, service_feature_id=value)
        )
    feature.refresh_from_db()
    assert feature.service_feature_id is None


def test_feature_binding_immutable_and_metadata_replay_is_noop(feature, platform_operator):
    m = manifest(feature, service_feature_id="tasks", description="Initial")
    synchronize_catalog(actor=platform_operator, manifest=m)
    count = CatalogChange.objects.count()
    synchronize_catalog(actor=platform_operator, manifest=m)
    assert CatalogChange.objects.count() == count
    synchronize_catalog(actor=platform_operator, manifest=manifest(feature, description="New text"))
    feature.refresh_from_db()
    assert feature.description == "New text" and feature.service_feature_id == "tasks"
    with pytest.raises(DomainError):
        synchronize_catalog(
            actor=platform_operator, manifest=manifest(feature, service_feature_id="other")
        )


def test_duplicate_service_feature_id_rejected_atomically(feature, platform_operator):
    m = manifest(feature, service_feature_id="tasks")
    m["products"][0]["features"].append(
        {"code": "another", "name": "Other", "service_feature_id": "tasks"}
    )
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=m)
    assert Feature.objects.count() == 1 and not CatalogChange.objects.exists()


def test_legacy_unmapped_grant_stays_pending_not_applied(org, grant, feature):
    state = ProductEntitlementSync.objects.get()
    assert state.revision == 1 and state.applied_revision == 0
    with pytest.raises(DomainError) as exc:
        export_product_entitlements(organization_id=org.pk, product_id=feature.product_id)
    assert exc.value.code == "service_mapping_required"
    state.refresh_from_db()
    assert state.exported_revision == 0


def test_snapshot_exact_contract_no_user_permissions_or_fake_identity(mapped, grant):
    export = export_product_entitlements(**mapped)
    snapshot = export["snapshot"]
    assert snapshot["mode"] == "replace" and snapshot["schema_version"] == 1
    assert snapshot["service_organization_id"] == "hf-company-12"
    assert snapshot["revision"] == 1
    assert snapshot["features"] == [
        {
            "platform_feature_id": str(grant.feature_id),
            "service_feature_id": "hiflow.task_manager",
            "starts_at": grant.starts_at.isoformat(),
            "ends_at": grant.ends_at.isoformat(),
            "revoked": False,
            "licensed_user_limit": 1,
        }
    ]
    assert export == export_product_entitlements(**mapped)
    assert "permissions" not in str(snapshot) and "users" not in str(snapshot)
    assert not SeatAssignment.objects.exists()


def test_export_is_not_an_applied_ack(mapped):
    export_product_entitlements(**mapped)
    assert ProductEntitlementSync.objects.get().applied_revision == 0


def test_acknowledgement_requires_current_export_and_exact_digest(mapped):
    with pytest.raises(DomainError):
        acknowledge_product_entitlements(**mapped, revision=1, digest="not-exported")
    export = export_product_entitlements(**mapped)
    for revision, digest in [
        (0, export["digest"]),
        (True, export["digest"]),
        (1, "bad-digest"),
        (2, export["digest"]),
    ]:
        with pytest.raises(DomainError):
            acknowledge_product_entitlements(**mapped, revision=revision, digest=digest)
    state = acknowledge_product_entitlements(**mapped, revision=1, digest=export["digest"])
    first_time = state.acknowledged_at
    assert state.applied_revision == 1
    assert (
        acknowledge_product_entitlements(
            **mapped, revision=1, digest=export["digest"]
        ).acknowledged_at
        == first_time
    )


def test_revoke_invalidates_old_ack_and_snapshot_contains_disable(mapped, org, grant):
    old = export_product_entitlements(**mapped)
    acknowledge_product_entitlements(**mapped, revision=1, digest=old["digest"])
    revoke_grant(organization_id=org.pk, grant_id=grant.pk)
    state = ProductEntitlementSync.objects.get()
    assert state.revision == 2 and state.applied_revision == 1
    with pytest.raises(DomainError) as exc:
        acknowledge_product_entitlements(**mapped, revision=1, digest=old["digest"])
    assert exc.value.code == "stale_sync_ack"
    current = export_product_entitlements(**mapped)
    assert current["snapshot"]["features"][0]["revoked"] is True
    assert current["digest"] != old["digest"]


def test_expiry_is_explicit_even_without_new_events(mapped, grant):
    before = export_product_entitlements(**mapped)
    with patch("django.utils.timezone.now", return_value=grant.ends_at + timedelta(days=1)):
        after = export_product_entitlements(**mapped)
    assert (
        before == after
    )  # Product MUST evaluate the exclusive ends_at itself, not wait for revoke.


def test_partial_mapping_blocks_whole_snapshot(mapped, org, grant, feature):
    another = Feature.objects.create(product=feature.product, code="another", name="Other")
    provision_grant(
        organization_id=org.pk,
        feature=another,
        reference="other",
        seat_limit=1,
        starts_at=grant.starts_at,
        ends_at=grant.ends_at,
    )
    with pytest.raises(DomainError):
        export_product_entitlements(**mapped)
    assert ProductEntitlementSync.objects.get().exported_revision == 0


def test_schedule_failure_rolls_back_grant_and_all_events(org, feature):
    before = OutboxEvent.objects.count()
    with patch(
        "apps.integrations.entitlement_sync.schedule_entitlement_sync", side_effect=RuntimeError
    ):
        with pytest.raises(RuntimeError):
            provision_grant(
                organization_id=org.pk,
                feature=feature,
                reference="rollback",
                seat_limit=1,
                starts_at=timezone.now(),
                ends_at=timezone.now() + timedelta(days=1),
            )
    assert not FeatureGrant.objects.exists() and OutboxEvent.objects.count() == before


def test_sync_read_owner_only_and_no_public_ack(
    client, mapped, org, member, membership, platform_operator
):
    url = reverse("entitlement-sync", args=[org.pk])
    response = client.get(url)
    assert response.status_code == 200 and response.data["results"][0]["status"] == "pending"
    assert "no-store" in response["Cache-Control"]
    assert client.post(url, {"applied_revision": 1}).status_code == 405
    client.force_authenticate(member)
    assert client.get(url).status_code == 403
    client.force_authenticate(platform_operator)
    assert client.get(url).status_code == 404


def test_platform_access_options_never_offer_product_seat_management(
    client, org, owner, membership
):
    data = client.get(reverse("access-options", args=[org.pk])).data
    assert "seats.manage" not in data["permissions"]
    assert "entitlements.view" in data["permissions"] and "seats.view" not in data["permissions"]
    assert "seats.manage" not in ALL_PERMISSIONS
    with pytest.raises(DomainError):
        set_membership_access(
            actor=owner,
            organization_id=org.pk,
            membership_id=membership.pk,
            role="member",
            overrides={"seats.manage": True},
        )
    # Legacy persisted codes are ignored, not silently granted as product authority.
    MembershipPermission.objects.create(membership=membership, code="seats.manage", is_allowed=True)
    from apps.organizations.selectors import effective_permissions

    assert "seats.manage" not in effective_permissions(membership)


def test_sync_status_distinguishes_missing_mapping(client, org, grant):
    data = client.get(reverse("entitlement-sync", args=[org.pk])).data["results"][0]
    assert data["status"] == "blocked_mapping" and data["applied_revision"] == 0


def test_renewal_updates_snapshot_but_never_user_permissions(mapped, org, grant, owner):
    from django.db import transaction

    from apps.entitlements.services import extend_billing_grant
    from apps.organizations.models import Organization

    old = export_product_entitlements(**mapped)
    new_end = grant.ends_at + timedelta(days=30)
    with transaction.atomic():
        locked = Organization.objects.select_for_update().get(pk=org.pk)
        extend_billing_grant(
            organization=locked,
            actor=owner,
            grant=grant,
            previous_end=grant.ends_at,
            starts_at=grant.ends_at,
            ends_at=new_end,
        )
    current = export_product_entitlements(**mapped)
    assert current["snapshot"]["revision"] == old["snapshot"]["revision"] + 1
    assert current["snapshot"]["features"][0]["ends_at"] == new_end.isoformat()
    assert ProductEntitlementSync.objects.get().applied_revision == 0
    assert not SeatAssignment.objects.exists()


def test_sync_state_only_transitions_after_trusted_applied_ack(client, mapped, org):
    url = reverse("entitlement-sync", args=[org.pk])
    exported = export_product_entitlements(**mapped)
    assert client.get(url).data["results"][0]["status"] == "pending"
    acknowledge_product_entitlements(**mapped, revision=1, digest=exported["digest"])
    assert client.get(url).data["results"][0]["status"] == "acknowledged"


def test_bootstrap_demo_does_not_invent_service_feature_id(
    platform_operator, settings, monkeypatch
):
    from django.core.management import CommandError, call_command

    from apps.catalog.models import Product

    settings.DEBUG = True
    monkeypatch.setattr(
        "apps.organizations.management.commands.bootstrap_demo.getpass",
        lambda prompt: "demo-password-12345",
    )
    with pytest.raises(CommandError, match="no ID is invented"):
        call_command("bootstrap_demo", operator=platform_operator.username)
    assert not Product.objects.exists()
    from django.contrib.auth import get_user_model

    assert not get_user_model().objects.filter(username="demo-owner").exists()
