from uuid import uuid4

import pytest
import pytest_asyncio
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connections
from django.test import Client

from apps.notifications.models import Delivery
from apps.notifications.services import emit_notification, mark_read, update_preferences
from apps.organizations.models import Membership
from config.asgi import application

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]


@pytest_asyncio.fixture(autouse=True)
async def close_async_db_connections():
    yield
    await database_sync_to_async(connections.close_all)()


@database_sync_to_async
def session_cookie(user):
    client = Client()
    client.force_login(user)
    return client.cookies[settings.SESSION_COOKIE_NAME].value


def socket(
    org, cookie=None, origin="http://testserver", host="testserver", query="", subprotocols=None
):
    headers = [(b"host", host.encode())]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    if cookie:
        headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={cookie}".encode()))
    return WebsocketCommunicator(
        application,
        f"/ws/v1/organizations/{org}/notifications/{query}",
        headers=headers,
        subprotocols=subprotocols,
    )


async def connect(user, org):
    comm = socket(org.pk, await session_cookie(user))
    assert (await comm.connect())[0] is True
    assert await comm.receive_json_from() == {
        "type": "notifications.resync",
        "organization_id": str(org.pk),
    }
    return comm


async def test_committed_emit_and_read_produce_invalidation_without_auto_read(owner, org, settings):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    comm = await connect(owner, org)
    try:
        delivery = await database_sync_to_async(emit_notification)(
            organization_id=org.pk,
            recipient_id=owner.pk,
            idempotency_key=uuid4(),
            source="test",
            category="activity",
            title="Private",
            body="Private",
        )
        assert await comm.receive_json_from() == {
            "type": "notifications.changed",
            "organization_id": str(org.pk),
        }
        assert (
            await database_sync_to_async(lambda: Delivery.objects.get(pk=delivery.pk).read_at)()
            is None
        )
        await database_sync_to_async(mark_read)(
            actor=owner, organization_id=org.pk, delivery_id=delivery.pk
        )
        assert (await comm.receive_json_from())["type"] == "notifications.changed"
        assert await comm.receive_nothing(timeout=0.12)
    finally:
        await comm.disconnect()


@pytest.mark.parametrize(
    "origin,host,query",
    [
        (None, "testserver", ""),
        ("http://evil.example", "testserver", ""),
        ("null", "testserver", ""),
        ("http://testserver.evil", "testserver", ""),
        ("http://testserver:81", "testserver", ""),
        ("http://testserver", "evil.example", ""),
        ("http://testserver", "testserver", "?token=secret"),
        ("http://user:pass@testserver", "testserver", ""),
    ],
)
async def test_origin_host_and_query_are_strict(owner, org, origin, host, query):
    comm = socket(org.pk, await session_cookie(owner), origin=origin, host=host, query=query)
    assert await comm.connect() == (False, 4403)
    await comm.disconnect()


async def test_production_rejects_insecure_origins(owner, org, settings):
    settings.DEBUG = False
    settings.NOTIFICATION_WS_ALLOW_HTTP = False
    comm = socket(org.pk, await session_cookie(owner))
    assert await comm.connect() == (False, 4403)
    await comm.disconnect()


@pytest.mark.parametrize("identity", ["anonymous", "outsider", "superuser"])
async def test_no_anonymous_tenant_or_staff_bypass(
    owner, org, outsider, platform_operator, identity
):
    user = {"anonymous": None, "outsider": outsider, "superuser": platform_operator}[identity]
    comm = socket(org.pk, await session_cookie(user) if user else None)
    assert await comm.connect() == (False, 4403)
    await comm.disconnect()


@pytest.mark.parametrize("revocation", ["logout", "session_version", "suspension", "inactive_user"])
async def test_open_connection_rechecks_session_and_membership(owner, org, settings, revocation):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    cookie = await session_cookie(owner)
    comm = socket(org.pk, cookie)
    assert (await comm.connect())[0]
    await comm.receive_json_from()

    def revoke():
        if revocation == "logout":
            Session.objects.filter(session_key=cookie).delete()
        elif revocation == "session_version":
            owner.session_version += 1
            owner.save(update_fields=["session_version"])
        elif revocation == "suspension":
            Membership.objects.filter(user=owner, organization=org).update(is_active=False)
        else:
            owner.is_active = False
            owner.save(update_fields=["is_active"])

    await database_sync_to_async(revoke)()
    message = await comm.receive_output(timeout=1)
    assert message["type"] == "websocket.close" and message["code"] == 4403
    await comm.disconnect()


async def test_multiple_connections_receive_the_same_committed_state(owner, org, settings):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    first = await connect(owner, org)
    second = await connect(owner, org)
    try:
        await database_sync_to_async(emit_notification)(
            organization_id=org.pk,
            recipient_id=owner.pk,
            idempotency_key=uuid4(),
            source="test",
            category="administrative",
            title="Title",
            body="Body",
        )
        assert (await first.receive_json_from())["type"] == "notifications.changed"
        assert (await second.receive_json_from())["type"] == "notifications.changed"
    finally:
        await first.disconnect()
        await second.disconnect()


async def test_recipient_isolation_and_suppressed_messages(
    owner, org, member, membership, settings
):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    comm = await connect(owner, org)
    try:
        await database_sync_to_async(emit_notification)(
            organization_id=org.pk,
            recipient_id=member.pk,
            idempotency_key=uuid4(),
            source="test",
            category="activity",
            title="Other",
            body="Private",
        )
        assert await comm.receive_nothing(timeout=0.15)
        await database_sync_to_async(update_preferences)(
            actor=owner, organization_id=org.pk, activity_enabled=False
        )
        assert (await comm.receive_json_from())["type"] == "notifications.changed"
        await database_sync_to_async(emit_notification)(
            organization_id=org.pk,
            recipient_id=owner.pk,
            idempotency_key=uuid4(),
            source="test",
            category="activity",
            title="Suppressed",
            body="Private",
        )
        assert await comm.receive_nothing(timeout=0.15)
    finally:
        await comm.disconnect()


async def test_client_cannot_mark_read_or_subscribe_to_other_users(owner, org, settings):
    comm = await connect(owner, org)
    await comm.send_json_to({"type": "mark_read", "recipient_id": str(uuid4())})
    assert (await comm.receive_output())["code"] == 4400
    await comm.disconnect()


async def test_reconnect_always_requests_resync_and_does_not_replay_payloads(owner, org):
    comm = await connect(owner, org)
    await comm.disconnect()
    await database_sync_to_async(emit_notification)(
        organization_id=org.pk,
        recipient_id=owner.pk,
        idempotency_key=uuid4(),
        source="test",
        category="administrative",
        title="Title",
        body="Body",
    )
    comm = await connect(owner, org)
    await comm.disconnect()


async def test_rolled_back_notification_never_changes_durable_state(owner, org, settings):
    from django.db import transaction

    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    comm = await connect(owner, org)

    @database_sync_to_async
    def rollback():
        with transaction.atomic():
            emit_notification(
                organization_id=org.pk,
                recipient_id=owner.pk,
                idempotency_key=uuid4(),
                source="test",
                category="activity",
                title="Title",
                body="Body",
            )
            transaction.set_rollback(True)

    try:
        await rollback()
        assert await comm.receive_nothing(timeout=0.2)
    finally:
        await comm.disconnect()


async def test_https_origin_works_behind_tls_terminating_proxy(owner, org, settings):
    settings.DEBUG = False
    settings.NOTIFICATION_WS_ALLOW_HTTP = False
    # Upstream ASGI socket may be ws/http; external browser Origin and Host still match.
    comm = socket(org.pk, await session_cookie(owner), origin="https://testserver")
    assert (await comm.connect())[0]
    assert (await comm.receive_json_from())["type"] == "notifications.resync"
    await comm.disconnect()


async def test_official_notice_is_visible_and_triggers_invalidation(owner, org, settings):
    from apps.notifications.notices import send_notice

    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    comm = await connect(owner, org)
    try:
        await database_sync_to_async(send_notice)(
            actor=owner,
            organization_id=org.pk,
            idempotency_key=uuid4(),
            title="Official",
            body="Body",
        )
        assert (await comm.receive_json_from())["type"] == "notifications.changed"
    finally:
        await comm.disconnect()


@database_sync_to_async
def issue_ws_ticket(user, org):
    from django.urls import reverse
    from rest_framework.test import APIClient

    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(user)
    csrf = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    response = browser.post(
        reverse("notification-ws-ticket", args=[org.pk]), {}, format="json", HTTP_X_CSRFTOKEN=csrf
    )
    assert response.status_code == 201
    return response.data, browser.session.session_key


async def ticket_socket(org, cookie=None):
    from apps.notifications.tickets import TICKET_PROTOCOL

    comm = socket(org, cookie, subprotocols=[TICKET_PROTOCOL])
    assert await comm.connect() == (True, TICKET_PROTOCOL)
    return comm


async def test_ticket_connection_without_cookies_receives_nothing_until_authenticated(
    owner, org, settings
):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    data, _ = await issue_ws_ticket(owner, org)
    comm = await ticket_socket(org.pk)
    try:
        assert await comm.receive_nothing(timeout=0.08)
        await comm.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
        assert await comm.receive_json_from() == {
            "type": "notifications.resync",
            "organization_id": str(org.pk),
        }
        await database_sync_to_async(emit_notification)(
            organization_id=org.pk,
            recipient_id=owner.pk,
            idempotency_key=uuid4(),
            source="test",
            category="activity",
            title="Title",
            body="Body",
        )
        assert (await comm.receive_json_from())["type"] == "notifications.changed"
    finally:
        await comm.disconnect()


async def test_ticket_protocol_does_not_fall_back_to_valid_cookie(owner, org):
    data, cookie = await issue_ws_ticket(owner, org)
    comm = await ticket_socket(org.pk, cookie)
    assert await comm.receive_nothing(timeout=0.08)
    await comm.send_json_to({"type": "authenticate", "ticket": "invalid"})
    assert (await comm.receive_output())["code"] == 4403
    await comm.disconnect()


async def test_ticket_replay_is_rejected_on_new_connection(owner, org):
    data, _ = await issue_ws_ticket(owner, org)
    first = await ticket_socket(org.pk)
    await first.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
    assert (await first.receive_json_from())["type"] == "notifications.resync"
    await first.disconnect()
    second = await ticket_socket(org.pk)
    await second.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
    assert (await second.receive_output())["code"] == 4403
    await second.disconnect()


async def test_wrong_organization_does_not_consume_ticket(owner, org):
    data, _ = await issue_ws_ticket(owner, org)
    comm = await ticket_socket(uuid4())
    await comm.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
    assert (await comm.receive_output())["code"] == 4403
    await comm.disconnect()
    comm = await ticket_socket(org.pk)
    await comm.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
    assert (await comm.receive_json_from())["type"] == "notifications.resync"
    await comm.disconnect()


async def test_pending_ticket_connection_times_out_without_sending_data(owner, org, settings):
    settings.NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS = 0.15
    comm = await ticket_socket(org.pk)
    assert (await comm.receive_output())["code"] == 4408
    await comm.disconnect()


@pytest.mark.parametrize(
    "data",
    [
        {"ticket": "bad"},
        {"type": "authenticate", "ticket": "bad", "user_id": "x"},
        {"type": "subscribe", "ticket": "bad"},
        [],
        None,
    ],
)
async def test_ticket_handshake_accepts_only_exact_authentication_message(owner, org, data):
    comm = await ticket_socket(org.pk)
    await comm.send_json_to(data)
    assert (await comm.receive_output())["code"] == 4400
    await comm.disconnect()


async def test_ticket_frame_size_is_bounded(owner, org):
    comm = await ticket_socket(org.pk)
    await comm.send_to(text_data="x" * 1025)
    assert (await comm.receive_output())["code"] == 1009
    await comm.disconnect()


async def test_unknown_subprotocol_is_rejected_without_authentication(owner, org):
    comm = socket(org.pk, subprotocols=["unknown"])
    assert await comm.connect() == (False, 4400)
    await comm.disconnect()


async def test_logout_revokes_already_authenticated_ticket_connection(owner, org, settings):
    settings.NOTIFICATION_WS_INTERVAL_SECONDS = 0.05
    data, key = await issue_ws_ticket(owner, org)
    comm = await ticket_socket(org.pk)
    await comm.send_json_to({"type": "authenticate", "ticket": data["ticket"]})
    await comm.receive_json_from()
    await database_sync_to_async(lambda: Session.objects.filter(session_key=key).delete())()
    assert (await comm.receive_output())["code"] == 4403
    await comm.disconnect()
