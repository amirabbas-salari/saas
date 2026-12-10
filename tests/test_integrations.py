import uuid

import pytest
from django.db import connection
from django.utils import timezone

from apps.integrations.models import InboxReceipt, OutboxEvent
from apps.integrations.services import consume_once, deliver_one
from apps.organizations.models import Organization

pytestmark = pytest.mark.django_db


def test_inbox_deduplicates_database_effects(org):
    event_id = uuid.uuid4()

    def handler():
        Organization.objects.filter(pk=org.id).update(name="Changed")

    assert consume_once(consumer="test", event_id=event_id, handler=handler)
    assert not consume_once(
        consumer="test", event_id=event_id, handler=lambda: pytest.fail("Duplicate execution")
    )
    assert InboxReceipt.objects.count() == 1
    org.refresh_from_db()
    assert org.name == "Changed"


def test_failed_consumer_rolls_back_receipt_and_domain(org):
    event_id = uuid.uuid4()

    def fail():
        Organization.objects.filter(pk=org.id).update(name="Should roll back")
        raise RuntimeError("consumer failure")

    with pytest.raises(RuntimeError):
        consume_once(consumer="test", event_id=event_id, handler=fail)
    assert not InboxReceipt.objects.exists()
    org.refresh_from_db()
    assert org.name == "First Organization"
    assert consume_once(consumer="test", event_id=event_id, handler=lambda: None)


def test_event_sequence_monotonic(org, grant):
    assert list(
        OutboxEvent.objects.filter(organization=org)
        .order_by("aggregate_version")
        .values_list("aggregate_version", flat=True)
    ) == [1, 2, 3]


def test_sqlite_dispatch_is_explicitly_unsupported(org):
    if connection.vendor != "sqlite":
        pytest.skip("SQLite-only guard")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        deliver_one(lambda envelope: None)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_outbox_retry_then_acknowledgement(org):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL")
    event = OutboxEvent.objects.get(organization=org)

    def fail(envelope):
        raise TimeoutError("must not persist sensitive body")

    assert deliver_one(fail)
    event.refresh_from_db()
    assert event.published_at is None
    assert event.attempts == 1 and event.last_error == "TimeoutError"
    assert event.available_at > timezone.now()
    assert not deliver_one(fail)
    OutboxEvent.objects.filter(pk=event.pk).update(available_at=timezone.now())
    deliveries = []
    assert deliver_one(deliveries.append)
    event.refresh_from_db()
    assert event.published_at is not None and event.attempts == 2
    assert deliveries[0]["event_id"] == str(event.id)
    assert deliveries[0]["organization_id"] == str(org.id)
    assert not deliver_one(deliveries.append)
