import uuid

from django.conf import settings
from django.db import models

from .policy import MAX_BODY_LENGTH, MAX_TITLE_LENGTH, Category


class Notification(models.Model):
    """Immutable recipient-scoped intent, including suppressed requests for deduplication."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    source = models.CharField(max_length=80)
    dispatch = models.ForeignKey("NotificationDispatch", on_delete=models.PROTECT, null=True)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, null=True)
    notice = models.ForeignKey("OfficialNotice", on_delete=models.PROTECT, null=True, blank=True)
    category = models.CharField(max_length=24, choices=Category.choices)
    title = models.CharField(max_length=MAX_TITLE_LENGTH)
    body = models.TextField(max_length=MAX_BODY_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["organization", "recipient", "-created_at", "id"],
                name="notification_recipient_inbox",
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(category="official_notice", notice__isnull=False)
                    | (~models.Q(category="official_notice") & models.Q(notice__isnull=True))
                ),
                name="notification_official_notice_link",
            ),
            models.UniqueConstraint(fields=["notice", "recipient"], name="notice_unique_recipient"),
            models.UniqueConstraint(
                fields=["organization", "recipient", "idempotency_key"],
                name="notification_recipient_key",
            ),
            models.CheckConstraint(
                condition=models.Q(category__in=Category.values), name="notification_known_category"
            ),
        ]


class Delivery(models.Model):
    """In-app delivery means committed inbox visibility, NOT seen by a human."""

    class Channel(models.TextChoices):
        IN_APP = "in_app", "In application"

    class Status(models.TextChoices):
        DELIVERED = "delivered", "Visible in inbox"
        SUPPRESSED = "suppressed", "Suppressed by recipient preference"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.ForeignKey(Notification, on_delete=models.PROTECT)
    channel = models.CharField(max_length=24, choices=Channel.choices, default=Channel.IN_APP)
    status = models.CharField(max_length=24, choices=Status.choices)
    delivered_at = models.DateTimeField(null=True)
    read_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["notification", "channel"], name="notification_channel_delivery"
            ),
            models.CheckConstraint(
                condition=models.Q(channel="in_app"), name="notification_supported_channel"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="delivered", delivered_at__isnull=False)
                    | models.Q(status="suppressed", delivered_at__isnull=True, read_at__isnull=True)
                ),
                name="notification_delivery_state",
            ),
            models.CheckConstraint(
                condition=models.Q(read_at__isnull=True)
                | models.Q(read_at__gte=models.F("delivered_at")),
                name="notification_read_after_delivery",
            ),
        ]


class Preference(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    activity_enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user"], name="notification_user_preference"
            )
        ]


class OfficialNotice(models.Model):
    """Immutable org-scoped publication and send-time audience snapshot via Notification rows."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    title = models.CharField(max_length=MAX_TITLE_LENGTH)
    body = models.TextField(max_length=MAX_BODY_LENGTH)
    audience = models.CharField(
        max_length=12,
        choices=[
            ("all", "All active members at send time"),
            ("selected", "Selected active members"),
        ],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"], name="official_notice_org_key"
            )
        ]


class NotificationDispatch(models.Model):
    """Immutable bounded publication, possibly spanning organizations of one service."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.PROTECT, null=True
    )
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, null=True)
    idempotency_key = models.UUIDField()
    category = models.CharField(
        max_length=24, choices=[("activity", "Ordinary"), ("official_notice", "Official")]
    )
    title = models.CharField(max_length=MAX_TITLE_LENGTH)
    body = models.TextField(max_length=MAX_BODY_LENGTH)
    # Explicit immutable request selector; actual snapshot is linked Notification rows.
    selected_recipients = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(organization__isnull=False) | models.Q(product__isnull=False),
                name="dispatch_has_scope",
            ),
            models.CheckConstraint(
                condition=models.Q(category__in=["activity", "official_notice"]),
                name="dispatch_known_category",
            ),
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                condition=models.Q(product=None),
                name="dispatch_org_key",
            ),
            models.UniqueConstraint(
                fields=["product", "organization", "idempotency_key"],
                condition=models.Q(organization__isnull=False),
                name="dispatch_org_product_key",
            ),
            models.UniqueConstraint(
                fields=["product", "idempotency_key"],
                condition=models.Q(organization=None),
                name="dispatch_global_product_key",
            ),
        ]


class WebSocketTicket(models.Model):
    """One-use secret digest, never the plaintext ticket; retained only for short-lived auth."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    digest = models.CharField(max_length=64, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.CASCADE)
    session = models.ForeignKey("sessions.Session", on_delete=models.CASCADE)
    origin = models.CharField(max_length=300)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
