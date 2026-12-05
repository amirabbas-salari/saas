import asyncio
import copy
import uuid
from unittest.mock import AsyncMock, Mock, patch

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.utils import timezone

from apps.integrations.contracts import (
    EventConflict,
    InvalidEnvelope,
    SequenceGap,
    canonical_bytes,
    decode_envelope,
    validate_envelope,
)
from apps.integrations.models import ConsumerCheckpoint, InboxReceipt, OutboxEvent, OutboxReplay
from apps.integrations.rabbitmq import RabbitConfig, handle_delivery, publish_envelope
from apps.integrations.services import consume_event, deliver_one, replay_failed_event
from apps.organizations.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def envelope():
    return {
        "event_id": str(uuid.uuid4()),
        "organization_id": str(uuid.uuid4()),
        "aggregate_version": 1,
        "schema_version": 1,
        "type": "organization.created",
        "occurred_at": "2026-11-30T00:00:00Z",
        "payload": {"target_id": str(uuid.uuid4())},
    }


def test_wire_contract_round_trip_and_no_input_mutation(envelope):
    original = copy.deepcopy(envelope)
    result = decode_envelope(canonical_bytes(envelope))
    assert result == validate_envelope(envelope)
    assert result["occurred_at"] == "2026-11-30T00:00:00+00:00"
    assert envelope == original


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("schema_version", "1"),
        ("aggregate_version", True),
        ("aggregate_version", 0),
        ("aggregate_version", -1),
        ("aggregate_version", 9223372036854775808),
        ("aggregate_version", "1"),
        ("event_id", "invalid"),
        ("event_id", None),
        ("organization_id", "invalid"),
        ("type", "unknown.event"),
        ("type", None),
        ("payload", None),
        ("payload", {}),
        ("payload", {"target_id": "invalid"}),
        ("payload", {"target_id": str(uuid.uuid4()), "password": "secret"}),
        ("occurred_at", "2026-11-30"),
        ("occurred_at", "2026-11-30T00:00:00"),
        ("occurred_at", "2026-99-99T00:00:00Z"),
        ("occurred_at", None),
    ],
)
def test_invalid_envelope_fields_are_rejected(envelope, field, value):
    with pytest.raises(InvalidEnvelope):
        validate_envelope({**envelope, field: value})


def test_missing_and_unknown_envelope_fields(envelope):
    for field in envelope:
        with pytest.raises(InvalidEnvelope):
            validate_envelope({key: value for key, value in envelope.items() if key != field})
    with pytest.raises(InvalidEnvelope):
        validate_envelope({**envelope, "extra": "value"})


@pytest.mark.parametrize(
    "body", [b"{", b"\xff", b"[]", b'{"event_id": 1, "event_id": 2}', b" " * 65537]
)
def test_malformed_duplicate_or_large_json_is_rejected(body):
    with pytest.raises(InvalidEnvelope):
        decode_envelope(body)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://user:pass@host/",
        "amqp://host/",
        "amqp://user:pass@host:bad/",
        "amqp://user:pass@host:0/",
        "amqp://user:pass@remote/",
        "amqps:///missing-host",
    ],
)
def test_invalid_or_insecure_remote_config_fails_closed(settings, url):
    settings.DEBUG = False
    settings.INTEGRATIONS_RABBITMQ_URL = url
    with pytest.raises(ImproperlyConfigured):
        RabbitConfig.load()


def test_rabbit_config_tls_dev_and_redaction(settings):
    settings.INTEGRATIONS_RABBITMQ_URL = "amqps://user:super-secret@remote/%2F"
    config = RabbitConfig.load()
    assert "super-secret" not in repr(config)
    settings.INTEGRATIONS_RABBITMQ_URL = "amqp://user:super-secret@rabbitmq/%2F"
    settings.DEBUG = True
    assert RabbitConfig.load().queue
    settings.INTEGRATIONS_QUEUE = "amq.privileged"
    with pytest.raises(ImproperlyConfigured):
        RabbitConfig.load()


def delivery(body):
    message = Mock(body=body, content_type="application/json", message_id="id")
    message.ack = AsyncMock()
    message.processed = False
    channel = Mock()
    channel.default_exchange.publish = AsyncMock()
    return message, channel


def test_consumer_commits_before_ack_and_does_not_quarantine(envelope):
    message, channel = delivery(canonical_bytes(envelope))
    order = []
    message.ack.side_effect = lambda: order.append("ack")
    with patch(
        "apps.integrations.rabbitmq._apply", side_effect=lambda *args: order.append("commit")
    ):
        asyncio.run(
            handle_delivery(
                message,
                channel,
                RabbitConfig("url", "ex", "q"),
                consumer="test",
                handler=Mock(),
                attempts=3,
                retry_seconds=0,
            )
        )
    assert order == ["commit", "ack"]
    channel.default_exchange.publish.assert_not_awaited()


@pytest.mark.parametrize("failure", [SequenceGap, RuntimeError, EventConflict])
def test_consumer_bounded_retries_and_confirm_before_ack(envelope, failure):
    message, channel = delivery(canonical_bytes(envelope))
    order = []
    channel.default_exchange.publish.side_effect = lambda *args, **kwargs: order.append(
        "confirm-dlq"
    )
    message.ack.side_effect = lambda: order.append("ack")
    with patch("apps.integrations.rabbitmq._apply", side_effect=failure("secret")) as apply:
        asyncio.run(
            handle_delivery(
                message,
                channel,
                RabbitConfig("url", "ex", "q"),
                consumer="test",
                handler=Mock(),
                attempts=3,
                retry_seconds=0,
            )
        )
    assert apply.call_count == (1 if failure is EventConflict else 3)
    assert order == ["confirm-dlq", "ack"]
    sent = channel.default_exchange.publish.call_args.args[0]
    assert sent.headers == {"failure_class": failure.__name__, "consumer": "test"}
    assert channel.default_exchange.publish.call_args.kwargs["mandatory"]


def test_poison_message_does_not_call_handler_and_failed_dlq_does_not_ack():
    message, channel = delivery(b"not-json")
    channel.default_exchange.publish.side_effect = TimeoutError("secret")
    with patch("apps.integrations.rabbitmq._apply") as apply:
        with pytest.raises(TimeoutError):
            asyncio.run(
                handle_delivery(
                    message,
                    channel,
                    RabbitConfig("url", "ex", "q"),
                    consumer="test",
                    handler=Mock(),
                    attempts=3,
                    retry_seconds=0,
                )
            )
    apply.assert_not_called()
    message.ack.assert_not_awaited()


def test_publisher_bounds_confirms_mandatory_and_persistence(envelope, settings):
    settings.INTEGRATIONS_RABBITMQ_URL = "amqp://user:pass@127.0.0.1/%2F"
    connection_mock = Mock()
    connection_mock.close = AsyncMock()
    exchange = Mock()
    exchange.publish = AsyncMock()
    with (
        patch(
            "apps.integrations.rabbitmq.open_connection",
            new=AsyncMock(return_value=connection_mock),
        ),
        patch(
            "apps.integrations.rabbitmq.topology",
            new=AsyncMock(return_value=(None, exchange, None, None)),
        ),
    ):
        publish_envelope(envelope)
    sent = exchange.publish.call_args.args[0]
    assert sent.delivery_mode.value == 2
    assert exchange.publish.call_args.kwargs == {
        "routing_key": "organization.created",
        "mandatory": True,
        "timeout": 5,
    }
    connection_mock.close.assert_awaited_once()


def test_replay_permissions_and_history(owner, platform_operator, org):
    event = OutboxEvent.objects.get(organization=org)
    event.failed_at, event.attempts = timezone.now(), 10
    event.save()
    for actor in (owner, AnonymousUser()):
        with pytest.raises(Exception, match="replay_integrations"):
            replay_failed_event(actor=actor, event_id=event.pk)
    replayed = replay_failed_event(actor=platform_operator, event_id=event.pk)
    assert replayed.pk == event.pk and replayed.payload == event.payload
    assert replayed.attempts == 0 and replayed.failed_at is None and replayed.replay_count == 1
    assert OutboxReplay.objects.get().previous_attempts == 10
    with pytest.raises(ValueError):
        replay_failed_event(actor=platform_operator, event_id=event.pk)


def test_delegated_replay_permission_and_rollback(owner, org):
    event = OutboxEvent.objects.get(organization=org)
    event.failed_at = timezone.now()
    event.save()
    owner.is_staff = True
    owner.save()
    owner.user_permissions.add(Permission.objects.get(codename="replay_integrations"))
    with patch("apps.integrations.services.OutboxReplay.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            replay_failed_event(actor=owner, event_id=event.pk)
    event.refresh_from_db()
    assert event.failed_at is not None and event.replay_count == 0


def test_worker_refuses_missing_real_handler_and_redacts_configuration_error(settings):
    settings.INTEGRATIONS_EVENT_HANDLER = ""
    with patch(
        "apps.integrations.management.commands.consume_events.connection.vendor", "postgresql"
    ):
        with pytest.raises(CommandError, match="ValueError"):
            call_command("consume_events", once=True)
    settings.INTEGRATIONS_RABBITMQ_URL = "http://user:secret@bad/"
    with patch(
        "apps.integrations.management.commands.publish_outbox.connection.vendor", "postgresql"
    ):
        with pytest.raises(CommandError) as error:
            call_command("publish_outbox", once=True)
    assert "secret" not in str(error.value)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_outbox_retry_exhaustion_then_replay(org, platform_operator, settings):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")
    settings.INTEGRATIONS_OUTBOX_MAX_ATTEMPTS = 2
    event = OutboxEvent.objects.get(organization=org)

    def fail(envelope):
        raise TimeoutError("must-not-store")

    for _ in range(2):
        OutboxEvent.objects.filter(pk=event.pk).update(available_at=timezone.now())
        assert deliver_one(fail)
    event.refresh_from_db()
    assert event.failed_at is not None and event.published_at is None
    assert event.last_error == "TimeoutError"
    assert not deliver_one(Mock())
    replay_failed_event(actor=platform_operator, event_id=event.pk)
    assert deliver_one(lambda envelope: None)
    event.refresh_from_db()
    assert event.published_at is not None
    with pytest.raises(ValueError):
        replay_failed_event(actor=platform_operator, event_id=event.pk)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_ordered_consumer_dedupe_gap_conflict_and_rollback(envelope, org):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")
    envelope["organization_id"] = str(org.pk)

    def apply(event):
        Organization.objects.filter(pk=org.pk).update(name="Applied")

    assert consume_event(consumer="test", envelope=envelope, handler=apply)
    assert not consume_event(
        consumer="test", envelope=envelope, handler=Mock(side_effect=AssertionError)
    )
    assert ConsumerCheckpoint.objects.get().last_version == 1
    for changed in ({"event_id": str(uuid.uuid4())}, {"occurred_at": "2026-11-29T00:00:00Z"}):
        with pytest.raises(EventConflict):
            consume_event(consumer="test", envelope={**envelope, **changed}, handler=apply)
    next_event = {**envelope, "event_id": str(uuid.uuid4()), "aggregate_version": 3}
    with pytest.raises(SequenceGap):
        consume_event(consumer="test", envelope=next_event, handler=apply)
    next_event["aggregate_version"] = 2

    def fail(event):
        Organization.objects.filter(pk=org.pk).update(name="Must roll back")
        raise RuntimeError()

    with pytest.raises(RuntimeError):
        consume_event(consumer="test", envelope=next_event, handler=fail)
    org.refresh_from_db()
    assert org.name == "Applied" and InboxReceipt.objects.count() == 1
    assert ConsumerCheckpoint.objects.get().last_version == 1
    assert consume_event(consumer="test", envelope=next_event, handler=apply)


def test_debug_reporter_masks_broker_url(settings):
    from config.exceptions import PlatformExceptionReporterFilter

    settings.INTEGRATIONS_RABBITMQ_URL = "amqp://user:secret@localhost/"
    assert (
        "secret"
        not in PlatformExceptionReporterFilter().get_safe_settings()["INTEGRATIONS_RABBITMQ_URL"]
    )


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_ordered_consumer_cannot_silently_accept_async_handler(envelope):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")

    async def accidental_async_handler(event):
        raise AssertionError("Must not be accepted as an executed sync handler")

    with pytest.raises(TypeError):
        consume_event(consumer="async-test", envelope=envelope, handler=accidental_async_handler)
    assert not InboxReceipt.objects.exists() and not ConsumerCheckpoint.objects.exists()


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicate_consumers_apply_database_effect_once(envelope, org):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections
    from django.db.models import F

    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")
    barrier = Barrier(2)
    envelope["organization_id"] = str(org.pk)
    original_version = org.version

    def apply(event):
        Organization.objects.filter(pk=org.pk).update(version=F("version") + 1)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return consume_event(consumer="concurrent", envelope=envelope, handler=apply)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run) for _ in range(2)]
        assert sorted(future.result(timeout=20) for future in futures) == [False, True]
    org.refresh_from_db()
    assert org.version == original_version + 1
    assert InboxReceipt.objects.count() == ConsumerCheckpoint.objects.count() == 1


def test_outbox_status_is_aggregate_only(org):
    import json
    from io import StringIO

    output = StringIO()
    call_command("outbox_status", stdout=output)
    status = json.loads(output.getvalue())
    assert status["pending"] == 1 and status["published"] == status["failed"] == 0
    assert "oldest_due_age_seconds" in status
    assert "payload" not in output.getvalue() and "password" not in output.getvalue()


@pytest.mark.parametrize("invalid_body", [False, True])
def test_dead_letter_replay_does_not_ack_wrong_head_or_poison(envelope, invalid_body):
    from apps.integrations.rabbitmq import replay_dead_letter

    message, channel = delivery(b"not-json" if invalid_body else canonical_bytes(envelope))
    message.reject = AsyncMock()
    queue = Mock()
    queue.get = AsyncMock(return_value=message)
    connection_mock = Mock()
    connection_mock.close = AsyncMock()
    with (
        patch("apps.integrations.services.require_replay_operator"),
        patch(
            "apps.integrations.rabbitmq.open_connection",
            new=AsyncMock(return_value=connection_mock),
        ),
        patch(
            "apps.integrations.rabbitmq.topology",
            new=AsyncMock(return_value=(channel, None, None, queue)),
        ),
    ):
        with pytest.raises(ValueError):
            asyncio.run(
                replay_dead_letter(
                    RabbitConfig("url", "ex", "q"), actor=Mock(), event_id=uuid.uuid4()
                )
            )
    message.reject.assert_awaited_once_with(requeue=True)
    message.ack.assert_not_awaited()
    channel.default_exchange.publish.assert_not_awaited()


def test_publish_failure_closes_connection_without_claiming_success(envelope, settings):
    settings.INTEGRATIONS_RABBITMQ_URL = "amqp://user:pass@localhost/%2F"
    connection_mock = Mock()
    connection_mock.close = AsyncMock()
    exchange = Mock()
    exchange.publish = AsyncMock(side_effect=TimeoutError("secret"))
    with (
        patch(
            "apps.integrations.rabbitmq.open_connection",
            new=AsyncMock(return_value=connection_mock),
        ),
        patch(
            "apps.integrations.rabbitmq.topology",
            new=AsyncMock(return_value=(None, exchange, None, None)),
        ),
    ):
        with pytest.raises(TimeoutError):
            publish_envelope(envelope)
    connection_mock.close.assert_awaited_once()
