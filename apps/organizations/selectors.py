from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import Membership, Organization
from .policy import permissions_for_role


def memberships_for(user):
    return (
        Membership.objects.filter(
            user=user,
            user__is_active=True,
            is_active=True,
        )
        .select_related("organization", "user")
        .prefetch_related("permission_overrides")
    )


def organizations_for(user):
    return Organization.objects.filter(
        membership__user=user,
        membership__user__is_active=True,
        membership__is_active=True,
    )


def effective_permissions(membership):
    if not membership.is_active or not membership.user.is_active:
        return frozenset()
    return permissions_for_role(
        membership.role,
        {item.code: item.is_allowed for item in membership.permission_overrides.all()},
    )


def membership_for(*, user, organization_id, permission=None):
    # No staff/superuser bypass. Organization scope always comes from active membership.
    membership = get_object_or_404(memberships_for(user), organization_id=organization_id)
    if permission and permission not in effective_permissions(membership):
        raise PermissionDenied(f"Organization permission required: {permission}.")
    return membership


class HasActiveOrganizationMembership(BasePermission):
    """For non-tenant business metadata only; tenant endpoints must use membership_for."""

    message = "Accept an organization invitation before using business APIs."

    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.is_active
            and Membership.objects.filter(user=request.user, is_active=True).exists()
        )
