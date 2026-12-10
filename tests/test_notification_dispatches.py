from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Product
from apps.controlplane.models import OrganizationServiceManager, PlatformOwnership, ServiceManager
from apps.integrations.models import OrganizationServiceIdentity, OutboxEvent, UserServiceIdentity
from apps.notifications.dispatches import send_dispatch
from apps.notifications.models import Delivery, Notification, NotificationDispatch, OfficialNotice
from apps.notifications.services import mark_read, update_preferences
from apps.organizations.models import Membership, Organization
from apps.organizations.services import set_membership_access
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def send(owner, org=None, product=None, **kwargs):
    return send_dispatch(
        actor=owner,
        organization_id=org.pk if org else None,
        product_id=product.pk if product else None,
        idempotency_key=kwargs.pop("idempotency_key", uuid4()),
        title=kwargs.pop("title", "Title"),
        body=kwargs.pop("body", "Body"),
        **kwargs,
    )


def mapping(owner, product, org, users):
    OrganizationServiceIdentity.objects.get_or_create(
        organization=org, product=product, defaults={"external_id": str(org.pk), "bound_by": owner}
    )
    for user in users:
        UserServiceIdentity.objects.get_or_create(
            user=user, product=product, defaults={"external_id": str(user.pk), "bound_by": owner}
        )


def test_ordinary_and_official_have_distinct_permissions(client, owner, org, member, membership):
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notifications.send": True},
    )
    client.force_authenticate(member)
    url = reverse("notification-dispatches", args=[org.pk])
    body = {
        "idempotency_key": str(uuid4()),
        "title": "Notice",
        "body": "Text",
        "recipient_ids": [str(owner.pk)],
    }
    response = client.post(url, body, format="json")
    assert response.status_code == 201 and response.data["category"] == "activity"
    assert (
        client.post(
            url,
            body | {"idempotency_key": str(uuid4()), "category": "official_notice"},
            format="json",
        ).status_code
        == 403
    )
    assert client.get(reverse("dispatch-receipts", args=[response.data["id"]])).status_code == 403
    assert OfficialNotice.objects.count() == 0
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notices.send": True},
    )
    assert (
        client.post(url, body | {"idempotency_key": str(uuid4())}, format="json").status_code == 403
    )
    assert (
        client.post(
            url,
            body | {"idempotency_key": str(uuid4()), "category": "official_notice"},
            format="json",
        ).status_code
        == 201
    )


def test_activity_respects_preferences_official_is_mandatory(owner, org, member, membership):
    update_preferences(actor=member, organization_id=org.pk, activity_enabled=False)
    ordinary = send(owner, org, recipient_ids=[member.pk])
    official = send(owner, org, category="official_notice", recipient_ids=[member.pk])
    assert Delivery.objects.get(notification__dispatch=ordinary).status == "suppressed"
    assert Delivery.objects.get(notification__dispatch=official).status == "delivered"
    assert Notification.objects.get(dispatch=official).notice_id is not None


def test_service_broadcast_covers_all_mapped_active_tenants_and_users(
    owner, org, member, membership, feature, outsider, client
):
    PlatformOwnership.objects.create(owner=owner)
    other = Organization.objects.create(name="Other")
    Membership.objects.create(organization=other, user=outsider)
    mapping(owner, feature.product, org, [owner, member])
    mapping(owner, feature.product, other, [outsider])
    # A mapped user without an active membership in a mapped org is not an inbox recipient.
    user = get_user_model().objects.create_user(username="unjoined")
    UserServiceIdentity.objects.create(
        product=feature.product, user=user, external_id="unjoined", bound_by=owner
    )
    url = reverse("platform-product-dispatches", args=[feature.product_id])
    response = client.post(
        url,
        {
            "idempotency_key": str(uuid4()),
            "category": "official_notice",
            "title": "Service notice",
            "body": "Text",
        },
        format="json",
    )
    assert response.status_code == 201 and response.data["recipient_count"] == 3
    dispatch = NotificationDispatch.objects.get(pk=response.data["id"])
    assert set(
        Notification.objects.filter(dispatch=dispatch).values_list("recipient_id", flat=True)
    ) == {owner.pk, member.pk, outsider.pk}
    assert OfficialNotice.objects.count() == 2
    assert Notification.objects.filter(dispatch=dispatch, product=feature.product).count() == 3
    report = client.get(reverse("dispatch-receipts", args=[dispatch.pk]))
    assert report.data["count"] == 3
    assert {r["organization_id"] for r in report.data["results"]} == {str(org.pk), str(other.pk)}
    # A recipient sees their delivery via the existing private API, filtered by product.
    client.force_authenticate(outsider)
    inbox = client.get(
        reverse("notification-inbox", args=[other.pk]), {"product_id": str(feature.product_id)}
    )
    assert inbox.data["count"] == 1 and inbox.data["results"][0]["is_pinned"] is True
    assert client.get(reverse("dispatch-receipts", args=[dispatch.pk])).status_code == 403


def test_service_managers_are_product_and_organization_scoped(
    owner, org, member, membership, feature, client
):
    PlatformOwnership.objects.create(owner=owner)
    mapping(owner, feature.product, org, [owner, member])
    other_product = Product.objects.create(code="another", name="Another")
    OrganizationServiceManager.objects.create(product=feature.product, membership=membership)
    client.force_authenticate(member)
    body = {"idempotency_key": str(uuid4()), "title": "Title", "body": "Text"}
    assert (
        client.post(
            reverse("organization-product-dispatches", args=[org.pk, feature.product_id]),
            body,
            format="json",
        ).status_code
        == 201
    )
    assert (
        client.post(
            reverse("platform-product-dispatches", args=[feature.product_id]), body, format="json"
        ).status_code
        == 403
    )
    assert (
        client.post(
            reverse("organization-product-dispatches", args=[org.pk, other_product.pk]),
            body,
            format="json",
        ).status_code
        == 403
    )
    # Global role does not grant organization ownership or internal product permissions.
    ServiceManager.objects.create(product=feature.product, user=member)
    assert (
        client.post(
            reverse("platform-product-dispatches", args=[feature.product_id]), body, format="json"
        ).status_code
        == 201
    )
    assert (
        client.post(
            reverse("platform-product-dispatches", args=[other_product.pk]), body, format="json"
        ).status_code
        == 403
    )
    assert (
        client.put(
            reverse("platform-service-managers", args=[feature.product_id]),
            {"user_id": str(owner.pk), "enabled": True},
            format="json",
        ).status_code
        == 403
    )
    assert not member.is_staff and membership.role == "member"


def test_service_report_revocation_is_fresh_and_does_not_open_ordinary_reads(
    owner, org, member, membership, feature, client
):
    PlatformOwnership.objects.create(owner=owner)
    mapping(owner, feature.product, org, [owner, member])
    ServiceManager.objects.create(product=feature.product, user=member)
    notice = send(owner, product=feature.product, category="official_notice")
    activity = send(owner, product=feature.product)
    client.force_authenticate(member)
    url = reverse("dispatch-receipts", args=[notice.pk])
    assert client.get(url).data["count"] == 2
    assert client.get(reverse("dispatch-receipts", args=[activity.pk])).status_code == 403
    delivery = Delivery.objects.get(notification__dispatch=notice, notification__recipient=member)
    mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    report = client.get(url, {"read": "true"})
    assert report.data["count"] == 1 and report.data["results"][0]["recipient_id"] == str(member.pk)
    ServiceManager.objects.filter(user=member).delete()
    assert client.get(url).status_code == 403


def test_idempotent_dispatch_preserves_snapshot_after_new_members_and_read(
    owner, org, member, membership
):
    key = uuid4()
    dispatch = send(owner, org, category="official_notice", idempotency_key=key)
    delivery = Delivery.objects.get(notification__dispatch=dispatch, notification__recipient=member)
    mark_read(actor=member, organization_id=org.pk, delivery_id=delivery.pk)
    newcomer = get_user_model().objects.create_user(username="later")
    Membership.objects.create(organization=org, user=newcomer)
    events = OutboxEvent.objects.count()
    assert send(owner, org, category="official_notice", idempotency_key=key).pk == dispatch.pk
    assert Notification.objects.filter(dispatch=dispatch).count() == 2
    delivery.refresh_from_db()
    assert delivery.read_at is not None
    assert OutboxEvent.objects.count() == events
    with pytest.raises(DomainError) as exc:
        send(owner, org, category="official_notice", idempotency_key=key, title="Changed")
    assert exc.value.code == "dispatch_key_conflict"


def test_selected_recipients_cannot_cross_tenant_and_duplicate_ids_fail(owner, org, outsider):
    for recipients in [[outsider.pk], [owner.pk, owner.pk], [], [str(owner.pk)]]:
        with pytest.raises(DomainError):
            send(owner, org, recipient_ids=recipients)
    assert not NotificationDispatch.objects.exists() and not Notification.objects.exists()


@pytest.mark.parametrize("category", ["administrative", "unknown", True])
def test_only_explicit_supported_categories_can_be_sent(owner, org, category):
    with pytest.raises(DomainError):
        send(owner, org, category=category)
    assert not NotificationDispatch.objects.exists()


def test_service_without_mapping_fails_and_selected_override_rejected(owner, org, feature):
    PlatformOwnership.objects.create(owner=owner)
    with pytest.raises(DomainError):
        send(owner, product=feature.product)
    mapping(owner, feature.product, org, [owner])
    with pytest.raises(DomainError):
        send(owner, product=feature.product, recipient_ids=[owner.pk])
    assert not NotificationDispatch.objects.exists()


def test_fanout_failure_rolls_back_every_tenant(owner, org, member, membership, outsider, feature):
    PlatformOwnership.objects.create(owner=owner)
    other = Organization.objects.create(name="Other")
    Membership.objects.create(organization=other, user=outsider)
    mapping(owner, feature.product, org, [owner, member])
    mapping(owner, feature.product, other, [outsider])
    before = OutboxEvent.objects.count()
    from apps.notifications import dispatches

    real = dispatches.record_change
    calls = []

    def fail_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError()
        return real(**kwargs)

    with patch("apps.notifications.dispatches.record_change", side_effect=fail_second):
        with pytest.raises(RuntimeError):
            send(owner, product=feature.product, category="official_notice")
    assert (
        not NotificationDispatch.objects.exists()
        and not Notification.objects.exists()
        and not OfficialNotice.objects.exists()
    )
    assert OutboxEvent.objects.count() == before


def test_no_staff_bypass_for_global_broadcast(owner, org, feature, platform_operator):
    with pytest.raises(PermissionDenied):
        send(platform_operator, product=feature.product)


def test_dispatch_body_is_strict_and_csrf_enforced(owner, org):
    from rest_framework.test import APIClient

    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("notification-dispatches", args=[org.pk])
    body = {"idempotency_key": str(uuid4()), "title": "Title", "body": "Text"}
    assert browser.post(url, body, format="json").status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    assert (
        browser.post(
            url, body | {"is_official": True}, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 400
    )
    assert browser.post(url, body, format="json", HTTP_X_CSRFTOKEN=token).status_code == 201


def test_broadcast_excludes_inactive_accounts_and_memberships(
    owner, org, member, membership, feature
):
    PlatformOwnership.objects.create(owner=owner)
    mapping(owner, feature.product, org, [owner, member])
    membership.is_active = False
    membership.save()
    dispatch = send(owner, product=feature.product)
    assert Notification.objects.filter(dispatch=dispatch).count() == 1


def test_oversized_org_audience_fails_without_partial_send(owner, org):
    users = [get_user_model()(username=f"bulk-{i}") for i in range(500)]
    get_user_model().objects.bulk_create(users)
    Membership.objects.bulk_create([Membership(organization=org, user=u) for u in users])
    with pytest.raises(DomainError) as exc:
        send(owner, org)
    assert exc.value.code == "invalid_dispatch_audience"
    assert not Notification.objects.exists()


def test_publication_lists_filter_categories_by_current_permissions(
    client, owner, org, member, membership
):
    ordinary = send(owner, org)
    official = send(owner, org, category="official_notice")
    url = reverse("notification-dispatches", args=[org.pk])
    assert client.get(url).data["count"] == 2
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notifications.send": True},
    )
    client.force_authenticate(member)
    result = client.get(url)
    assert result.data["count"] == 1 and result.data["results"][0]["id"] == str(ordinary.pk)
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notices.send": True},
    )
    result = client.get(url)
    assert result.data["count"] == 1 and result.data["results"][0]["id"] == str(official.pk)
    assert "read_count" not in result.data["results"][0]
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={},
    )
    assert client.get(url).status_code == 403
