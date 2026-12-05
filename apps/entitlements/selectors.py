"""Tenant-scoped read paths; permissions are enforced before resource lookup."""

from django.db.models import Count, Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.catalog.models import Feature
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for

from .models import FeatureGrant, SeatAssignment
from .policy import GrantStatus, grant_status


def active_grants(queryset, *, at=None):
    at = at if at is not None else timezone.now()
    return queryset.filter(revoked_at=None, starts_at__lte=at, ends_at__gt=at)


def grants_for(*, user, organization_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.SEATS_VIEW
    )
    return FeatureGrant.objects.filter(organization_id=organization_id)


def grant_detail(*, user, organization_id, grant_id):
    queryset = grants_for(user=user, organization_id=organization_id).annotate(
        seats_used=Count("assignments")
    )
    grant = get_object_or_404(queryset, pk=grant_id)
    grant.status = grant_status(grant)
    grant.seats_available = (
        max(0, grant.seat_limit - grant.seats_used) if grant.status == GrantStatus.ACTIVE else 0
    )
    return grant


def seats_for(*, user, organization_id, grant_id):
    grant = get_object_or_404(grants_for(user=user, organization_id=organization_id), pk=grant_id)
    return SeatAssignment.objects.filter(grant=grant)


def _grants_with_assignment(*, user, organization_id):
    return FeatureGrant.objects.filter(organization_id=organization_id).annotate(
        assigned=Exists(SeatAssignment.objects.filter(grant_id=OuterRef("pk"), user=user))
    )


def feature_access(*, user, organization_id, feature_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.SECTIONS_VIEW
    )
    get_object_or_404(Feature, pk=feature_id)
    grant = (
        _grants_with_assignment(user=user, organization_id=organization_id)
        .filter(feature_id=feature_id)
        .first()
    )
    status = grant_status(grant) if grant else "unlicensed"
    licensed = status == GrantStatus.ACTIVE
    assigned = bool(grant and grant.assigned)
    return {
        "feature_id": feature_id,
        "licensed": licensed,
        "assigned": assigned,
        "can_access": licensed and assigned,
        "reason": ("allowed" if assigned else "seat_required") if licensed else status,
    }


def sections_for(*, user, organization_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.SECTIONS_VIEW
    )
    now = timezone.now()
    grants = (
        _grants_with_assignment(user=user, organization_id=organization_id)
        .select_related("feature__product")
        .order_by("feature__product__code", "feature__code")
    )
    sections = {}
    for grant in grants:
        product = grant.feature.product
        section = sections.setdefault(
            product.id,
            {
                "product_id": product.id,
                "code": product.code,
                "name": product.name,
                "can_access": False,
                "features": [],
            },
        )
        licensed = grant_status(grant, at=now) == GrantStatus.ACTIVE
        can_access = licensed and grant.assigned
        section["features"].append(
            {
                "id": grant.feature_id,
                "code": grant.feature.code,
                "name": grant.feature.name,
                "licensed": licensed,
                "assigned": grant.assigned,
                "can_access": can_access,
            }
        )
        section["can_access"] |= can_access
    return list(sections.values())
