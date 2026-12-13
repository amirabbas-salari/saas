"""Internal commercial contract, exposed separately by the scoped service HTTP adapter.

Outbox carries a change signal. Export builds full desired organization/product state;
only an explicit exact-revision/digest applied acknowledgement marks it acknowledged.
No remote account creation or product authorization is simulated here.
service_api authenticates/scopes the network caller before invoking these functions.
"""

import hashlib
import json
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.entitlements.models import FeatureGrant
from apps.organizations.models import Organization
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import OrganizationServiceIdentity, ProductEntitlementSync
from .services import record_change


def _product(product_id):
    if not isinstance(product_id, UUID):
        raise ValueError("Trusted product UUID required; never bind raw browser input.")


@transaction.atomic
def schedule_entitlement_sync(*, organization_id, product_id):
    _product(product_id)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    state, _ = ProductEntitlementSync.objects.get_or_create(organization=org, product_id=product_id)
    if state.revision >= 9223372036854775807:
        raise DomainError("sync_revision_exhausted", "Product sync revision exhausted.")
    state.revision += 1
    state.save(update_fields=["revision", "updated_at"])
    record_change(
        organization=org,
        actor=None,
        action="commercial.entitlements_changed",
        target_id=state.pk,
        payload={"product_id": str(product_id), "revision": state.revision},
    )
    return state


@transaction.atomic
def export_product_entitlements(*, organization_id, product_id):
    """Trusted adapter must scope product_id from service identity, not client input.

    Full replace snapshot. Required mappings missing => fail closed with NO fake ID.
    No timestamp is hashed: retries of the same revision produce identical digests.
    """
    _product(product_id)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    state = get_object_or_404(ProductEntitlementSync, organization=org, product_id=product_id)
    mapping = OrganizationServiceIdentity.objects.filter(
        organization=org, product_id=product_id
    ).first()
    grants = list(
        FeatureGrant.objects.filter(organization=org, feature__product_id=product_id)
        .select_related("feature")
        .order_by("feature_id")
    )
    if mapping is None or any(g.feature.service_feature_id is None for g in grants):
        raise DomainError(
            "service_mapping_required", "Organization and every feature need real service mappings."
        )
    snapshot = {
        "schema_version": 1,
        "revision": state.revision,
        "product_id": str(product_id),
        "platform_organization_id": str(org.pk),
        "service_organization_id": mapping.external_id,
        "mode": "replace",
        "features": [
            {
                "platform_feature_id": str(g.feature_id),
                "service_feature_id": g.feature.service_feature_id,
                "starts_at": g.starts_at.isoformat(),
                "ends_at": g.ends_at.isoformat(),
                "revoked": g.revoked_at is not None,
                "licensed_user_limit": g.seat_limit,
            }
            for g in grants
        ],
    }
    digest = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()
    state.exported_revision, state.exported_digest = state.revision, digest
    state.save(update_fields=["exported_revision", "exported_digest"])
    return {"snapshot": snapshot, "digest": digest}


@transaction.atomic
def acknowledge_product_entitlements(*, organization_id, product_id, revision, digest):
    """Call ONLY after actual product DB commit, never upon broker publish/receive.

    No public/manual 'mark success' API. The future adapter must authenticate and bind
    the caller to product_id. A stale ack cannot overwrite a newer desired revision.
    """
    _product(product_id)
    if type(revision) is not int or revision < 1 or not isinstance(digest, str):
        raise DomainError("invalid_sync_ack", "Invalid applied acknowledgement.", 400)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    state = get_object_or_404(ProductEntitlementSync, organization=org, product_id=product_id)
    if (
        revision != state.revision
        or revision != state.exported_revision
        or digest != state.exported_digest
    ):
        raise DomainError(
            "stale_sync_ack", "Acknowledgement must match the current exported snapshot."
        )
    if state.applied_revision != revision:
        state.applied_revision, state.acknowledged_at = revision, timezone.now()
        state.save(update_fields=["applied_revision", "acknowledged_at"])
    return state


def states_for(*, user, organization_id):
    membership = membership_for(user=user, organization_id=organization_id)
    if membership.role != "owner":
        raise PermissionDenied("Organization owner required.")
    return ProductEntitlementSync.objects.filter(organization_id=organization_id).annotate(
        has_org_mapping=Exists(
            OrganizationServiceIdentity.objects.filter(
                organization_id=OuterRef("organization_id"), product_id=OuterRef("product_id")
            )
        ),
        has_unmapped_features=Exists(
            FeatureGrant.objects.filter(
                organization_id=OuterRef("organization_id"),
                feature__product_id=OuterRef("product_id"),
                feature__service_feature_id__isnull=True,
            )
        ),
    )
