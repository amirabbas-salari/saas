"""Version-controlled platform policy, deliberately separate from product permissions."""

from django.db import models


class PlatformPermission(models.TextChoices):
    MEMBERS_VIEW = "members.view", "View organization members"
    MEMBERS_INVITE = "members.invite", "Invite existing users"
    MEMBERS_MANAGE = "members.manage", "Suspend ordinary members"
    ACCESS_MANAGE = "access.manage", "Manage roles and permission overrides"
    SECTIONS_VIEW = "sections.view", "View organization product sections"
    ENTITLEMENTS_VIEW = "entitlements.view", "View organization commercial entitlements"
    LEGACY_SEATS_MANAGE = "seats.manage", "Retired legacy permission (no effect)"
    NOTIFICATIONS_SEND = "notifications.send", "Send ordinary organization notifications"
    NOTICES_SEND = "notices.send", "Send official notices and view their read receipts"
    AUDIT_VIEW = "audit.view", "View organization audit history"


ALL_PERMISSIONS = frozenset(PlatformPermission.values) - {PlatformPermission.LEGACY_SEATS_MANAGE}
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
            PlatformPermission.ENTITLEMENTS_VIEW,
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
