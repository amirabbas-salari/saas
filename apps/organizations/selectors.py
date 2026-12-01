from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from .models import Membership, Organization


def organizations_for(user):
    return Organization.objects.filter(membership__user=user, membership__is_active=True)


def membership_for(*, user, organization_id, manage=False):
    # Never trust a client-supplied organization ID, even for staff/superusers.
    membership = get_object_or_404(
        Membership.objects.select_related("organization"),
        organization_id=organization_id,
        user=user,
        user__is_active=True,
        is_active=True,
    )
    if manage and membership.role not in [Membership.Role.OWNER, Membership.Role.ADMIN]:
        raise PermissionDenied("Organization management role required.")
    return membership
