from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.notifications.models import Notification, WebSocketTicket
from apps.notifications.tickets import consume_ticket
from apps.organizations.services import set_membership_access

pytestmark = pytest.mark.django_db


def browser_for(user):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(user)
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    return browser, token


def test_categories_metadata_and_permissions_are_current(client, owner, org, member, membership):
    url = reverse("notification-categories", args=[org.pk])
    response = client.get(url)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    categories = {c["code"]: c for c in response.data["categories"]}
    assert set(categories) == {"activity", "official_notice", "administrative"}
    assert categories["official_notice"] == {
        "code": "official_notice",
        "label": "ابلاغیه",
        "mandatory": True,
        "priority": "high",
        "pinned_until_read": True,
        "supports_read_receipts": True,
        "internal_only": False,
        "send_permission": "notices.send",
        "can_send_to_organization": True,
    }
    assert categories["activity"]["mandatory"] is False
    assert categories["activity"]["send_permission"] == "notifications.send"
    assert categories["administrative"]["internal_only"] is True
    assert categories["administrative"]["can_send_to_organization"] is False
    client.force_authenticate(member)
    assert not any(c["can_send_to_organization"] for c in client.get(url).data["categories"])
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notifications.send": True},
    )
    categories = {c["code"]: c for c in client.get(url).data["categories"]}
    assert categories["activity"]["can_send_to_organization"] is True
    assert categories["official_notice"]["can_send_to_organization"] is False
    assert client.get(url, {"category": "activity"}).status_code == 400
    assert not Notification.objects.exists()


@pytest.mark.parametrize("identity", ["anonymous", "outsider", "superuser", "suspended"])
def test_category_and_ticket_apis_require_active_scope(
    client, owner, org, member, membership, outsider, platform_operator, identity
):
    actor = {
        "anonymous": None,
        "outsider": outsider,
        "superuser": platform_operator,
        "suspended": member,
    }[identity]
    if identity == "suspended":
        membership.is_active = False
        membership.save()
    client.force_authenticate(actor)
    status = 403 if identity == "anonymous" else 404
    response = client.get(reverse("notification-categories", args=[org.pk]))
    assert response.status_code == status and "no-store" in response["Cache-Control"]
    # force_authenticate bypasses test CSRF only; real browser ticket tests below enforce it.
    response = client.post(reverse("notification-ws-ticket", args=[org.pk]), {}, format="json")
    assert response.status_code == status
    assert not WebSocketTicket.objects.exists()


def test_issue_ticket_requires_csrf_session_and_never_returns_digest(owner, org):
    browser, csrf = browser_for(owner)
    url = reverse("notification-ws-ticket", args=[org.pk])
    assert browser.post(url, {}, format="json").status_code == 403
    response = browser.post(url, {}, format="json", HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 201 and "no-store" in response["Cache-Control"]
    data = response.data
    assert set(data) == {"ticket", "expires_in", "expires_at", "websocket_path", "subprotocol"}
    assert data["expires_in"] == 30 and len(data["ticket"]) == 43
    assert data["subprotocol"] == "notifications.ticket.v1"
    assert data["websocket_path"] == f"/ws/v1/organizations/{org.pk}/notifications/"
    row = WebSocketTicket.objects.get()
    assert row.user_id == owner.pk and row.organization_id == org.pk
    assert row.digest != data["ticket"] and row.consumed_at is None
    assert row.origin == "http://testserver"
    assert "session" not in str(data) and row.session_id not in str(data)


def test_force_auth_without_real_session_cannot_issue_ticket(client, org):
    assert (
        client.post(reverse("notification-ws-ticket", args=[org.pk]), {}, format="json").status_code
        == 403
    )
    assert not WebSocketTicket.objects.exists()


def test_invalid_payload_costs_budget_and_never_mints_ticket(owner, org, settings):
    settings.NOTIFICATION_WS_TICKET_USER_LIMIT = 1
    browser, csrf = browser_for(owner)
    url = reverse("notification-ws-ticket", args=[org.pk])
    assert (
        browser.post(
            url, {"user_id": str(owner.pk)}, format="json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 400
    )
    response = browser.post(url, {}, format="json", HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 429 and "Retry-After" in response
    assert not WebSocketTicket.objects.exists()


def test_expiry_replay_and_binding_fail_with_generic_error(owner, org):
    browser, csrf = browser_for(owner)
    data = browser.post(
        reverse("notification-ws-ticket", args=[org.pk]), {}, format="json", HTTP_X_CSRFTOKEN=csrf
    ).data
    for kwargs in [
        dict(organization_id=uuid4(), origin="http://testserver"),
        dict(organization_id=org.pk, origin="http://other"),
    ]:
        with pytest.raises(PermissionDenied, match="Invalid WebSocket ticket"):
            consume_ticket(secret=data["ticket"], **kwargs)
    assert WebSocketTicket.objects.get().consumed_at is None
    key, user_id = consume_ticket(
        secret=data["ticket"], organization_id=org.pk, origin="http://testserver"
    )
    assert user_id == owner.pk and key == browser.session.session_key
    with pytest.raises(PermissionDenied):
        consume_ticket(secret=data["ticket"], organization_id=org.pk, origin="http://testserver")
    fresh = browser.post(
        reverse("notification-ws-ticket", args=[org.pk]), {}, format="json", HTTP_X_CSRFTOKEN=csrf
    ).data
    WebSocketTicket.objects.filter(consumed_at=None).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    with pytest.raises(PermissionDenied):
        consume_ticket(secret=fresh["ticket"], organization_id=org.pk, origin="http://testserver")


@pytest.mark.parametrize(
    "revocation", ["logout", "password", "session_version", "suspend", "inactive"]
)
def test_revoked_session_or_membership_cannot_use_an_issued_ticket(owner, org, revocation):
    browser, csrf = browser_for(owner)
    data = browser.post(
        reverse("notification-ws-ticket", args=[org.pk]), {}, format="json", HTTP_X_CSRFTOKEN=csrf
    ).data
    if revocation == "logout":
        browser.logout()
    elif revocation == "password":
        owner.set_password("different")
        owner.save()
    elif revocation == "session_version":
        owner.session_version += 1
        owner.save()
    elif revocation == "inactive":
        owner.is_active = False
        owner.save()
    else:
        from apps.organizations.models import Membership

        Membership.objects.filter(organization=org, user=owner).update(is_active=False)
    with pytest.raises(PermissionDenied):
        consume_ticket(secret=data["ticket"], organization_id=org.pk, origin="http://testserver")


def test_purge_is_bounded_and_preserves_live_unconsumed_tickets(owner, org):
    browser, csrf = browser_for(owner)
    for _ in range(3):
        browser.post(
            reverse("notification-ws-ticket", args=[org.pk]),
            {},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        )
    ids = list(WebSocketTicket.objects.values_list("pk", flat=True))
    WebSocketTicket.objects.filter(pk=ids[0]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    WebSocketTicket.objects.filter(pk=ids[1]).update(consumed_at=timezone.now())
    output = StringIO()
    call_command("purge_ws_tickets", limit=1, stdout=output)
    assert WebSocketTicket.objects.count() == 2
    call_command("purge_ws_tickets", limit=1, stdout=output)
    assert WebSocketTicket.objects.get().pk == ids[2]
    assert len(output.getvalue().splitlines()) == 2


@pytest.mark.parametrize(
    "name,value",
    [
        ("NOTIFICATION_WS_TICKET_TTL_SECONDS", 0),
        ("NOTIFICATION_WS_TICKET_TTL_SECONDS", 121),
        ("NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS", "5"),
        ("NOTIFICATION_WS_TICKET_USER_LIMIT", False),
    ],
)
def test_invalid_ticket_settings_are_reported(settings, name, value):
    from apps.accounts.checks import websocket_ticket_settings

    setattr(settings, name, value)
    assert any(e.id == "accounts.E005" for e in websocket_ticket_settings(None))


def test_non_database_sessions_require_explicit_redesign(settings):
    from apps.accounts.checks import websocket_ticket_settings

    settings.SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    assert any(e.id == "accounts.E006" for e in websocket_ticket_settings(None))
