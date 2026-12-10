"""Organization licensing only. No per-user product permission or seat decisions."""

from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.catalog.models import Feature
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for

from .models import FeatureGrant
from .policy import GrantStatus, grant_status


def active_grants(queryset, *, at=None):
    at = at if at is not None else timezone.now()
    return queryset.filter(revoked_at=None, starts_at__lte=at, ends_at__gt=at)


def grants_for(*, user, organization_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.ENTITLEMENTS_VIEW
    )
    return FeatureGrant.objects.filter(organization_id=organization_id).select_related("feature")


def grant_detail(*, user, organization_id, grant_id):
    grant = get_object_or_404(grants_for(user=user, organization_id=organization_id), pk=grant_id)
    grant.status = grant_status(grant)
    return grant


def feature_access(*, user, organization_id, feature_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.SECTIONS_VIEW
    )
    feature = get_object_or_404(Feature, pk=feature_id)
    grant = FeatureGrant.objects.filter(organization_id=organization_id, feature=feature).first()
    status = grant_status(grant) if grant else "unlicensed"
    return {
        "feature_id": feature_id,
        "service_feature_id": feature.service_feature_id,
        "licensed": status == GrantStatus.ACTIVE,
        "reason": status,
        "product_authorization_required": True,
    }


def sections_for(*, user, organization_id):
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.SECTIONS_VIEW
    )
    grants = (
        FeatureGrant.objects.filter(organization_id=organization_id)
        .select_related("feature__product")
        .order_by("feature__product__code", "feature__code")
    )
    now, sections = timezone.now(), {}
    for grant in grants:
        product = grant.feature.product
        section = sections.setdefault(
            product.pk,
            {
                "product_id": product.pk,
                "code": product.code,
                "name": product.name,
                "licensed": False,
                "product_authorization_required": True,
                "features": [],
            },
        )
        licensed = grant_status(grant, at=now) == GrantStatus.ACTIVE
        section["features"].append(
            {
                "id": grant.feature_id,
                "code": grant.feature.code,
                "name": grant.feature.name,
                "description": grant.feature.description,
                "service_feature_id": grant.feature.service_feature_id,
                "licensed": licensed,
            }
        )
        section["licensed"] |= licensed
    return list(sections.values())
