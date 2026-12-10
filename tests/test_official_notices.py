from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.integrations.models import OutboxEvent
from apps.notifications.models import Delivery, Notification, OfficialNotice
from apps.notifications.notices import send_notice
from apps.notifications.services import emit_notification, mark_read, update_preferences
from apps.organizations.models import Membership
from apps.organizations.services import create_organization, set_membership_access
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def send(owner, org, **changes):
    return send_notice(
        actor=owner,
        organization_id=org.pk,
        idempotency_key=changes.pop("idempotency_key", uuid4()),
        title=changes.pop("title", "ابلاغیه داخلی"),
        body=changes.pop("body", "متن رسمی داخلی سازمان"),
        **changes,
    )


def mine(notice, user):
    return Delivery.objects.select_related("notification").get(
        notification__notice=notice, notification__recipient=user
    )


def test_notice_sends_atomic_immutable_snapshot_and_bypasses_optional_preferences(
    owner, org, member, membership
):
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    notice = send(owner, org)
    assert notice.audience == "all" and notice.sender_id == owner.pk
    assert Notification.objects.filter(notice=notice).count() == 2
    assert Delivery.objects.filter(notification__notice=notice, status="delivered").count() == 2
    assert mine(notice, member).read_at is None
    audit = AuditEntry.objects.get(action="notice.sent")
    assert audit.actor_id == owner.pk and audit.metadata == {"recipient_count": 2}
    assert notice.title not in str(OutboxEvent.objects.get(event_type="notice.sent").payload)
    assert not OutboxEvent.objects.filter(event_type="notification.created").exists()


def test_selected_audience_does_not_include_sender_or_other_members(owner, org, member, membership):
    notice = send(owner, org, recipient_ids=[member.pk])
    assert Notification.objects.filter(notice=notice).count() == 1
    assert not Notification.objects.filter(notice=notice, recipient=owner).exists()


def test_official_notices_are_pinned_first_and_stay_high_priority_after_read(client, owner, org):
    notice = send(owner, org)
    delivery = mine(notice, owner)
    Delivery.objects.filter(pk=delivery.pk).update(created_at=timezone.now() - timedelta(days=1))
    ordinary = emit_notification(
        organization_id=org.pk,
        recipient_id=owner.pk,
        idempotency_key=uuid4(),
        source="test.activity",
        category="activity",
        title="Latest",
        body="Normal private notification",
    )
    inbox = reverse("notification-inbox", args=[org.pk])
    result = client.get(inbox).data["results"]
    assert result[0]["id"] == str(delivery.pk) and result[0]["is_pinned"] is True
    assert result[0]["priority"] == "high" and result[0]["notice_id"] == str(notice.pk)
    assert result[1]["id"] == str(ordinary.pk) and result[1]["priority"] == "normal"
    assert result[1]["is_pinned"] is False and result[1]["notice_id"] is None
    # GET never marks read; explicit recipient endpoint removes pin.
    assert (
        client.get(reverse("notification-detail", args=[org.pk, delivery.pk])).data["read_at"]
        is None
    )
    read = client.post(reverse("notification-read", args=[org.pk, delivery.pk])).data
    assert read["is_pinned"] is False and read["priority"] == "high"
    assert client.get(inbox).data["results"][0]["id"] == str(ordinary.pk)
    result = client.get(inbox, {"category": "official_notice", "unread": "false"})
    assert result.data["count"] == 1


def test_read_report_is_scoped_to_publication_and_reflects_first_explicit_read(
    client, owner, org, member, membership
):
    notice = send(owner, org)
    detail = reverse("notice-detail", args=[org.pk, notice.pk])
    receipts = reverse("notice-receipts", args=[org.pk, notice.pk])
    data = client.get(detail).data
    assert (data["recipient_count"], data["read_count"], data["unread_count"]) == (2, 0, 2)
    assert client.get(receipts, {"read": "false"}).data["count"] == 2
    assert client.get(receipts, {"read": "true"}).data["count"] == 0
    own = mine(notice, member)
    assert client.post(reverse("notification-read", args=[org.pk, own.pk])).status_code == 404
    read = mark_read(actor=member, organization_id=org.pk, delivery_id=own.pk)
    assert (
        mark_read(actor=member, organization_id=org.pk, delivery_id=own.pk).read_at == read.read_at
    )
    data = client.get(detail).data
    assert (data["recipient_count"], data["read_count"], data["unread_count"]) == (2, 1, 1)
    result = client.get(receipts, {"read": "true"})
    assert result.data["count"] == 1
    assert result.data["results"][0]["recipient_id"] == str(member.pk)
    assert result.data["results"][0]["is_read"] is True
    assert "no-store" in result["Cache-Control"]


def test_notice_permission_does_not_open_private_inboxes(client, owner, org, member, membership):
    ordinary = emit_notification(
        organization_id=org.pk,
        recipient_id=member.pk,
        idempotency_key=uuid4(),
        source="private",
        category="administrative",
        title="Private",
        body="Private normal message",
    )
    notice = send(owner, org, recipient_ids=[member.pk])
    result = client.get(reverse("notice-receipts", args=[org.pk, notice.pk]))
    assert result.data["count"] == 1 and ordinary.notification.title not in str(result.data)
    assert client.get(reverse("notification-detail", args=[org.pk, ordinary.pk])).status_code == 404
    assert client.post(reverse("notification-read", args=[org.pk, ordinary.pk])).status_code == 404
    assert client.get(reverse("notice-receipts", args=[org.pk, ordinary.pk])).status_code == 404


@pytest.mark.parametrize(
    "role,allowed",
    [
        ("owner", True),
        ("admin", True),
        ("member", False),
        ("member_manager", False),
        ("product_manager", False),
        ("auditor", False),
    ],
)
def test_roles_and_notice_permission(client, owner, org, member, membership, role, allowed):
    membership.role = role
    membership.save()
    client.force_authenticate(member)
    url = reverse("notices", args=[org.pk])
    response = client.post(
        url, {"idempotency_key": str(uuid4()), "title": "Notice", "body": "Body"}, format="json"
    )
    assert response.status_code == (201 if allowed else 403)
    assert client.get(url).status_code == (200 if allowed else 403)


def test_explicit_delegation_and_fresh_revocation_controls_sending_and_reports(
    client, owner, org, member, membership
):
    notice = send(owner, org)
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notices.send": True},
    )
    client.force_authenticate(member)
    assert client.get(reverse("notice-receipts", args=[org.pk, notice.pk])).status_code == 200
    assert send_notice(
        actor=member,
        organization_id=org.pk,
        idempotency_key=uuid4(),
        title="Delegated",
        body="Body",
    )
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={},
    )
    assert client.get(reverse("notice-receipts", args=[org.pk, notice.pk])).status_code == 403
    with pytest.raises(PermissionDenied):
        send_notice(
            actor=member, organization_id=org.pk, idempotency_key=uuid4(), title="No", body="No"
        )


def test_admin_deny_override_is_respected(client, owner, org, member, membership):
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="admin",
        overrides={"notices.send": False},
    )
    client.force_authenticate(member)
    assert client.get(reverse("notices", args=[org.pk])).status_code == 403


@pytest.mark.parametrize(
    "identity", ["outsider", "superuser", "inactive_member", "inactive_user", "anonymous"]
)
def test_no_tenant_or_superuser_bypass(
    client, owner, org, member, membership, platform_operator, outsider, identity
):
    notice = send(owner, org)
    actor = {"outsider": outsider, "superuser": platform_operator, "anonymous": None}.get(
        identity, member
    )
    if identity == "inactive_member":
        membership.is_active = False
        membership.save()
    if identity == "inactive_user":
        get_user_model().objects.filter(pk=member.pk).update(is_active=False)
    client.force_authenticate(actor)
    expected = 403 if identity == "anonymous" else 404
    for name, args in [
        ("notices", [org.pk]),
        ("notice-detail", [org.pk, notice.pk]),
        ("notice-receipts", [org.pk, notice.pk]),
    ]:
        response = client.get(reverse(name, args=args))
        assert response.status_code == expected and "no-store" in response["Cache-Control"]


def test_cross_tenant_publication_and_recipient_ids_fail_closed(
    client, owner, org, outsider, platform_operator
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    Membership.objects.create(organization=other, user=owner, role="owner")
    notice = send(owner, org)
    assert client.get(reverse("notice-detail", args=[other.pk, notice.pk])).status_code == 404
    assert client.get(reverse("notice-receipts", args=[other.pk, notice.pk])).status_code == 404
    with pytest.raises(DomainError):
        send(owner, org, recipient_ids=[owner.pk, outsider.pk])
    assert OfficialNotice.objects.count() == 1


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"body": ""},
        {"title": "x" * 161},
        {"body": "x" * 4001},
        {"title": "bad\n"},
        {"body": "bad\t"},
        {"recipient_ids": []},
        {"recipient_ids": [uuid4()]},
        {"recipient_ids": "all"},
    ],
)
def test_invalid_notice_is_atomic(owner, org, change):
    with pytest.raises(DomainError):
        send(owner, org, **change)
    assert (
        not OfficialNotice.objects.exists()
        and not Notification.objects.exists()
        and not Delivery.objects.exists()
    )


def test_duplicate_recipients_and_inactive_members_rejected(owner, org, member, membership):
    with pytest.raises(DomainError):
        send(owner, org, recipient_ids=[member.pk, member.pk])
    membership.is_active = False
    membership.save()
    with pytest.raises(DomainError):
        send(owner, org, recipient_ids=[member.pk])
    notice = send(owner, org)
    assert Notification.objects.filter(notice=notice).count() == 1


def test_retry_preserves_snapshot_and_read_state_even_after_membership_change(
    owner, org, member, membership
):
    key = uuid4()
    notice = send(owner, org, idempotency_key=key)
    delivery = mine(notice, member)
    mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    newcomer = get_user_model().objects.create_user(username="later")
    Membership.objects.create(organization=org, user=newcomer)
    before = OutboxEvent.objects.count()
    assert send(owner, org, idempotency_key=key).pk == notice.pk
    assert Notification.objects.filter(notice=notice).count() == 2
    assert mine(notice, member).read_at is not None
    assert OutboxEvent.objects.count() == before


def test_conflicting_replay_cannot_edit_or_change_audience(owner, org, member, membership):
    key = uuid4()
    notice = send(owner, org, idempotency_key=key, recipient_ids=[owner.pk, member.pk])
    assert (
        send(owner, org, idempotency_key=key, recipient_ids=[member.pk, owner.pk]).pk == notice.pk
    )
    for changes in [
        {"title": "Different"},
        {"body": "Different"},
        {"recipient_ids": [member.pk]},
        {"recipient_ids": None},
    ]:
        with pytest.raises(DomainError) as exc:
            send(owner, org, idempotency_key=key, **changes)
        assert exc.value.code == "notice_key_conflict"
    assert OfficialNotice.objects.count() == 1


def test_send_failure_rolls_back_entire_fanout_and_event(owner, org, member, membership):
    before = OutboxEvent.objects.count()
    with patch("apps.notifications.notices.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            send(owner, org)
    assert OutboxEvent.objects.count() == before
    assert (
        not OfficialNotice.objects.exists()
        and not Notification.objects.exists()
        and not Delivery.objects.exists()
    )


def test_receipts_preserve_send_time_audience_after_recipient_suspension(
    client, owner, org, member, membership
):
    notice = send(owner, org)
    membership.is_active = False
    membership.save()
    result = client.get(reverse("notice-receipts", args=[org.pk, notice.pk]))
    assert result.data["count"] == 2
    assert any(r["recipient_id"] == str(member.pk) for r in result.data["results"])
    with pytest.raises(Http404):
        mark_read(actor=member, organization_id=org.pk, delivery_id=mine(notice, member).pk)


@pytest.mark.parametrize(
    "query", [{"read": "1"}, {"unread": "true"}, {"user_id": str(uuid4())}, "read=true&read=false"]
)
def test_receipt_filters_are_strict(client, owner, org, query):
    notice = send(owner, org)
    url = reverse("notice-receipts", args=[org.pk, notice.pk])
    response = client.get(url + "?" + query) if isinstance(query, str) else client.get(url, query)
    assert response.status_code == 400


def test_notice_send_csrf_limits_and_no_content_editing(owner, org, settings):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("notices", args=[org.pk])
    body = {"idempotency_key": str(uuid4()), "title": "Notice", "body": "Body"}
    assert browser.post(url, body, format="json").status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    settings.NOTICE_SEND_USER_LIMIT = 2
    assert (
        browser.post(
            url, body | {"priority": "normal"}, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 400
    )
    response = browser.post(url, body, format="json", HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 201
    assert browser.post(url, body, format="json", HTTP_X_CSRFTOKEN=token).status_code == 429
    detail = reverse("notice-detail", args=[org.pk, response.data["id"]])
    assert (
        browser.patch(detail, {"body": "edit"}, format="json", HTTP_X_CSRFTOKEN=token).status_code
        == 405
    )


def test_generic_emit_cannot_bypass_notice_creation_and_reporting(owner, org):
    with pytest.raises(DomainError):
        emit_notification(
            organization_id=org.pk,
            recipient_id=owner.pk,
            idempotency_key=uuid4(),
            source="test",
            category="official_notice",
            title="Fake",
            body="Fake",
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.create(
            organization=org,
            recipient=owner,
            idempotency_key=uuid4(),
            source="test",
            category="official_notice",
            title="Fake",
            body="Fake",
        )


def test_report_is_paginated_with_stable_counts_and_no_ordinary_content(client, owner, org):
    users = [get_user_model()(username=f"receiver-{i}") for i in range(51)]
    get_user_model().objects.bulk_create(users)
    Membership.objects.bulk_create([Membership(organization=org, user=user) for user in users])
    notice = send(owner, org, recipient_ids=[user.pk for user in users])
    url = reverse("notice-receipts", args=[org.pk, notice.pk])
    first, second = client.get(url), client.get(url, {"page": 2})
    assert first.data["count"] == 51 and len(first.data["results"]) == 50
    assert len(second.data["results"]) == 1
    ids = [row["recipient_id"] for row in first.data["results"] + second.data["results"]]
    assert len(set(ids)) == 51
    assert client.get(url, {"page": 3}).status_code == 404


def test_all_audience_limit_is_rejected_not_silently_truncated(owner, org):
    users = [get_user_model()(username=f"receiver-{i}") for i in range(500)]
    get_user_model().objects.bulk_create(users)
    Membership.objects.bulk_create([Membership(organization=org, user=user) for user in users])
    with pytest.raises(DomainError) as exc:
        send(owner, org)
    assert exc.value.code == "invalid_notice_recipients"
    assert not OfficialNotice.objects.exists() and not Notification.objects.exists()


def test_inbox_unknown_or_repeated_category_is_rejected(client, org):
    url = reverse("notification-inbox", args=[org.pk])
    assert client.get(url, {"category": "anything"}).status_code == 400
    assert client.get(url + "?category=activity&category=official_notice").status_code == 400


def test_different_sender_cannot_replay_someone_elses_key(owner, org, member, membership):
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notices.send": True},
    )
    key = uuid4()
    send(owner, org, idempotency_key=key)
    with pytest.raises(DomainError) as exc:
        send_notice(
            actor=member,
            organization_id=org.pk,
            idempotency_key=key,
            title="ابلاغیه داخلی",
            body="متن رسمی داخلی سازمان",
        )
    assert exc.value.code == "notice_key_conflict"
