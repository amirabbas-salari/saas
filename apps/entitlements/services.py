from datetime import datetime

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Feature
from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import FeatureGrant, SeatAssignment


def active_grants(queryset):
    # Compatibility import; read-side implementation lives with other selectors.
    from .selectors import active_grants as select_active_grants

    return select_active_grants(queryset)


def _validate_provision(*, feature, reference, seat_limit, starts_at, ends_at):
    if (
        not isinstance(reference, str)
        or not reference
        or reference != reference.strip()
        or len(reference) > 160
        or any(ord(char) < 32 or ord(char) == 127 for char in reference)
        or type(seat_limit) is not int
        or not 1 <= seat_limit <= 2147483647
        or not isinstance(starts_at, datetime)
        or not isinstance(ends_at, datetime)
        or timezone.is_naive(starts_at)
        or timezone.is_naive(ends_at)
        or ends_at <= starts_at
        or not isinstance(feature, Feature)
        or feature._state.adding
    ):
        raise DomainError("invalid_grant", "Invalid entitlement parameters.", 400)


def _replay(existing, *, organization_id, feature, seat_limit, starts_at, ends_at):
    if (
        existing.organization_id,
        existing.feature_id,
        existing.seat_limit,
        existing.starts_at,
        existing.ends_at,
    ) != (organization_id, feature.id, seat_limit, starts_at, ends_at):
        raise DomainError("reference_conflict", "Provision reference has different parameters.")
    return existing  # Includes revoked grants: replay must never resurrect access.


@transaction.atomic
def provision_grant(
    *, organization_id, feature, reference, seat_limit, starts_at, ends_at, actor=None
):
    """Trusted internal writer, NOT a public authorization boundary or proof of payment.

    Human/CLI callers must use provision_grant_as_operator. Only verified future billing
    adapters may call this low-level writer directly. All tenant writes share the org lock.
    """
    _validate_provision(
        feature=feature,
        reference=reference,
        seat_limit=seat_limit,
        starts_at=starts_at,
        ends_at=ends_at,
    )
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    feature = get_object_or_404(Feature, pk=feature.pk)
    params = dict(
        organization_id=org.id,
        feature=feature,
        seat_limit=seat_limit,
        starts_at=starts_at,
        ends_at=ends_at,
    )
    existing = FeatureGrant.objects.filter(provision_reference=reference).first()
    if existing:
        return _replay(existing, **params)
    if FeatureGrant.objects.filter(organization=org, feature=feature).exists():
        raise DomainError("grant_exists", "Renewal/replacement policy is not implemented yet.")
    try:
        # A reference is GLOBAL. Different organizations hold different locks and can race
        # for it; recover outside a savepoint instead of leaking IntegrityError / broken tx.
        with transaction.atomic():
            grant = FeatureGrant.objects.create(provision_reference=reference, **params)
    except IntegrityError:
        existing = FeatureGrant.objects.filter(provision_reference=reference).first()
        if existing:
            return _replay(existing, **params)
        raise  # Do not hide unrelated DB errors.
    record_change(
        organization=org,
        actor=actor,
        action="entitlement.provisioned",
        target_id=grant.id,
        payload={
            "feature_id": str(feature.pk),
            "seat_limit": seat_limit,
            "starts_at": starts_at.isoformat(),
            "ends_at": ends_at.isoformat(),
        },
    )
    return grant


def _require_operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("entitlements.manage_entitlements")
    ):
        raise PermissionDenied(
            "Active central staff with entitlements.manage_entitlements required."
        )


def provision_grant_as_operator(*, actor, **params):
    _require_operator(actor)
    return provision_grant(actor=actor, **params)


def revoke_grant_as_operator(*, actor, organization_id, grant_id):
    _require_operator(actor)
    return revoke_grant(actor=actor, organization_id=organization_id, grant_id=grant_id)


@transaction.atomic
def assign_seat(*, actor, organization_id, grant_id, user_id):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.id, permission=PlatformPermission.SEATS_MANAGE)
    grant = get_object_or_404(FeatureGrant, pk=grant_id, organization=org)
    if not active_grants(FeatureGrant.objects.filter(pk=grant.pk)).exists():
        raise DomainError("inactive_entitlement", "Entitlement is inactive.")
    get_object_or_404(
        Membership, organization=org, user_id=user_id, is_active=True, user__is_active=True
    )
    existing = SeatAssignment.objects.filter(grant=grant, user_id=user_id).first()
    if existing:
        return existing
    if grant.assignments.count() >= grant.seat_limit:
        raise DomainError("seat_capacity_exceeded", "No seats available.")
    assignment = SeatAssignment.objects.create(grant=grant, user_id=user_id)
    record_change(
        organization=org,
        actor=actor,
        action="seat.assigned",
        target_id=assignment.id,
        payload={"grant_id": str(grant.id), "user_id": str(user_id)},
    )
    return assignment


@transaction.atomic
def release_seat(*, actor, organization_id, grant_id, user_id):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.id, permission=PlatformPermission.SEATS_MANAGE)
    grant = get_object_or_404(FeatureGrant, pk=grant_id, organization=org)
    assignment = SeatAssignment.objects.filter(grant=grant, user_id=user_id).first()
    if assignment:
        target_id = assignment.id
        assignment.delete()
        record_change(
            organization=org,
            actor=actor,
            action="seat.released",
            target_id=target_id,
            payload={"grant_id": str(grant.id), "user_id": str(user_id)},
        )


def can_use_feature(*, user, organization_id, product_code, feature_code):
    # This is a commercial gate only; the product must ALSO check resource permissions.
    if not user.is_authenticated or not user.is_active:
        return False
    if not Membership.objects.filter(
        user=user,
        user__is_active=True,
        organization_id=organization_id,
        is_active=True,
    ).exists():
        return False
    return active_grants(
        FeatureGrant.objects.filter(
            organization_id=organization_id,
            feature__product__code=product_code,
            feature__code=feature_code,
            assignments__user=user,
        )
    ).exists()


@transaction.atomic
def revoke_grant(*, organization_id, grant_id, actor=None):
    """Trusted internal revocation. No client-provided payment/cancellation state."""
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    grant = get_object_or_404(FeatureGrant, pk=grant_id, organization=org)
    if grant.revoked_at is None:
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
        record_change(
            organization=org,
            actor=actor,
            action="entitlement.revoked",
            target_id=grant.id,
        )
    return grant


def extend_billing_grant(*, organization, actor, grant, previous_end, starts_at, ends_at):
    """Trusted Billing adapter only; caller holds org lock and owns this subscription grant.

    Existing seat assignments are preserved. A lapsed period starts at confirmation time,
    never grants access retroactively. Capacity/feature/revocation cannot be changed here.
    """
    from django.db import connection

    if not connection.in_atomic_block:
        raise RuntimeError("Billing extension requires the organization business transaction.")
    if (
        grant.organization_id != organization.pk
        or grant.ends_at != previous_end
        or grant.revoked_at is not None
        or starts_at < previous_end
        or ends_at <= starts_at
    ):
        raise DomainError(
            "subscription_conflict", "Grant cannot be extended by this billing operation."
        )
    if starts_at > previous_end:
        grant.starts_at = starts_at
    grant.ends_at = ends_at
    grant.save(update_fields=["starts_at", "ends_at"])
    record_change(
        organization=organization,
        actor=actor,
        action="entitlement.extended",
        target_id=grant.pk,
        payload={"starts_at": grant.starts_at.isoformat(), "ends_at": ends_at.isoformat()},
    )
