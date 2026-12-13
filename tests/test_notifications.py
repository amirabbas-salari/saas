from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib import admin
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.integrations.models import OutboxEvent
from apps.notifications.models import Delivery, Notification, Preference
from apps.notifications.selectors import preference_snapshot
from apps.notifications.services import emit_notification, mark_read, update_preferences
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def emit(org, recipient, **changes):
    params = dict(
        organization_id=org.pk,
        recipient_id=recipient.pk,
        idempotency_key=uuid4(),
        source="hiflow.activity",
        category="activity",
        title="New activity",
        body="A plain text notification.\nSecond line.",
    )
    return emit_notification(**(params | changes))


@pytest.fixture
def delivery(org, member, membership):
    return emit(org, member)


def test_emit_atomic_inbox_delivery_and_no_content_leak(org, member, membership):
    delivery = emit(org, member, title="private-title", body="private-body")
    assert delivery.status == "delivered" and delivery.delivered_at is not None
    assert delivery.read_at is None
    assert Notification.objects.count() == Delivery.objects.count() == 1
    event = OutboxEvent.objects.get(event_type="notification.created")
    assert event.payload == {"target_id": str(delivery.pk)}
    entry = AuditEntry.objects.get(action="notification.created")
    assert entry.metadata == {} and entry.actor_id is None
    assert "private" not in str(event.payload) + str(entry.metadata)


def test_emit_retry_preserves_read_state_and_no_new_event(org, member, membership, delivery):
    original = delivery.notification
    read = mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    before = OutboxEvent.objects.count()
    retry = emit(org, member, idempotency_key=original.idempotency_key)
    assert retry.pk == delivery.pk and retry.read_at == read.read_at
    assert OutboxEvent.objects.count() == before
    assert Notification.objects.count() == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "changed"),
        ("body", "changed"),
        ("source", "other.source"),
        ("category", "administrative"),
    ],
)
def test_key_conflict_does_not_mutate_delivery(org, member, membership, delivery, field, value):
    with pytest.raises(DomainError) as exc:
        emit(
            org,
            member,
            **({"idempotency_key": delivery.notification.idempotency_key} | {field: value}),
        )
    assert exc.value.code == "notification_key_conflict"
    assert Notification.objects.count() == Delivery.objects.count() == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", ""),
        ("title", " "),
        ("title", "a" * 161),
        ("title", "x\n"),
        ("title", "x\x7f"),
        ("title", "x\u0085"),
        ("title", "\ud800"),
        ("title", None),
        ("body", ""),
        ("body", "a" * 4001),
        ("body", "\t"),
        ("body", "x\r\n"),
        ("source", "A.B"),
        ("source", "http://example.test"),
        ("source", "a" * 81),
        ("source", ""),
        ("source", None),
        ("category", "marketing"),
        ("category", []),
        ("idempotency_key", "not-a-uuid"),
        ("idempotency_key", str(uuid4())),
    ],
)
def test_invalid_contract_no_writes(org, member, membership, field, value):
    count = OutboxEvent.objects.count()
    with pytest.raises(DomainError) as exc:
        emit(org, member, **{field: value})
    assert exc.value.code == "invalid_notification"
    assert not Notification.objects.exists() and OutboxEvent.objects.count() == count


def test_same_key_independent_by_recipient_and_org(
    org, member, owner, membership, platform_operator
):
    key = uuid4()
    second_org = create_organization(actor=platform_operator, owner=member, name="Second")
    first = emit(org, member, idempotency_key=key)
    second = emit(org, owner, idempotency_key=key)
    third = emit(second_org, member, idempotency_key=key)
    assert len({first.pk, second.pk, third.pk}) == 3


def test_optional_suppression_and_replay_never_retroactively_delivers(org, member, membership):
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    first = emit(org, member)
    assert first.status == "suppressed" and first.delivered_at is None
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=True)
    retry = emit(org, member, idempotency_key=first.notification.idempotency_key)
    assert retry.status == "suppressed"
    assert emit(org, member).status == "delivered"
    with pytest.raises(Http404):
        mark_read(actor=member, organization_id=org.pk, delivery_id=first.pk)


def test_required_category_cannot_be_suppressed(org, member, membership):
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    assert emit(org, member, category="administrative").status == "delivered"


def test_preferences_default_read_has_no_side_effect(org, member, membership):
    before = OutboxEvent.objects.count()
    assert preference_snapshot(user=member, organization_id=org.pk) == {
        "activity_enabled": True,
        "mandatory_categories": ["administrative", "official_notice"],
        "channel": "in_app",
    }
    assert not Preference.objects.exists() and OutboxEvent.objects.count() == before


def test_preferences_independent_by_user_org(org, owner, member, membership, platform_operator):
    other = create_organization(actor=platform_operator, owner=member, name="Other")
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    assert preference_snapshot(user=member, organization_id=other.pk)["activity_enabled"] is True
    assert preference_snapshot(user=owner, organization_id=org.pk)["activity_enabled"] is True
    assert preference_snapshot(user=member, organization_id=org.pk)["activity_enabled"] is False


def test_preference_retry_no_duplicate_event(org, member, membership):
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=True)
    first = Preference.objects.get()
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=True)
    assert OutboxEvent.objects.filter(event_type="notification.preference_changed").count() == 1
    assert Preference.objects.get().updated_at == first.updated_at


@pytest.mark.parametrize("value", [0, 1, "true", "false", None, [], {}])
def test_service_pref_requires_real_boolean(org, owner, value):
    with pytest.raises(DomainError):
        update_preferences(actor=owner, organization_id=org.pk, activity_enabled=value)
    assert not Preference.objects.exists()


def test_deactivation_blocks_creation_replay_and_access(org, member, membership, delivery, client):
    membership.is_active = False
    membership.save()
    with pytest.raises(Http404):
        emit(org, member, idempotency_key=delivery.notification.idempotency_key)
    client.force_authenticate(member)
    assert client.get(reverse("notification-inbox", args=[org.pk])).status_code == 404
    with pytest.raises(Http404):
        mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    membership.is_active = True
    membership.save()
    member.is_active = False
    member.save()
    with pytest.raises(Http404):
        emit(org, member)


def test_outsider_cannot_receive(org, outsider):
    with pytest.raises(Http404):
        emit(org, outsider)
    assert not Delivery.objects.exists()


@pytest.mark.parametrize("operation", ["create", "suppressed", "read", "preference"])
def test_outbox_failure_rolls_back_every_operation(org, member, membership, operation):
    first = emit(org, member)
    if operation == "suppressed":
        update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    counts = (
        Notification.objects.count(),
        Delivery.objects.count(),
        AuditEntry.objects.count(),
        OutboxEvent.objects.count(),
    )

    def perform():
        if operation in {"create", "suppressed"}:
            return emit(org, member)
        if operation == "read":
            return mark_read(actor=member, organization_id=org.pk, delivery_id=first.pk)
        return update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)

    with patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            perform()
    assert (
        Notification.objects.count(),
        Delivery.objects.count(),
        AuditEntry.objects.count(),
        OutboxEvent.objects.count(),
    ) == counts
    first.refresh_from_db()
    assert first.read_at is None
    assert Preference.objects.filter(activity_enabled=False).exists() == (operation == "suppressed")


def test_inbox_api_filters_counts_read_idempotency(client, org, member, membership, delivery):
    client.force_authenticate(member)
    args = [org.pk]
    url = reverse("notification-inbox", args=args)
    detail = reverse("notification-detail", args=[org.pk, delivery.pk])
    response = client.get(url)
    assert response.status_code == 200 and response.data["count"] == 1
    assert "no-store" in response["Cache-Control"]
    assert "idempotency_key" not in response.content.decode()
    assert "recipient" not in response.content.decode()
    assert client.get(detail).status_code == 200
    delivery.refresh_from_db()
    assert delivery.read_at is None
    assert client.get(reverse("notification-unread-count", args=args)).data == {"unread_count": 1}
    read_url = reverse("notification-read", args=[org.pk, delivery.pk])
    first = client.post(read_url).data["read_at"]
    assert first == client.post(read_url).data["read_at"]
    assert client.get(url, {"unread": "true"}).data["count"] == 0
    assert client.get(url, {"unread": "false"}).data["count"] == 1
    assert client.get(reverse("notification-unread-count", args=args)).data == {"unread_count": 0}
    assert OutboxEvent.objects.filter(event_type="notification.read").count() == 1
    assert client.post(url, {"title": "fake"}, format="json").status_code == 405


@pytest.mark.parametrize(
    "query",
    [
        "unread=1",
        "unread=True",
        "unread=",
        "recipient=x",
        "unread=true&unread=false",
        "page=1&page=2",
    ],
)
def test_inbox_rejects_unknown_repeated_invalid_query(client, org, query):
    assert client.get(reverse("notification-inbox", args=[org.pk]) + "?" + query).status_code == 400


@pytest.mark.parametrize("who", ["owner", "staff", "outsider", "anonymous"])
def test_private_recipient_no_owner_or_staff_bypass(
    client, org, delivery, owner, platform_operator, outsider, who
):
    actor = {"owner": owner, "staff": platform_operator, "outsider": outsider, "anonymous": None}[
        who
    ]
    client.force_authenticate(actor)
    for name in ("notification-detail", "notification-read"):
        url = reverse(name, args=[org.pk, delivery.pk])
        response = client.get(url) if name == "notification-detail" else client.post(url)
        assert response.status_code == (403 if who == "anonymous" else 404)
        assert "no-store" in response["Cache-Control"]
    if who == "owner":
        assert client.get(reverse("notification-inbox", args=[org.pk])).data["count"] == 0


def test_suppressed_hidden_from_inbox_and_detail(client, org, owner):
    update_preferences(actor=owner, organization_id=org.pk, activity_enabled=False)
    suppressed = emit(org, owner)
    assert client.get(reverse("notification-inbox", args=[org.pk])).data["count"] == 0
    assert client.get(reverse("notification-unread-count", args=[org.pk])).data["unread_count"] == 0
    assert (
        client.get(reverse("notification-detail", args=[org.pk, suppressed.pk])).status_code == 404
    )


def test_other_organization_delivery_hidden_even_for_same_user(
    client, org, owner, platform_operator
):
    other = create_organization(actor=platform_operator, owner=owner, name="Other")
    first = emit(org, owner)
    assert client.get(reverse("notification-detail", args=[other.pk, first.pk])).status_code == 404
    assert client.post(reverse("notification-read", args=[other.pk, first.pk])).status_code == 404


def test_real_session_csrf_and_strict_preference_input(org, owner):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("notification-preferences", args=[org.pk])
    assert browser.put(url, {"activity_enabled": False}, format="json").status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    headers = {"HTTP_X_CSRFTOKEN": token}
    for body in (
        {},
        {"activity_enabled": "false"},
        {"activity_enabled": 0},
        {"activity_enabled": False, "administrative_enabled": False},
        {"activity_enabled": False, "user_id": str(owner.pk)},
    ):
        assert browser.put(url, body, format="json", **headers).status_code == 400
    response = browser.put(url, {"activity_enabled": False}, format="json", **headers)
    assert response.status_code == 200 and response.data["activity_enabled"] is False
    first = emit(org, owner, category="administrative")
    read_url = reverse("notification-read", args=[org.pk, first.pk])
    assert browser.post(read_url).status_code == 403
    assert browser.post(read_url, **headers).status_code == 200


def test_database_constraints_and_admin_readonly(delivery):
    from config.admin import OperationalRecordAdmin

    assert all(
        isinstance(admin.site._registry[model], OperationalRecordAdmin)
        for model in (Notification, Delivery, Preference)
    )
    for changes in (
        {"status": "unknown"},
        {"channel": "email"},
        {"status": "suppressed"},
        {"delivered_at": None},
        {"read_at": delivery.delivered_at - timedelta(seconds=1)},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            Delivery.objects.filter(pk=delivery.pk).update(**changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        Notification.objects.filter(pk=delivery.notification_id).update(category="unknown")


def test_plain_text_not_html_and_max_bounds(client, org, owner):
    html = '<script>alert("not HTML")</script>'
    first = emit(org, owner, title=html, body="z" * 4000)
    response = client.get(reverse("notification-detail", args=[org.pk, first.pk]))
    assert response.data["title"] == html and len(response.data["body"]) == 4000
    assert response["Content-Type"].startswith("application/json")


def test_inbox_pagination_stable_with_equal_timestamps(client, org, owner):
    at = timezone.now()
    with patch("django.utils.timezone.now", return_value=at):
        for _ in range(51):
            emit(org, owner)
    url = reverse("notification-inbox", args=[org.pk])
    first, second = client.get(url), client.get(url, {"page": 2})
    assert first.data["count"] == 51 and len(first.data["results"]) == 50
    assert len(second.data["results"]) == 1
    assert len({row["id"] for row in first.data["results"] + second.data["results"]}) == 51
    assert client.get(url, {"page": 3}).status_code == 404


def test_nested_notification_creation_does_not_reset_org_event_sequence(org, owner):
    from apps.integrations.services import record_change
    from apps.organizations.models import Organization

    with transaction.atomic():
        stale_outer_instance = Organization.objects.select_for_update().get(pk=org.pk)
        before = stale_outer_instance.version
        first = emit(org, owner)
        record_change(
            organization=stale_outer_instance,
            actor=owner,
            action="notification.read",
            target_id=first.pk,
        )
    versions = list(
        OutboxEvent.objects.filter(organization=org, aggregate_version__gt=before)
        .order_by("aggregate_version")
        .values_list("aggregate_version", flat=True)
    )
    assert versions == [before + 1, before + 2]


def test_outer_transaction_rollback_does_not_leave_delivered_inbox(org, owner):
    with pytest.raises(RuntimeError), transaction.atomic():
        emit(org, owner)
        raise RuntimeError("Parent operation failed")
    assert not Delivery.objects.exists() and not Notification.objects.exists()
    assert not OutboxEvent.objects.filter(event_type="notification.created").exists()


def test_inbox_list_queries_do_not_grow_per_result(client, org, owner):
    emit(org, owner)
    # membership (including overrides prefetch), count and joined delivery/content SELECT.
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    url = reverse("notification-inbox", args=[org.pk])
    with CaptureQueriesContext(connection) as one:
        assert client.get(url).status_code == 200
    for _ in range(5):
        emit(org, owner)
    with CaptureQueriesContext(connection) as many:
        assert client.get(url).status_code == 200
    assert len(many) == len(one)


@pytest.mark.parametrize("who", ["outsider", "staff", "inactive_member", "anonymous"])
def test_all_inbox_endpoints_require_active_membership(
    client, org, delivery, membership, member, outsider, platform_operator, who
):
    if who == "inactive_member":
        membership.is_active = False
        membership.save()
    actor = {
        "outsider": outsider,
        "staff": platform_operator,
        "inactive_member": member,
        "anonymous": None,
    }[who]
    client.force_authenticate(actor)
    expected = 403 if who == "anonymous" else 404
    for name in ("notification-inbox", "notification-unread-count", "notification-preferences"):
        response = client.get(reverse(name, args=[org.pk]))
        assert response.status_code == expected
    response = client.put(
        reverse("notification-preferences", args=[org.pk]),
        {"activity_enabled": False},
        format="json",
    )
    assert response.status_code == expected
    assert not Preference.objects.exists()


def test_read_timestamp_is_not_before_delivery_when_clock_moves_backward(
    org, member, membership, delivery
):
    with patch(
        "django.utils.timezone.now", return_value=delivery.delivered_at - timedelta(seconds=30)
    ):
        read = mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    assert read.read_at == delivery.delivered_at


def test_preference_update_failure_preserves_existing_choice(org, owner):
    update_preferences(actor=owner, organization_id=org.pk, activity_enabled=True)
    with patch("apps.notifications.services.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            update_preferences(actor=owner, organization_id=org.pk, activity_enabled=False)
    assert Preference.objects.get().activity_enabled is True


def test_opt_out_does_not_hide_existing_delivered_notifications(org, owner, client):
    first = emit(org, owner)
    update_preferences(actor=owner, organization_id=org.pk, activity_enabled=False)
    url = reverse("notification-detail", args=[org.pk, first.pk])
    assert client.get(url).status_code == 200
    assert client.delete(url).status_code == 405
    assert client.patch(url, {"title": "changed"}, format="json").status_code == 405
    assert Delivery.objects.get().status == "delivered"
