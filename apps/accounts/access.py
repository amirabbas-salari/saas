"""Current access projection; never accepts authority from a client."""

from apps.controlplane.models import OrganizationServiceManager, PlatformOwnership, ServiceManager
from apps.organizations.selectors import effective_permissions, memberships_for


def access_for(user):
    owner = PlatformOwnership.objects.filter(pk=1, owner=user, owner__is_active=True).exists()
    memberships = list(memberships_for(user).order_by("organization_id"))
    scopes = {}
    for row in OrganizationServiceManager.objects.filter(membership__in=memberships).values(
        "membership_id", "product_id"
    ):
        scopes.setdefault(row["membership_id"], []).append(row["product_id"])
    return {
        "platform": {
            "is_owner": owner,
            "permissions": [
                "platform.ownership.transfer",
                "services.managers.manage",
                "services.notifications.send",
            ]
            if owner
            else [],
            "django_permissions": sorted(user.get_all_permissions()) if user.is_active else [],
            "managed_service_ids": list(
                ServiceManager.objects.filter(user=user, user__is_active=True)
                .order_by("product_id")
                .values_list("product_id", flat=True)
            ),
        },
        "organizations": [
            {
                "organization_id": m.organization_id,
                "role": m.role,
                "permissions": sorted(effective_permissions(m)),
                "can_transfer_ownership": m.role == "owner",
                "can_manage_service_managers": m.role == "owner",
                "managed_service_ids": sorted(scopes.get(m.pk, [])),
            }
            for m in memberships
        ],
    }
