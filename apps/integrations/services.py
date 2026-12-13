from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.audit.models import AuditEntry
from apps.audit.policy import validated_metadata

from .contracts import (
    EventConflict,
    SequenceGap,
    canonical_bytes,
    envelope_digest,
    validate_envelope,
)
from .models import ConsumerCheckpoint, InboxReceipt, OutboxEvent, OutboxReplay


def record_change(*, organization, actor, action, target_id, payload=None):
    """Caller MUST hold the Organization row lock inside its business transaction."""
    if not connection.in_atomic_block:
        raise RuntimeError("record_change requires a business transaction")
    payload = validated_metadata(action=action, payload={} if payload is None else payload)
    # Nested domain services may hold distinct instances of this same locked tenant.
    # Increment in SQL rather than overwriting the sequence from a stale Python object.
    type(organization).objects.filter(pk=organization.pk).update(version=F("version") + 1)
    organization.refresh_from_db(fields=["version"])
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
    # Product peers receive scoped invalidations, never the complete private tenant stream.
    from .models import OrganizationServiceIdentity, ProductSignal

    mappings = OrganizationServiceIdentity.objects.filter(organization=organization)
    if action in {"commercial.entitlements_changed", "billing.payment_verified"}:
        mappings = mappings.filter(product_id=payload["product_id"])
    elif action == "service_identity.organization_bound":
        mappings = mappings.filter(pk=target_id)
    elif action not in {
        "membership.changed",
        "membership.access_changed",
        "invitation.accepted",
        "organization.ownership_transferred",
    }:
        return
    ProductSignal.objects.bulk_create(
        [
            ProductSignal(mapping=mapping, organization_version=organization.version)
            for mapping in mappings
        ]
    )


def deliver_one(publish):
    """At-least-once; publish(envelope) must await durable acknowledgement and time out.

    The row lock spans the bounded transport call. A crash after acknowledgement may
    redeliver the same event ID. Order is NOT guaranteed: consumers need version guards
    and reconciliation. RabbitMQ confirms are supplied by the transport adapter.
    """
    max_attempts = settings.INTEGRATIONS_OUTBOX_MAX_ATTEMPTS
    if type(max_attempts) is not int or not 1 <= max_attempts <= 100:
        raise ValueError("Invalid outbox retry limit.")
    if not connection.features.has_select_for_update_skip_locked:
        raise RuntimeError("Outbox delivery requires PostgreSQL row locks")
    with transaction.atomic():
        event = (
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(published_at=None, failed_at=None, available_at__lte=timezone.now())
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
            if event.attempts >= max_attempts:
                event.failed_at = timezone.now()
            event.available_at = timezone.now() + timedelta(
                seconds=min(2 ** min(event.attempts, 12), 3600)
            )
        else:
            event.published_at = timezone.now()
            event.last_error = ""
        event.save(
            update_fields=["attempts", "last_error", "available_at", "published_at", "failed_at"]
        )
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


@transaction.atomic
def replay_failed_event(*, actor, event_id):
    """Human repair of a failed publication; never edit its ID, body, version or timestamp."""
    require_replay_operator(actor)
    event = get_object_or_404(OutboxEvent.objects.select_for_update(), pk=event_id)
    if event.published_at is not None or event.failed_at is None:
        raise ValueError("Only failed, unpublished events can be replayed.")
    OutboxReplay.objects.create(event=event, actor=actor, previous_attempts=event.attempts)
    event.failed_at, event.last_error, event.attempts = None, "", 0
    event.available_at = timezone.now()
    event.replay_count += 1
    event.save(
        update_fields=["failed_at", "last_error", "attempts", "available_at", "replay_count"]
    )
    return event


def validate_consumer_name(consumer):
    import re

    if not isinstance(consumer, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", consumer):
        raise ValueError("Invalid consumer name.")


@transaction.atomic
def consume_event(*, consumer, envelope, handler):
    """Ordered, deduplicated LOCAL DB effects only. Gaps fail closed pending replay/repair."""
    import json

    if connection.vendor != "postgresql":
        raise RuntimeError("Ordered consumers require PostgreSQL row locks.")
    validate_consumer_name(consumer)
    event = validate_envelope(envelope)
    digest = envelope_digest(event)
    checkpoint, _ = ConsumerCheckpoint.objects.get_or_create(
        consumer=consumer, organization_id=event["organization_id"]
    )
    checkpoint = ConsumerCheckpoint.objects.select_for_update().get(pk=checkpoint.pk)
    receipt = InboxReceipt.objects.filter(consumer=consumer, event_id=event["event_id"]).first()
    if receipt:
        if receipt.envelope_digest != digest:
            raise EventConflict("Event ID reused with a different envelope.")
        return False
    if event["aggregate_version"] <= checkpoint.last_version:
        raise EventConflict("Aggregate version already processed with a different event ID.")
    if event["aggregate_version"] != checkpoint.last_version + 1:
        raise SequenceGap("Missing earlier organization event; replay or reconciliation required.")
    # Insert first to prevent a concurrent reused event ID across DIFFERENT organization locks
    # from executing a handler. A handler failure rolls the receipt back too.
    try:
        with transaction.atomic():
            InboxReceipt.objects.create(
                consumer=consumer, event_id=event["event_id"], envelope_digest=digest
            )
    except IntegrityError as exc:
        if InboxReceipt.objects.filter(consumer=consumer, event_id=event["event_id"]).exists():
            raise EventConflict("Event ID conflicts with another organization stream.") from exc
        raise
    import inspect

    result = handler(json.loads(canonical_bytes(event)))
    if inspect.isawaitable(result) or inspect.isgenerator(result) or inspect.isasyncgen(result):
        if inspect.iscoroutine(result) or inspect.isgenerator(result):
            result.close()
        raise TypeError("Handler must execute synchronously, not return a coroutine/generator.")
    checkpoint.last_version = event["aggregate_version"]
    checkpoint.save(update_fields=["last_version"])
    return True


def require_replay_operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("integrations.replay_integrations")
    ):
        raise PermissionDenied(
            "Active central staff with integrations.replay_integrations required."
        )
