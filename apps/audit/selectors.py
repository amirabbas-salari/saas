from django.shortcuts import get_object_or_404

from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for

from .models import AuditEntry


def entries_for(*, user, organization_id):
    """Always authorize before applying filters or looking up an entry."""
    membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.AUDIT_VIEW
    )
    return AuditEntry.objects.filter(organization_id=organization_id).order_by("-created_at", "id")


def filter_entries(queryset, *, filters):
    # Filters are already typed by AuditFilterSerializer; no user-selected lookup/order/tenant.
    for name in ("action", "actor_id", "target_id"):
        if name in filters:
            queryset = queryset.filter(**{name: filters[name]})
    if "system_only" in filters:
        queryset = queryset.filter(actor__isnull=filters["system_only"])
    if "created_after" in filters:
        queryset = queryset.filter(created_at__gte=filters["created_after"])
    if "created_before" in filters:
        queryset = queryset.filter(created_at__lt=filters["created_before"])
    return queryset


def entry_for(*, user, organization_id, entry_id):
    return get_object_or_404(entries_for(user=user, organization_id=organization_id), pk=entry_id)
