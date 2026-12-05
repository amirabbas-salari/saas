from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections

from apps.integrations.models import OutboxEvent
from apps.notifications.models import Delivery, Notification, Preference
from apps.notifications.services import emit_notification, mark_read, update_preferences
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("notification writer concurrency requires PostgreSQL row locks")


def parallel(functions):
    barrier = Barrier(2)

    def execute(function):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return function()
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute, fn) for fn in functions]
        return [future.result(timeout=25) for future in futures]


def emit(org, recipient, key, **changes):
    return emit_notification(
        organization_id=org.pk,
        recipient_id=recipient.pk,
        idempotency_key=key,
        source="hiflow",
        category="activity",
        title="New activity",
        body=changes.get("body", "Message"),
    )


def test_concurrent_duplicate_emits_one_delivery(org, owner):
    key = uuid4()
    results = parallel([lambda: emit(org, owner, key)] * 2)
    assert results[0].pk == results[1].pk
    assert Notification.objects.count() == Delivery.objects.count() == 1
    assert OutboxEvent.objects.filter(event_type="notification.created").count() == 1


def test_competing_key_contents_conflict(org, owner):
    key = uuid4()
    results = parallel(
        [lambda: emit(org, owner, key), lambda: emit(org, owner, key, body="different")]
    )
    assert results.count("notification_key_conflict") == 1
    assert Notification.objects.count() == Delivery.objects.count() == 1


def test_simultaneous_mark_read_preserves_first_timestamp(org, owner):
    first = emit(org, owner, uuid4())

    def read():
        return mark_read(
            actor=get_user_model().objects.get(pk=owner.pk),
            organization_id=org.pk,
            delivery_id=first.pk,
        )

    results = parallel([read, read])
    assert results[0].read_at == results[1].read_at
    assert OutboxEvent.objects.filter(event_type="notification.read").count() == 1


def test_preference_create_race_is_idempotent(org, owner):
    def update():
        return update_preferences(
            actor=get_user_model().objects.get(pk=owner.pk),
            organization_id=org.pk,
            activity_enabled=False,
        )

    results = parallel([update, update])
    assert results[0].pk == results[1].pk
    assert Preference.objects.count() == 1
    assert OutboxEvent.objects.filter(event_type="notification.preference_changed").count() == 1


def test_emit_preference_race_has_a_serial_outcome_and_no_retroactive_delivery(org, owner):
    key = uuid4()

    def update():
        return update_preferences(
            actor=get_user_model().objects.get(pk=owner.pk),
            organization_id=org.pk,
            activity_enabled=False,
        )

    parallel([lambda: emit(org, owner, key), update])
    delivery = Delivery.objects.get()
    events = list(
        OutboxEvent.objects.filter(event_type__startswith="notification.")
        .order_by("aggregate_version")
        .values_list("event_type", flat=True)
    )
    assert delivery.status == ("delivered" if events[0] == "notification.created" else "suppressed")
    assert emit(org, owner, key).status == delivery.status
