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
    # Store only exception class, not potentially sensitive transport response bodies.
    last_error = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["occurred_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "aggregate_version"], name="unique_org_event_version"
            )
        ]
        indexes = [
            models.Index(
                fields=["available_at"],
                condition=models.Q(published_at=None),
                name="pending_outbox_idx",
            )
        ]


class InboxReceipt(models.Model):
    consumer = models.CharField(max_length=100)
    event_id = models.UUIDField()
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["consumer", "event_id"], name="unique_consumer_event")
        ]
