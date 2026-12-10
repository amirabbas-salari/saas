import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from .policy import PlatformPermission


class Organization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)
    # Serialization lock and monotonic event sequence for this tenant.
    version = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["created_at", "id"]


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Admin"
        MEMBER = "member", "Member"
        MEMBER_MANAGER = "member_manager", "Member manager"
        PRODUCT_MANAGER = "product_manager", "Product access manager"
        AUDITOR = "auditor", "Auditor"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    role = models.CharField(max_length=24, choices=Role.choices, default=Role.MEMBER)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "user"], name="unique_org_user"),
            models.CheckConstraint(
                condition=models.Q(
                    role__in=[
                        "owner",
                        "admin",
                        "member",
                        "member_manager",
                        "product_manager",
                        "auditor",
                    ]
                ),
                name="valid_membership_role",
            ),
        ]


class Invitation(models.Model):
    """User-bound, email-bound, or deliberately transferable single-use link."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    invited_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    kind = models.CharField(
        max_length=8,
        default="user",
        choices=[
            ("user", "Existing user"),
            ("link", "Transferable link"),
            ("email", "Email recipient"),
        ],
    )
    invited_email = models.EmailField(blank=True, default="", max_length=254)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(kind="user", invited_user__isnull=False, invited_email="")
                    | models.Q(kind="link", invited_user__isnull=True, invited_email="")
                    | (models.Q(kind="email") & ~models.Q(invited_email=""))
                ),
                name="invitation_target_shape",
            ),
            models.UniqueConstraint(
                fields=["organization", "invited_email"],
                condition=models.Q(kind="email", accepted_at=None, revoked_at=None),
                name="unique_pending_email_invitation",
            ),
            models.UniqueConstraint(
                fields=["organization", "invited_user"],
                condition=models.Q(accepted_at=None, revoked_at=None),
                name="unique_pending_invitation",
            ),
        ]


class MembershipPermission(models.Model):
    """An allow/deny override within one membership, never a global User permission."""

    membership = models.ForeignKey(
        Membership, on_delete=models.CASCADE, related_name="permission_overrides"
    )
    code = models.CharField(max_length=32, choices=PlatformPermission.choices)
    is_allowed = models.BooleanField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "code"], name="unique_membership_permission"
            ),
            models.CheckConstraint(
                condition=models.Q(code__in=PlatformPermission.values),
                name="known_platform_permission",
            ),
        ]


class OrganizationCreation(models.Model):
    """Immutable self-service creation receipt; retries never mint duplicate tenants."""

    organization = models.OneToOneField(Organization, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    name = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "idempotency_key"], name="org_self_creation_key"
            )
        ]


class VerifiedInvitationEmail(models.Model):
    """Mailbox possession proven by a non-public emailed invitation, NOT User.email matching."""

    email = models.EmailField(max_length=254, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    verified_at = models.DateTimeField(auto_now_add=True)


class InvitationMail(models.Model):
    """Durable delivery intent. Never persists the raw invitation token or message body."""

    invitation = models.OneToOneField(Invitation, on_delete=models.PROTECT)
    status = models.CharField(
        max_length=12,
        default="queued",
        choices=[
            ("queued", "Queued"),
            ("sent", "Accepted by mail backend"),
            ("failed", "Failed"),
            ("cancelled", "Cancelled"),
        ],
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=80, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_attempt_at", "id"], name="invitation_mail_due_idx")
        ]
