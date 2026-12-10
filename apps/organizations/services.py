from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from apps.integrations.services import record_change
from config.exceptions import DomainError

from .models import Membership, MembershipPermission, Organization
from .policy import ALL_PERMISSIONS, PlatformPermission, permissions_for_role
from .selectors import effective_permissions, membership_for


@transaction.atomic
def create_organization(*, actor, name, owner):
    """Administrative provisioning only. No public organization-creation endpoint."""
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("accounts.provision_organization")
    ):
        raise PermissionDenied("Central organization-provisioning permission required.")
    if not owner.is_active:
        raise DomainError("inactive_owner", "Initial owner must be active.", 400)
    name = name.strip()
    if not name or len(name) > 160:
        raise DomainError("invalid_name", "Organization name must be 1–160 characters.", 400)
    org = Organization.objects.create(name=name)
    Membership.objects.create(organization=org, user=owner, role=Membership.Role.OWNER)
    record_change(organization=org, actor=actor, action="organization.created", target_id=org.id)
    return org


def _check_role_change(*, manager, target, role, is_active):
    if role not in Membership.Role.values:
        raise DomainError("invalid_role", "Invalid organization role.", 400)
    if not target.is_active and is_active:
        raise DomainError("invitation_required", "Inactive members must accept a new invitation.")
    if manager.role != Membership.Role.OWNER:
        if target.role in [Membership.Role.OWNER, Membership.Role.ADMIN] or role in [
            Membership.Role.OWNER,
            Membership.Role.ADMIN,
        ]:
            raise PermissionDenied("Only an owner may manage owners or admins.")
    if target.role == Membership.Role.OWNER and target.is_active:
        if role != Membership.Role.OWNER or not is_active:
            others = Membership.objects.filter(
                organization_id=target.organization_id,
                role=Membership.Role.OWNER,
                is_active=True,
                user__is_active=True,
            ).exclude(pk=target.pk)
            if not others.exists():
                raise DomainError("last_owner", "The organization must retain an active owner.")


def _check_delegation(manager, target, role, overrides):
    if manager.role == Membership.Role.OWNER:
        return
    # A delegated manager cannot edit their own authority or weaken stronger peers.
    if manager.pk == target.pk:
        raise PermissionDenied("You cannot modify your own access.")
    actor_permissions = effective_permissions(manager)
    if not effective_permissions(target) <= actor_permissions:
        raise PermissionDenied("Target has authority outside your delegation scope.")
    if not permissions_for_role(role, overrides) <= actor_permissions:
        raise PermissionDenied("You cannot delegate permissions you do not hold.")


@transaction.atomic
def change_membership(*, actor, organization_id, membership_id, role, is_active):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    manager = membership_for(
        user=actor,
        organization_id=org.id,
        permission=PlatformPermission.MEMBERS_MANAGE,
    )
    target = get_object_or_404(
        Membership.objects.select_related("user"), pk=membership_id, organization=org
    )
    _check_role_change(manager=manager, target=target, role=role, is_active=is_active)
    role_changed = target.role != role
    if role_changed:
        if PlatformPermission.ACCESS_MANAGE not in effective_permissions(manager):
            raise PermissionDenied("Changing roles requires access.manage.")
    if not role_changed and target.is_active == is_active:
        return target
    existing_overrides = {item.code: item.is_allowed for item in target.permission_overrides.all()}
    _check_delegation(manager, target, role, {} if role_changed else existing_overrides)
    target.role, target.is_active = role, is_active
    target.save(update_fields=["role", "is_active"])
    # No stale grants when demoting or later re-inviting a suspended member.
    if role_changed or not is_active:
        target.permission_overrides.all().delete()
    if not is_active:
        from apps.controlplane.models import OrganizationServiceManager

        OrganizationServiceManager.objects.filter(membership=target).delete()
    record_change(
        organization=org,
        actor=actor,
        action="membership.changed",
        target_id=target.id,
        payload={"user_id": str(target.user_id), "role": role, "is_active": is_active},
    )
    return target


@transaction.atomic
def set_membership_access(*, actor, organization_id, membership_id, role, overrides):
    """Replace the full role/override snapshot, under the same tenant lock as all writers."""
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    manager = membership_for(
        user=actor,
        organization_id=org.id,
        permission=PlatformPermission.ACCESS_MANAGE,
    )
    target = get_object_or_404(
        Membership.objects.select_related("user"), pk=membership_id, organization=org
    )
    if not target.is_active or not target.user.is_active:
        raise DomainError("inactive_member", "Access may only be set for active members.")
    if (
        not isinstance(overrides, dict)
        or set(overrides) - ALL_PERMISSIONS
        or any(type(value) is not bool for value in overrides.values())
    ):
        raise DomainError(
            "invalid_permissions", "Unknown permission code or non-boolean override.", 400
        )
    if role == Membership.Role.OWNER and overrides:
        raise DomainError(
            "owner_permissions", "An owner always retains all platform permissions.", 400
        )
    _check_role_change(manager=manager, target=target, role=role, is_active=target.is_active)
    _check_delegation(manager, target, role, overrides)
    old = {item.code: item.is_allowed for item in target.permission_overrides.all()}
    if target.role == role and old == overrides:
        return target
    target.role = role
    target.save(update_fields=["role"])
    target.permission_overrides.all().delete()
    MembershipPermission.objects.bulk_create(
        [
            MembershipPermission(membership=target, code=code, is_allowed=allowed)
            for code, allowed in sorted(overrides.items())
        ]
    )
    record_change(
        organization=org,
        actor=actor,
        action="membership.access_changed",
        target_id=target.id,
        payload={"user_id": str(target.user_id), "role": role, "overrides": overrides},
    )
    return target


def invite_existing_user(*, actor, organization_id, user_id):
    from .invitations import create_invitation

    return create_invitation(actor=actor, organization_id=organization_id, user_id=user_id)


def accept_invitation(*, actor, token):
    from .invitations import accept

    return accept(actor=actor, token=token)


@transaction.atomic
def create_own_organization(*, actor, name, idempotency_key):
    from uuid import UUID

    from .models import OrganizationCreation

    if not actor.is_authenticated:
        raise PermissionDenied()
    user = get_object_or_404(
        get_user_model().objects.select_for_update(), pk=actor.pk, is_active=True
    )
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 160
        or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)
        or not isinstance(idempotency_key, UUID)
    ):
        raise DomainError("invalid_organization", "Name and UUID idempotency_key required.", 400)
    name = name.strip()
    receipt = (
        OrganizationCreation.objects.select_related("organization")
        .filter(actor=user, idempotency_key=idempotency_key)
        .first()
    )
    if receipt:
        if receipt.name != name:
            raise DomainError("organization_key_conflict", "Creation key has different parameters.")
        # Never restore membership or privileges on replay.
        membership_for(user=user, organization_id=receipt.organization_id)
        return receipt.organization
    org = Organization.objects.create(name=name)
    Membership.objects.create(organization=org, user=user, role=Membership.Role.OWNER)
    OrganizationCreation.objects.create(
        organization=org, actor=user, idempotency_key=idempotency_key, name=name
    )
    record_change(organization=org, actor=user, action="organization.created", target_id=org.pk)
    return org
