from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import FeatureGrant, SeatAssignment


def active_grants(queryset):
    now = timezone.now()
    return queryset.filter(revoked_at=None, starts_at__lte=now, ends_at__gt=now)


@transaction.atomic
def provision_grant(*, organization_id, feature, reference, seat_limit, starts_at, ends_at):
    """Trusted internal provisioning only. No browser endpoint; never call on payment redirect."""
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    existing = FeatureGrant.objects.filter(provision_reference=reference).first()
    if existing:
        if (
            existing.organization_id,
            existing.feature_id,
            existing.seat_limit,
            existing.starts_at,
            existing.ends_at,
        ) != (org.id, feature.id, seat_limit, starts_at, ends_at):
            raise DomainError("reference_conflict", "Provision reference has different parameters.")
        return existing
    if not reference or len(reference) > 160 or seat_limit < 1 or ends_at <= starts_at:
        raise DomainError("invalid_grant", "Invalid entitlement parameters.", 400)
    if FeatureGrant.objects.filter(organization=org, feature=feature).exists():
        raise DomainError("grant_exists", "Renewal/replacement policy is not implemented yet.")
    grant = FeatureGrant.objects.create(
        organization=org,
        feature=feature,
        provision_reference=reference,
        seat_limit=seat_limit,
        starts_at=starts_at,
        ends_at=ends_at,
    )
    record_change(
        organization=org, actor=None, action="entitlement.provisioned", target_id=grant.id
    )
    return grant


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
def revoke_grant(*, organization_id, grant_id):
    """Trusted internal revocation. No client-provided payment/cancellation state."""
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    grant = get_object_or_404(FeatureGrant, pk=grant_id, organization=org)
    if grant.revoked_at is None:
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
        record_change(
            organization=org,
            actor=None,
            action="entitlement.revoked",
            target_id=grant.id,
        )
    return grant
