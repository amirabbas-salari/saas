from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection, connections
from rest_framework.exceptions import PermissionDenied

from apps.integrations.models import OutboxEvent
from apps.notifications.models import Delivery, Notification, OfficialNotice
from apps.notifications.notices import send_notice
from apps.notifications.services import mark_read
from apps.organizations.services import change_membership, set_membership_access
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def race(functions):
    if connection.vendor != "postgresql":
        pytest.skip("official notice concurrency requires PostgreSQL row locks")
    barrier = Barrier(2)

    def execute(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return fn()
            except DomainError as exc:
                return exc.code
            except PermissionDenied:
                return "forbidden"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute, fn) for fn in functions]
        return [future.result(timeout=30) for future in futures]


def test_duplicate_concurrent_send_has_one_publication_and_one_fanout(
    owner, org, member, membership
):
    params = dict(
        actor=owner, organization_id=org.pk, idempotency_key=uuid4(), title="Notice", body="Text"
    )
    result = race([lambda: send_notice(**params)] * 2)
    assert result[0].pk == result[1].pk
    assert (
        OfficialNotice.objects.count() == 1
        and Notification.objects.count() == Delivery.objects.count() == 2
    )
    assert OutboxEvent.objects.filter(event_type="notice.sent").count() == 1


def test_conflicting_concurrent_send_never_changes_content(owner, org):
    params = dict(
        actor=owner, organization_id=org.pk, idempotency_key=uuid4(), title="Notice", body="Text"
    )
    results = race(
        [lambda: send_notice(**params), lambda: send_notice(**(params | {"body": "Other"}))]
    )
    assert results.count("notice_key_conflict") == 1
    assert OfficialNotice.objects.count() == Notification.objects.count() == 1


def test_send_and_recipient_suspension_share_org_lock(owner, org, member, membership):
    results = race(
        [
            lambda: send_notice(
                actor=owner,
                organization_id=org.pk,
                idempotency_key=uuid4(),
                title="Notice",
                body="Text",
                recipient_ids=[member.pk],
            ),
            lambda: change_membership(
                actor=owner,
                organization_id=org.pk,
                membership_id=membership.pk,
                role="member",
                is_active=False,
            ),
        ]
    )
    membership.refresh_from_db()
    assert not membership.is_active
    if results[0] == "invalid_notice_recipients":
        assert not OfficialNotice.objects.exists() and not Delivery.objects.exists()
    else:
        assert (
            Delivery.objects.filter(
                notification__notice=results[0], notification__recipient=member
            ).count()
            == 1
        )


def test_permission_revoke_cannot_be_bypassed_by_concurrent_send(owner, org, member, membership):
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notices.send": True},
    )
    results = race(
        [
            lambda: send_notice(
                actor=member,
                organization_id=org.pk,
                idempotency_key=uuid4(),
                title="Notice",
                body="Text",
            ),
            lambda: set_membership_access(
                actor=owner,
                organization_id=org.pk,
                membership_id=membership.pk,
                role="member",
                overrides={},
            ),
        ]
    )
    if results[0] == "forbidden":
        assert not OfficialNotice.objects.exists()
    else:
        assert OfficialNotice.objects.count() == 1
    with pytest.raises(PermissionDenied):
        send_notice(
            actor=member,
            organization_id=org.pk,
            idempotency_key=uuid4(),
            title="Notice",
            body="Text",
        )


def test_concurrent_reads_preserve_first_read_receipt(owner, org):
    if connection.vendor != "postgresql":
        pytest.skip("official notice concurrency requires PostgreSQL row locks")
    notice = send_notice(
        actor=owner, organization_id=org.pk, idempotency_key=uuid4(), title="Notice", body="Text"
    )
    delivery = Delivery.objects.get(notification__notice=notice)
    results = race(
        [lambda: mark_read(actor=owner, organization_id=org.pk, delivery_id=delivery.pk)] * 2
    )
    assert results[0].read_at == results[1].read_at
    assert OutboxEvent.objects.filter(event_type="notification.read").count() == 1
