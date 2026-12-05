"""Real broker tests: enabled in CI with PostgreSQL + RabbitMQ, never silently mocked."""

import asyncio
import os
import uuid

import aio_pika
import pytest

from apps.integrations.models import ConsumerCheckpoint, DeadLetterReplay, InboxReceipt
from apps.integrations.rabbitmq import (
    RabbitConfig,
    close_connection,
    consume,
    open_connection,
    publish_envelope,
    replay_dead_letter,
    topology,
)
from apps.organizations.models import Organization

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.environ.get("TEST_RABBITMQ") != "1",
        reason="requires explicit real RabbitMQ test service",
    ),
]


@pytest.fixture
def broker(settings):
    suffix = uuid.uuid4().hex
    settings.INTEGRATIONS_EXCHANGE = "test.events." + suffix
    settings.INTEGRATIONS_QUEUE = "test.queue." + suffix
    settings.INTEGRATIONS_CONSUMER_MAX_ATTEMPTS = 1
    settings.INTEGRATIONS_CONSUMER_RETRY_SECONDS = 0
    config = RabbitConfig.load()
    yield config

    async def cleanup():
        connection = await open_connection(config)
        try:
            channel = await connection.channel()
            await channel.queue_delete(config.queue, if_unused=False, if_empty=False)
            await channel.queue_delete(config.queue + ".dead", if_unused=False, if_empty=False)
            await channel.exchange_delete(config.exchange, if_unused=False)
        finally:
            await close_connection(connection)

    asyncio.run(cleanup())


def event(org, version=1):
    return {
        "event_id": str(uuid.uuid4()),
        "organization_id": str(org.pk),
        "type": "organization.created",
        "schema_version": 1,
        "aggregate_version": version,
        "occurred_at": "2026-11-30T00:00:00Z",
        "payload": {"target_id": str(org.pk)},
    }


def test_real_publish_consume_and_duplicate_after_simulated_missing_ack(broker, org):
    value = event(org)

    def handler(envelope):
        Organization.objects.filter(pk=org.pk).update(name="Handled once")

    publish_envelope(value)
    asyncio.run(consume(broker, consumer="live", handler=handler, once=True))
    # Publish the same event again, as would happen if a publisher/ACK crashed after commit.
    publish_envelope(value)
    asyncio.run(consume(broker, consumer="live", handler=handler, once=True))
    org.refresh_from_db()
    assert org.name == "Handled once"
    assert InboxReceipt.objects.filter(consumer="live").count() == 1
    assert ConsumerCheckpoint.objects.get(consumer="live").last_version == 1


def test_real_poison_message_is_quarantined(broker):
    async def send():
        connection = await open_connection(broker)
        try:
            channel, exchange, _, _ = await topology(connection, broker)
            await exchange.publish(
                aio_pika.Message(b"not-json"), routing_key="bad", mandatory=True, timeout=5
            )
        finally:
            await close_connection(connection)

    asyncio.run(send())
    asyncio.run(
        consume(
            broker,
            consumer="live",
            handler=lambda event: pytest.fail("Poison handler called"),
            once=True,
        )
    )

    async def check():
        connection = await open_connection(broker)
        try:
            _, _, queue, dead = await topology(connection, broker)
            message = await dead.get(timeout=5)
            assert (
                message.body == b"not-json"
                and message.headers["failure_class"] == "InvalidEnvelope"
            )
            await message.ack()
            assert await queue.get(fail=False) is None
        finally:
            await close_connection(connection)

    asyncio.run(check())


def test_real_gap_repair_with_controlled_dead_letter_replay(broker, org, platform_operator):
    first, second = event(org), event(org, 2)
    handled = []

    def handler(envelope):
        handled.append(envelope["aggregate_version"])

    publish_envelope(second)
    asyncio.run(consume(broker, consumer="live", handler=handler, once=True))
    assert handled == [] and not InboxReceipt.objects.exists()
    publish_envelope(first)
    asyncio.run(consume(broker, consumer="live", handler=handler, once=True))
    asyncio.run(
        replay_dead_letter(broker, actor=platform_operator, event_id=uuid.UUID(second["event_id"]))
    )
    asyncio.run(consume(broker, consumer="live", handler=handler, once=True))
    assert handled == [1, 2]
    assert ConsumerCheckpoint.objects.get(consumer="live").last_version == 2
    assert DeadLetterReplay.objects.get().event_id == uuid.UUID(second["event_id"])
