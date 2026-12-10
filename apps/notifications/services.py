"""In-process trusted creation and recipient-authorized writes, serialized by org lock.

Do not wire emit_notification directly to client input. Source is attribution, not a
credential. Product/resource authorization is the responsibility of its trusted caller.
"""

import re
from uuid import UUID

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import Delivery, Notification, Preference
from .policy import MANDATORY_CATEGORIES, MAX_BODY_LENGTH, MAX_TITLE_LENGTH, Category


def _text(value, limit, *, multiline=False):
    return (
        isinstance(value, str)
        and 1 <= len(value) <= limit
        and bool(value.strip())
        and not any(
            (ord(c) < 32 and not (multiline and c == "\n"))
            or 127 <= ord(c) <= 159
            or 0xD800 <= ord(c) <= 0xDFFF
            for c in value
        )
    )


@transaction.atomic
def emit_notification(
    *, organization_id, recipient_id, idempotency_key, source, category, title, body
):
    """Trusted explicit creation; one fixed recipient, immutable contents, no fan-out.

    Invalid membership is checked even on replay. Existing suppressed/read deliveries
    are returned untouched. Required categories bypass only optional preference, not scope.
    """
    if (
        not isinstance(idempotency_key, UUID)
        or not isinstance(source, str)
        or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", source)
        or not isinstance(category, str)
        or category not in {Category.ACTIVITY, Category.ADMINISTRATIVE}
        or not _text(title, MAX_TITLE_LENGTH)
        or not _text(body, MAX_BODY_LENGTH, multiline=True)
    ):
        raise DomainError("invalid_notification", "Invalid notification contract.", 400)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership = get_object_or_404(
        Membership, organization=org, user_id=recipient_id, is_active=True, user__is_active=True
    )
    existing = Notification.objects.filter(
        organization=org, recipient_id=membership.user_id, idempotency_key=idempotency_key
    ).first()
    if existing:
        if (existing.source, existing.category, existing.title, existing.body) != (
            source,
            category,
            title,
            body,
        ):
            raise DomainError(
                "notification_key_conflict", "Notification key has different immutable content."
            )
        return Delivery.objects.get(notification=existing, channel=Delivery.Channel.IN_APP)
    preference = Preference.objects.filter(organization=org, user_id=membership.user_id).first()
    enabled = category in MANDATORY_CATEGORIES or preference is None or preference.activity_enabled
    notification = Notification.objects.create(
        organization=org,
        recipient_id=membership.user_id,
        idempotency_key=idempotency_key,
        source=source,
        category=category,
        title=title,
        body=body,
    )
    delivery = Delivery.objects.create(
        notification=notification,
        status=(Delivery.Status.DELIVERED if enabled else Delivery.Status.SUPPRESSED),
        delivered_at=timezone.now() if enabled else None,
    )
    record_change(
        organization=org, actor=None, action="notification.created", target_id=delivery.pk
    )
    return delivery


@transaction.atomic
def update_preferences(*, actor, organization_id, activity_enabled):
    if type(activity_enabled) is not bool:
        raise DomainError(
            "invalid_notification_preference", "Boolean activity_enabled required.", 400
        )
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.pk)
    preference = Preference.objects.filter(organization=org, user=actor).first()
    # An explicit first write of the default is still a recorded preference choice.
    if preference is None:
        preference = Preference.objects.create(
            organization=org, user=actor, activity_enabled=activity_enabled
        )
    elif preference.activity_enabled != activity_enabled:
        preference.activity_enabled = activity_enabled
        preference.save(update_fields=["activity_enabled", "updated_at"])
    else:
        return preference
    record_change(
        organization=org,
        actor=actor,
        action="notification.preference_changed",
        target_id=preference.pk,
    )
    return preference


@transaction.atomic
def mark_read(*, actor, organization_id, delivery_id):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    membership_for(user=actor, organization_id=org.pk)
    delivery = get_object_or_404(
        Delivery.objects.select_related("notification"),
        pk=delivery_id,
        notification__organization=org,
        notification__recipient=actor,
        channel=Delivery.Channel.IN_APP,
        status=Delivery.Status.DELIVERED,
    )
    if delivery.read_at is None:
        delivery.read_at = max(timezone.now(), delivery.delivered_at)
        delivery.save(update_fields=["read_at"])
        record_change(
            organization=org, actor=actor, action="notification.read", target_id=delivery.pk
        )
    return delivery
