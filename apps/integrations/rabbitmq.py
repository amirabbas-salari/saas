"""RabbitMQ transport. Connections are worker-only, never opened during HTTP startup."""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import aio_pika
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections

from .contracts import (
    EventConflict,
    InvalidEnvelope,
    canonical_bytes,
    decode_envelope,
    validate_envelope,
)
from .services import consume_event, validate_consumer_name


@dataclass(frozen=True)
class RabbitConfig:
    url: str = field(repr=False)
    exchange: str
    queue: str

    @classmethod
    def load(cls):
        url = settings.INTEGRATIONS_RABBITMQ_URL
        try:
            parts = urlsplit(url)
            valid = (
                parts.scheme in {"amqp", "amqps"}
                and parts.hostname
                and parts.port != 0
                and bool(parts.username)
                and bool(parts.password)
            )
            if (
                not settings.DEBUG
                and parts.scheme != "amqps"
                and parts.hostname not in {"127.0.0.1", "localhost", "::1"}
            ):
                valid = False
        except ValueError:
            valid = False
        names = (settings.INTEGRATIONS_EXCHANGE, settings.INTEGRATIONS_QUEUE)
        if not valid or any(
            not isinstance(name, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,150}", name)
            or name.startswith("amq.")
            for name in names
        ):
            raise ImproperlyConfigured(
                "Set explicit RabbitMQ URL/topology; production remote AMQP requires TLS."
            )
        return cls(url=url, exchange=names[0], queue=names[1])


async def open_connection(config):
    # Third-party connection diagnostics can contain usernames/URLs. Do not emit them.
    for name in ("aio_pika", "aiormq"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
        for logger_name in tuple(logging.root.manager.loggerDict):
            if logger_name == name or logger_name.startswith(name + "."):
                logging.getLogger(logger_name).disabled = True
    return await aio_pika.connect(config.url, timeout=5, heartbeat=30)


async def topology(connection, config):
    channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
    await channel.set_qos(prefetch_count=1)
    exchange = await channel.declare_exchange(
        config.exchange, aio_pika.ExchangeType.TOPIC, durable=True
    )
    queue = await channel.declare_queue(config.queue, durable=True)
    await queue.bind(exchange, routing_key="#")
    # Quarantine is per subscription; confirm the new durable message BEFORE acking the original.
    dlq = await channel.declare_queue(config.queue + ".dead", durable=True)
    return channel, exchange, queue, dlq


async def close_connection(connection):
    if connection is not None:
        await asyncio.wait_for(connection.close(), timeout=2)


async def _publish(config, event):
    connection = None
    try:
        connection = await open_connection(config)
        _, exchange, _, _ = await asyncio.wait_for(topology(connection, config), timeout=10)
        await exchange.publish(
            aio_pika.Message(
                canonical_bytes(event),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=event["event_id"],
                type=event["type"],
            ),
            routing_key=event["type"],
            mandatory=True,
            timeout=5,
        )
    finally:
        await close_connection(connection)


def publish_envelope(envelope):
    # Called by the synchronous outbox worker, outside an existing asyncio event loop.
    event = validate_envelope(envelope)
    config = RabbitConfig.load()
    asyncio.run(asyncio.wait_for(_publish(config, event), timeout=12))


def _apply(consumer, event, handler):
    close_old_connections()
    try:
        return consume_event(consumer=consumer, envelope=event, handler=handler)
    finally:
        close_old_connections()


async def handle_delivery(message, channel, config, *, consumer, handler, attempts, retry_seconds):
    error = None
    try:
        event = decode_envelope(message.body)
    except InvalidEnvelope as exc:
        error = exc
    else:
        for attempt in range(attempts):
            try:
                await asyncio.to_thread(_apply, consumer, event, handler)
                await message.ack()  # DB commit (or verified duplicate) precedes ACK.
                return
            except (InvalidEnvelope, EventConflict) as exc:
                error = exc
                break
            except Exception as exc:
                error = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(min(retry_seconds * 2**attempt, 30))
    # Never include exception text, credentials, or request bodies in application logs/headers.
    await channel.default_exchange.publish(
        aio_pika.Message(
            message.body,
            content_type=message.content_type,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=message.message_id,
            headers={"failure_class": type(error).__name__[:120], "consumer": consumer},
        ),
        routing_key=config.queue + ".dead",
        mandatory=True,
        timeout=5,
    )
    await message.ack()
    # If quarantine publish/ACK fails, propagate and close the connection. Unacked original
    # is redelivered; publish-before-ACK can duplicate DLQ entries, never promises exactly once.


async def consume(config, *, consumer, handler, once=False):
    validate_consumer_name(consumer)
    attempts = settings.INTEGRATIONS_CONSUMER_MAX_ATTEMPTS
    delay = settings.INTEGRATIONS_CONSUMER_RETRY_SECONDS
    if (
        type(attempts) is not int
        or not 1 <= attempts <= 10
        or type(delay) not in {int, float}
        or not 0 <= delay <= 30
    ):
        raise ImproperlyConfigured("Invalid consumer retry settings.")
    connection = None
    try:
        connection = await open_connection(config)
        channel, _, queue, _ = await asyncio.wait_for(topology(connection, config), timeout=10)
        if once:
            message = await queue.get(fail=False, timeout=5)
            if message is not None:
                await handle_delivery(
                    message,
                    channel,
                    config,
                    consumer=consumer,
                    handler=handler,
                    attempts=attempts,
                    retry_seconds=delay,
                )
            return
        async with queue.iterator() as messages:
            async for message in messages:
                await handle_delivery(
                    message,
                    channel,
                    config,
                    consumer=consumer,
                    handler=handler,
                    attempts=attempts,
                    retry_seconds=delay,
                )
    finally:
        await close_connection(connection)


async def replay_dead_letter(config, *, actor, event_id):
    """Explicit head-only replay; confirmed republish then local history then original ACK."""
    from .contracts import envelope_digest
    from .models import DeadLetterReplay
    from .services import require_replay_operator

    def authorize():
        close_old_connections()
        try:
            require_replay_operator(actor)
        finally:
            close_old_connections()

    await asyncio.to_thread(authorize)
    connection = None
    try:
        connection = await open_connection(config)
        channel, _, _, queue = await asyncio.wait_for(topology(connection, config), timeout=10)
        message = await queue.get(fail=False, timeout=5)
        if message is None:
            raise ValueError("No dead letter available.")
        try:
            event = decode_envelope(message.body)
            if event["event_id"] != str(event_id):
                raise ValueError("Requested event is not at the head of the dead-letter queue.")
            await channel.default_exchange.publish(
                aio_pika.Message(
                    message.body,
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    message_id=event["event_id"],
                ),
                routing_key=config.queue,
                mandatory=True,
                timeout=5,
            )

            def record_replay():
                close_old_connections()
                try:
                    DeadLetterReplay.objects.create(
                        actor=actor,
                        event_id=event["event_id"],
                        body_digest=envelope_digest(event),
                        queue=config.queue,
                    )
                finally:
                    close_old_connections()

            await asyncio.to_thread(record_replay)
            await message.ack()
        except Exception:
            if not message.processed:
                await message.reject(requeue=True)
            raise
    finally:
        await close_connection(connection)
