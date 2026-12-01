from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEntry

from .models import InboxReceipt, OutboxEvent


def record_change(*, organization, actor, action, target_id, payload=None):
    """Caller MUST hold the Organization row lock inside its business transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("record_change requires a business transaction")
    organization.version += 1
    organization.save(update_fields=["version"])
    AuditEntry.objects.create(
        organization=organization,
        actor=actor,
        action=action,
        target_id=target_id,
        metadata=payload or {},
    )
    OutboxEvent.objects.create(
        organization=organization,
        aggregate_version=organization.version,
        event_type=action,
        payload={"target_id": str(target_id), **(payload or {})},
    )


def deliver_one(publish):
    """At-least-once; publish(envelope) must await durable acknowledgement and time out.

    The row lock spans the bounded transport call. A crash after acknowledgement may
    redeliver the same event ID. Order is NOT guaranteed: consumers need version guards
    and reconciliation. A production transport/worker is intentionally not selected yet.
    """
    if not connection.features.has_select_for_update_skip_locked:
        raise RuntimeError("Outbox delivery requires PostgreSQL row locks")
    with transaction.atomic():
        event = (
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(published_at=None, available_at__lte=timezone.now())
            .order_by("occurred_at", "id")
            .first()
        )
        if event is None:
            return False
        event.attempts += 1
        try:
            publish(
                {
                    "event_id": str(event.id),
                    "type": event.event_type,
                    "schema_version": event.schema_version,
                    "organization_id": str(event.organization_id),
                    "aggregate_version": event.aggregate_version,
                    "occurred_at": event.occurred_at.isoformat(),
                    "payload": event.payload,
                }
            )
        except Exception as exc:
            event.last_error = type(exc).__name__[:120]
            event.available_at = timezone.now() + timedelta(
                seconds=min(2 ** min(event.attempts, 12), 3600)
            )
        else:
            event.published_at = timezone.now()
            event.last_error = ""
        event.save(update_fields=["attempts", "last_error", "available_at", "published_at"])
        return True


@transaction.atomic
def consume_once(*, consumer, event_id, handler):
    """Deduplicates local DB effects only; external effects require another outbox."""
    try:
        with transaction.atomic():
            InboxReceipt.objects.create(consumer=consumer, event_id=event_id)
    except IntegrityError:
        if InboxReceipt.objects.filter(consumer=consumer, event_id=event_id).exists():
            return False
        raise
    handler()
    return True
