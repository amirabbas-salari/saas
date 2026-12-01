from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from apps.integrations.services import record_change
from config.exceptions import DomainError

from .models import Membership, Organization
from .selectors import membership_for


@transaction.atomic
def create_organization(*, actor, name):
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied()
    name = name.strip()
    if not name or len(name) > 160:
        raise DomainError("invalid_name", "Organization name must be 1–160 characters.", 400)
    org = Organization.objects.create(name=name)
    Membership.objects.create(organization=org, user=actor, role=Membership.Role.OWNER)
    record_change(organization=org, actor=actor, action="organization.created", target_id=org.id)
    return org


@transaction.atomic
def change_membership(*, actor, organization_id, membership_id, role, is_active):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    manager = membership_for(user=actor, organization_id=org.id, manage=True)
    target = get_object_or_404(Membership, pk=membership_id, organization=org)
    if role not in Membership.Role.values:
        raise DomainError("invalid_role", "Invalid organization role.", 400)
    if manager.role != Membership.Role.OWNER and (
        target.role in [Membership.Role.OWNER, Membership.Role.ADMIN]
        or role != Membership.Role.MEMBER
    ):
        raise PermissionDenied("Only an owner may manage owners or admins.")
    if target.role == Membership.Role.OWNER and target.is_active:
        if role != Membership.Role.OWNER or not is_active:
            other_owner = (
                Membership.objects.filter(
                    organization=org,
                    role=Membership.Role.OWNER,
                    is_active=True,
                    user__is_active=True,
                )
                .exclude(pk=target.pk)
                .exists()
            )
            if not other_owner:
                raise DomainError("last_owner", "The organization must retain an active owner.")
    if target.role == role and target.is_active == is_active:
        return target
    target.role, target.is_active = role, is_active
    target.save(update_fields=["role", "is_active"])
    if not is_active:
        from apps.entitlements.models import SeatAssignment

        SeatAssignment.objects.filter(grant__organization=org, user_id=target.user_id).delete()
    record_change(
        organization=org,
        actor=actor,
        action="membership.changed",
        target_id=target.id,
        payload={"user_id": str(target.user_id), "role": role, "is_active": is_active},
    )
    return target


@transaction.atomic
def invite_existing_user(*, actor, organization_id, user_id):
    import hashlib
    import secrets
    from datetime import timedelta

    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from .models import Invitation

    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.id, manage=True)
    user = get_object_or_404(get_user_model(), pk=user_id, is_active=True)
    if Membership.objects.filter(organization=org, user=user, is_active=True).exists():
        raise DomainError("already_member", "User is already an active member.")
    # Reissuing an invitation invalidates the previous link, including expired links.
    now = timezone.now()
    Invitation.objects.filter(
        organization=org,
        invited_user=user,
        accepted_at=None,
        revoked_at=None,
    ).update(revoked_at=now)
    token = secrets.token_urlsafe(32)
    invitation = Invitation.objects.create(
        organization=org,
        invited_user=user,
        token_digest=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=now + timedelta(days=7),
    )
    record_change(
        organization=org,
        actor=actor,
        action="invitation.created",
        target_id=invitation.id,
        payload={"user_id": str(user.id)},
    )
    # Return ONCE to the authorized inviter for manual secure sharing; never log or emit it.
    return invitation, token


@transaction.atomic
def accept_invitation(*, actor, token):
    import hashlib

    from django.utils import timezone

    from .models import Invitation

    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied()
    digest = hashlib.sha256(token.encode()).hexdigest()
    candidate = get_object_or_404(Invitation, token_digest=digest, invited_user=actor)
    org = Organization.objects.select_for_update().get(pk=candidate.organization_id)
    invitation = get_object_or_404(
        Invitation,
        pk=candidate.pk,
        accepted_at=None,
        revoked_at=None,
        expires_at__gt=timezone.now(),
    )
    membership, created = Membership.objects.get_or_create(
        organization=org,
        user=actor,
        defaults={"role": Membership.Role.MEMBER},
    )
    if not created:
        if membership.is_active:
            raise DomainError("already_member", "User is already an active member.")
        # A new invitation never restores a previously privileged role.
        membership.role, membership.is_active = Membership.Role.MEMBER, True
        membership.save(update_fields=["role", "is_active"])
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["accepted_at"])
    record_change(
        organization=org,
        actor=actor,
        action="invitation.accepted",
        target_id=invitation.id,
        payload={"user_id": str(actor.id), "membership_id": str(membership.id)},
    )
    return membership
