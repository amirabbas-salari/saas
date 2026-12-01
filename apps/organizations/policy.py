"""Version-controlled platform policy, deliberately separate from product permissions."""

from django.db import models


class PlatformPermission(models.TextChoices):
    MEMBERS_VIEW = "members.view", "View organization members"
    MEMBERS_INVITE = "members.invite", "Invite existing users"
    MEMBERS_MANAGE = "members.manage", "Suspend ordinary members"
    ACCESS_MANAGE = "access.manage", "Manage roles and permission overrides"
    SECTIONS_VIEW = "sections.view", "View organization product sections"
    SEATS_VIEW = "seats.view", "View entitlements and seat assignments"
    SEATS_MANAGE = "seats.manage", "Assign and release product seats"
    AUDIT_VIEW = "audit.view", "View organization audit history"


ALL_PERMISSIONS = frozenset(PlatformPermission.values)
ROLE_PERMISSIONS = {
    "owner": ALL_PERMISSIONS,
    "admin": ALL_PERMISSIONS - {PlatformPermission.ACCESS_MANAGE},
    "member": frozenset({PlatformPermission.SECTIONS_VIEW}),
    "member_manager": frozenset(
        {
            PlatformPermission.MEMBERS_VIEW,
            PlatformPermission.MEMBERS_INVITE,
            PlatformPermission.MEMBERS_MANAGE,
            PlatformPermission.SECTIONS_VIEW,
        }
    ),
    "product_manager": frozenset(
        {
            PlatformPermission.MEMBERS_VIEW,
            PlatformPermission.SECTIONS_VIEW,
            PlatformPermission.SEATS_VIEW,
            PlatformPermission.SEATS_MANAGE,
        }
    ),
    "auditor": frozenset({PlatformPermission.SECTIONS_VIEW, PlatformPermission.AUDIT_VIEW}),
}


def permissions_for_role(role, overrides=None):
    if role == "owner":
        return ALL_PERMISSIONS
    result = set(ROLE_PERMISSIONS.get(role, ()))
    for code, allowed in (overrides or {}).items():
        if code in ALL_PERMISSIONS:
            if allowed:
                result.add(code)
            else:
                result.discard(code)
    return frozenset(result)
