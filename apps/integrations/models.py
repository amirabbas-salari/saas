import uuid

from django.db import models
from django.utils import timezone


class OutboxEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    aggregate_version = models.PositiveBigIntegerField()
    event_type = models.CharField(max_length=120)
    schema_version = models.PositiveSmallIntegerField(default=1)
    payload = models.JSONField(default=dict)
    occurred_at = models.DateTimeField(auto_now_add=True)
    available_at = models.DateTimeField(default=timezone.now)
    published_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    failed_at = models.DateTimeField(null=True, blank=True)
    replay_count = models.PositiveIntegerField(default=0)
    # Store only exception class, not potentially sensitive transport response bodies.
    last_error = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["occurred_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "aggregate_version"], name="unique_org_event_version"
            )
        ]
        permissions = [("replay_integrations", "Can replay failed integration deliveries")]
        indexes = [
            models.Index(
                fields=["available_at"],
                condition=models.Q(published_at=None, failed_at=None),
                name="pending_outbox_idx",
            )
        ]


class InboxReceipt(models.Model):
    consumer = models.CharField(max_length=100)
    event_id = models.UUIDField()
    processed_at = models.DateTimeField(auto_now_add=True)
    envelope_digest = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["consumer", "event_id"], name="unique_consumer_event")
        ]


class ConsumerCheckpoint(models.Model):
    """Local processing position; UUID scope, not an ORM dependency on a remote tenant."""

    consumer = models.CharField(max_length=100)
    organization_id = models.UUIDField()
    last_version = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["consumer", "organization_id"], name="unique_consumer_org_checkpoint"
            )
        ]


class OutboxReplay(models.Model):
    event = models.ForeignKey(OutboxEvent, on_delete=models.PROTECT)
    actor = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    previous_attempts = models.PositiveIntegerField()

    class Meta:
        ordering = ["created_at", "id"]


class DeadLetterReplay(models.Model):
    event_id = models.UUIDField()
    actor = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    body_digest = models.CharField(max_length=64)
    queue = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)


class UserServiceIdentity(models.Model):
    """Global user mapping per product; never an authorization or proof of remote existence."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey("accounts.User", on_delete=models.PROTECT)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    external_id = models.CharField(max_length=160)
    bound_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="bound_service_users"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product_id", "id"]
        permissions = [
            ("manage_service_identities", "Can bind verified external service identities")
        ]
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="identity_user_product"),
            models.UniqueConstraint(
                fields=["product", "external_id"], name="identity_product_remote_user"
            ),
        ]


class OrganizationServiceIdentity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    external_id = models.CharField(max_length=160)
    bound_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="bound_service_organizations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "product"], name="identity_org_product"
            ),
            models.UniqueConstraint(
                fields=["product", "external_id"], name="identity_product_remote_org"
            ),
        ]


class ProductEntitlementSync(models.Model):
    """Desired revision != product applied revision. Broker confirms never acknowledge it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    revision = models.PositiveBigIntegerField(default=0)
    applied_revision = models.PositiveBigIntegerField(default=0)
    exported_revision = models.PositiveBigIntegerField(default=0)
    exported_digest = models.CharField(max_length=64, blank=True, default="")
    acknowledged_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "product"], name="product_entitlement_sync_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(applied_revision__lte=models.F("revision")),
                name="sync_applied_not_ahead",
            ),
            models.CheckConstraint(
                condition=models.Q(exported_revision__lte=models.F("revision")),
                name="sync_export_not_ahead",
            ),
        ]
