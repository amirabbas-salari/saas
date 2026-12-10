"""Invitation onboarding. Product permissions and billing authority are never granted here."""

import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied

from apps.accounts.services import register_user
from apps.integrations.services import record_change
from config.exceptions import DomainError

from .models import Invitation, InvitationMail, Membership, Organization, VerifiedInvitationEmail
from .policy import PlatformPermission
from .selectors import membership_for


def normalized_email(value):
    if not isinstance(value, str):
        raise DomainError("invalid_invitation", "Valid recipient email required.", 400)
    value = value.strip().lower()
    try:
        validate_email(value)
    except ValidationError:
        raise DomainError("invalid_invitation", "Valid recipient email required.", 400) from None
    if len(value) > 254:
        raise DomainError("invalid_invitation", "Valid recipient email required.", 400)
    return value


def email_token(invitation):
    # Reconstructable only by trusted server, so delivery retries do not store plaintext secrets.
    return salted_hmac(
        "organizations.email_invitation.v1", str(invitation.pk), algorithm="sha256"
    ).hexdigest()


def public_base(*, email=False):
    base = settings.INVITATION_PUBLIC_BASE_URL.rstrip("/")
    try:
        parts = urlsplit(base)
        port = parts.port  # Validate malformed/non-numeric/out-of-range configured ports.
    except ValueError:
        raise DomainError(
            "invitation_delivery_unconfigured", "Configure a trusted HTTPS public origin.", 503
        ) from None
    if base and (
        parts.scheme not in {"http", "https"}
        or not parts.netloc
        or not parts.hostname
        or port == 0
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in {"", "/"}
        or any(ord(char) < 33 or ord(char) == 127 for char in base)
        or (parts.scheme != "https" and not settings.DEBUG)
    ):
        raise DomainError(
            "invitation_delivery_unconfigured", "Configure a trusted HTTPS public origin.", 503
        )
    if email and (
        not settings.INVITATION_EMAIL_ENABLED
        or not base
        or not settings.DEFAULT_FROM_EMAIL
        or (
            settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
            and not settings.EMAIL_HOST
        )
    ):
        raise DomainError(
            "invitation_delivery_unconfigured", "Invitation email delivery is not configured.", 503
        )
    return base


@sensitive_variables("token")
def invitation_url(token, *, email=False):
    # Fragment is never sent in HTTP URL/access logs. Landing JS submits it in POST bodies.
    return public_base(email=email) + "/join/#token=" + token


@transaction.atomic
@sensitive_variables("token")
def create_invitation(*, actor, organization_id, user_id=None, email=None, delivery="link"):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.pk, permission=PlatformPermission.MEMBERS_INVITE)
    if delivery not in {"link", "email"} or (email is not None and user_id is not None):
        raise DomainError("invalid_invitation", "Choose one invitation target.", 400)
    if email is not None:
        if delivery != "email":
            raise DomainError(
                "invalid_invitation", "Email-bound secrets must only be sent by email.", 400
            )
        public_base(email=True)
        email = normalized_email(email)
        identity = (
            VerifiedInvitationEmail.objects.select_related("user").filter(email=email).first()
        )
        user = identity.user if identity else None
        if user and not user.is_active:
            raise DomainError("invalid_invitation", "Recipient is not available.", 400)
        kind = "email"
    elif delivery == "email":
        raise DomainError("invalid_invitation", "Recipient email required.", 400)
    else:
        public_base()
        user = get_object_or_404(get_user_model(), pk=user_id, is_active=True) if user_id else None
        kind = "user" if user else "link"
    if user and Membership.objects.filter(organization=org, user=user, is_active=True).exists():
        raise DomainError("already_member", "User is already an active member.")
    pending = Invitation.objects.filter(organization=org, accepted_at=None, revoked_at=None)
    if kind == "email":
        targets = Q(kind="email", invited_email=email)
        if user:
            targets |= Q(invited_user=user)
        revoked = pending.filter(targets)
        InvitationMail.objects.filter(invitation__in=revoked, status="queued").update(
            status="cancelled"
        )
        revoked.update(revoked_at=timezone.now())
    elif kind == "user":
        revoked = pending.filter(invited_user=user)
        InvitationMail.objects.filter(invitation__in=revoked, status="queued").update(
            status="cancelled"
        )
        revoked.update(revoked_at=timezone.now())
    invitation = Invitation(
        organization=org,
        invited_user=user,
        kind=kind,
        invited_email=email or "",
        expires_at=timezone.now() + timedelta(days=7),
    )
    token = email_token(invitation) if kind == "email" else secrets.token_urlsafe(32)
    invitation.token_digest = hashlib.sha256(token.encode()).hexdigest()
    invitation.save()
    if kind == "email":
        InvitationMail.objects.create(invitation=invitation)
    record_change(
        organization=org,
        actor=actor,
        action="invitation.created",
        target_id=invitation.pk,
        payload={"user_id": str(user.pk)} if user else {},
    )
    return invitation, None if kind == "email" else token


@sensitive_variables("token")
def locked_invitation(token):
    if not isinstance(token, str) or not 32 <= len(token) <= 128:
        from django.http import Http404

        raise Http404
    digest = hashlib.sha256(token.encode()).hexdigest()
    candidate = get_object_or_404(Invitation, token_digest=digest)
    org = Organization.objects.select_for_update().get(pk=candidate.organization_id)
    return org, get_object_or_404(
        Invitation,
        pk=candidate.pk,
        accepted_at=None,
        revoked_at=None,
        expires_at__gt=timezone.now(),
    )


def _bind_email(invitation, user):
    if invitation.kind != "email":
        return
    # Global email uniqueness resolves concurrent accepts across different organizations.
    try:
        with transaction.atomic():
            identity, _ = VerifiedInvitationEmail.objects.get_or_create(
                email=invitation.invited_email, defaults={"user": user}
            )
    except IntegrityError:
        identity = VerifiedInvitationEmail.objects.get(email=invitation.invited_email)
    if identity.user_id != user.pk:
        raise DomainError("invitation_login_required", "Sign in with the invited account.", 409)


def _join(org, invitation, user):
    if invitation.invited_user_id is not None and invitation.invited_user_id != user.pk:
        from django.http import Http404

        raise Http404
    _bind_email(invitation, user)
    membership, created = Membership.objects.get_or_create(
        organization=org, user=user, defaults={"role": Membership.Role.MEMBER}
    )
    if not created:
        if membership.is_active:
            raise DomainError("already_member", "User is already an active member.")
        membership.role, membership.is_active = Membership.Role.MEMBER, True
        membership.save(update_fields=["role", "is_active"])
    membership.permission_overrides.all().delete()
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["accepted_at"])
    InvitationMail.objects.filter(invitation=invitation, status="queued").update(status="cancelled")
    record_change(
        organization=org,
        actor=user,
        action="invitation.accepted",
        target_id=invitation.pk,
        payload={"user_id": str(user.pk), "membership_id": str(membership.pk)},
    )
    return membership


@transaction.atomic
@sensitive_variables("token")
def accept(*, actor, token):
    if not actor.is_authenticated:
        raise PermissionDenied()
    # Account registration and organization creation lock user before org; keep that order.
    user = get_object_or_404(
        get_user_model().objects.select_for_update(), pk=actor.pk, is_active=True
    )
    org, invitation = locked_invitation(token)
    return _join(org, invitation, user)


@transaction.atomic
@sensitive_variables("token", "password", "password_confirm")
def register_and_join(*, token, username, password, password_confirm):
    org, invitation = locked_invitation(token)
    if invitation.invited_user_id or (
        invitation.kind == "email"
        and VerifiedInvitationEmail.objects.filter(email=invitation.invited_email).exists()
    ):
        raise DomainError("invitation_login_required", "Sign in with the invited account.")
    user = register_user(username=username, password=password, password_confirm=password_confirm)
    return user, _join(org, invitation, user)


@transaction.atomic
@sensitive_variables("token")
def inspect(*, token):
    org, invitation = locked_invitation(token)
    requires_login = invitation.invited_user_id is not None or (
        invitation.kind == "email"
        and VerifiedInvitationEmail.objects.filter(email=invitation.invited_email).exists()
    )
    return {
        "organization_name": org.name,
        "expires_at": invitation.expires_at,
        "registration_allowed": not requires_login,
        "kind": invitation.kind,
    }


@transaction.atomic
def revoke(*, actor, organization_id, invitation_id):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.pk, permission=PlatformPermission.MEMBERS_INVITE)
    invitation = get_object_or_404(Invitation, pk=invitation_id, organization=org)
    if invitation.accepted_at:
        raise DomainError("invitation_already_accepted", "Suspend the membership instead.")
    if invitation.revoked_at is None:
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["revoked_at"])
        InvitationMail.objects.filter(invitation=invitation, status="queued").update(
            status="cancelled"
        )
        record_change(
            organization=org, actor=actor, action="invitation.revoked", target_id=invitation.pk
        )
    return invitation
