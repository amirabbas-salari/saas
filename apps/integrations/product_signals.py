"""Independent, privacy-scoped RabbitMQ invalidations, not generic ordered events."""

import asyncio
import json
from datetime import timedelta

import aio_pika
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from .models import ProductSignal
from .rabbitmq import RabbitConfig, close_connection, open_connection

EXCHANGE = "saas.products.v1"


def routing_key(mapping):
    return f"product.{mapping.product_id}.org.{mapping.organization_id}"


def queue_name(mapping):
    return f"saas.product.{mapping.product_id}.{mapping.organization_id}.v1"


async def configure_queue(mapping):
    conn = await open_connection(RabbitConfig.load())
    try:
        channel = await conn.channel(publisher_confirms=True, on_return_raises=True)
        exchange = await channel.declare_exchange(
            EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        name = queue_name(mapping)
        await channel.declare_queue(name + ".dead", durable=True)
        queue = await channel.declare_queue(
            name,
            durable=True,
            arguments={
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": name + ".dead",
            },
        )
        await queue.bind(exchange, routing_key=routing_key(mapping))
    finally:
        await close_connection(conn)


async def _publish(mapping, envelope):
    conn = await open_connection(RabbitConfig.load())
    try:
        channel = await conn.channel(publisher_confirms=True, on_return_raises=True)
        exchange = await channel.declare_exchange(
            EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        await exchange.publish(
            aio_pika.Message(
                json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode(),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=envelope["event_id"],
                type=envelope["type"],
            ),
            routing_key=routing_key(mapping),
            mandatory=True,
            timeout=5,
        )
    finally:
        await close_connection(conn)


def publish_signal(mapping, envelope):
    asyncio.run(asyncio.wait_for(_publish(mapping, envelope), timeout=12))


def deliver_product_signal(publish=publish_signal):
    if not connection.features.has_select_for_update_skip_locked:
        raise RuntimeError("Product signal delivery requires PostgreSQL.")
    with transaction.atomic():
        row = (
            ProductSignal.objects.select_for_update(skip_locked=True)
            .filter(published_at=None, failed_at=None, available_at__lte=timezone.now())
            .order_by("created_at", "pk")
            .first()
        )
        if row is None:
            return False
        mapping = row.mapping
        row.attempts += 1
        try:
            publish(
                mapping,
                {
                    "event_id": str(row.pk),
                    "type": "product.state_changed",
                    "schema_version": 1,
                    "product_id": str(mapping.product_id),
                    "organization_id": str(mapping.organization_id),
                    "organization_version": row.organization_version,
                    "occurred_at": row.created_at.isoformat(),
                },
            )
        except Exception as exc:
            row.last_error = type(exc).__name__[:120]
            row.available_at = timezone.now() + timedelta(
                seconds=min(2 ** min(row.attempts, 12), 3600)
            )
            if row.attempts >= settings.INTEGRATIONS_OUTBOX_MAX_ATTEMPTS:
                row.failed_at = timezone.now()
        else:
            row.published_at = timezone.now()
            row.last_error = ""
        row.save(
            update_fields=["attempts", "available_at", "failed_at", "last_error", "published_at"]
        )
        return True


@transaction.atomic
def replay_failed_signal(*, actor, event_id):
    """Schedule unchanged scoped evidence for retry; never publish inside the request."""
    from django.shortcuts import get_object_or_404

    from .models import ProductSignalReplay
    from .services import require_replay_operator

    require_replay_operator(actor)
    row = get_object_or_404(
        ProductSignal.objects.select_for_update(),
        pk=event_id,
        failed_at__isnull=False,
        published_at=None,
    )
    ProductSignalReplay.objects.create(signal=row, actor=actor, previous_attempts=row.attempts)
    row.attempts, row.failed_at, row.last_error = 0, None, ""
    row.available_at = timezone.now()
    row.save(update_fields=["attempts", "failed_at", "available_at", "last_error"])
    return row
