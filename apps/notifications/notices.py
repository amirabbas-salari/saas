"""Official notices: immutable fan-out, explicit permission and narrowly scoped read reports."""

from uuid import UUID, uuid5

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import Delivery, Notification, OfficialNotice
from .policy import MAX_BODY_LENGTH, MAX_NOTICE_RECIPIENTS, MAX_TITLE_LENGTH, Category
from .services import _text


def authorize(*, user, organization_id):
    return membership_for(
        user=user, organization_id=organization_id, permission=PlatformPermission.NOTICES_SEND
    )


@transaction.atomic
def send_notice(*, actor, organization_id, idempotency_key, title, body, recipient_ids=None):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    authorize(user=actor, organization_id=org.pk)
    if (
        not isinstance(idempotency_key, UUID)
        or not _text(title, MAX_TITLE_LENGTH)
        or not _text(body, MAX_BODY_LENGTH, multiline=True)
    ):
        raise DomainError(
            "invalid_notice", "UUID key and valid plain-text title/body required.", 400
        )
    if recipient_ids is not None and (
        not isinstance(recipient_ids, list)
        or not 1 <= len(recipient_ids) <= MAX_NOTICE_RECIPIENTS
        or any(not isinstance(value, UUID) for value in recipient_ids)
        or len(set(recipient_ids)) != len(recipient_ids)
    ):
        raise DomainError(
            "invalid_notice", "Supply 1..500 distinct recipient UUIDs or omit for all.", 400
        )
    audience = "all" if recipient_ids is None else "selected"
    existing = OfficialNotice.objects.filter(
        organization=org, idempotency_key=idempotency_key
    ).first()
    if existing:
        old_recipients = set(
            Notification.objects.filter(notice=existing).values_list("recipient_id", flat=True)
        )
        if (existing.sender_id, existing.title, existing.body, existing.audience) != (
            actor.pk,
            title,
            body,
            audience,
        ) or (recipient_ids is not None and old_recipients != set(recipient_ids)):
            raise DomainError(
                "notice_key_conflict", "Notice key has different immutable content/audience."
            )
        return existing  # Never adds new members, redelivers or resets read_at on replay.
    recipients = Membership.objects.filter(organization=org, is_active=True, user__is_active=True)
    if recipient_ids is not None:
        recipients = recipients.filter(user_id__in=recipient_ids)
    recipients = list(
        recipients.order_by("user_id").values_list("user_id", flat=True)[
            : MAX_NOTICE_RECIPIENTS + 1
        ]
    )
    if (
        not recipients
        or len(recipients) > MAX_NOTICE_RECIPIENTS
        or (recipient_ids is not None and set(recipients) != set(recipient_ids))
    ):
        raise DomainError(
            "invalid_notice_recipients",
            "All recipients must be active members; audience must be 1..500.",
            400,
        )
    notice = OfficialNotice.objects.create(
        organization=org,
        sender=actor,
        idempotency_key=idempotency_key,
        title=title,
        body=body,
        audience=audience,
    )
    notifications = [
        Notification(
            organization=org,
            recipient_id=user_id,
            notice=notice,
            idempotency_key=uuid5(notice.pk, str(user_id)),
            source="platform.official_notice",
            category=Category.OFFICIAL_NOTICE,
            title=title,
            body=body,
        )
        for user_id in recipients
    ]
    Notification.objects.bulk_create(notifications)
    delivered_at = timezone.now()
    Delivery.objects.bulk_create(
        [
            Delivery(notification=n, status=Delivery.Status.DELIVERED, delivered_at=delivered_at)
            for n in notifications
        ]
    )
    record_change(
        organization=org,
        actor=actor,
        action="notice.sent",
        target_id=notice.pk,
        payload={"recipient_count": len(recipients)},
    )
    return notice


def notices_for(*, user, organization_id):
    authorize(user=user, organization_id=organization_id)
    return (
        OfficialNotice.objects.filter(organization_id=organization_id)
        .annotate(
            recipient_count=Count("notification"),
            read_count=Count(
                "notification", filter=Q(notification__delivery__read_at__isnull=False)
            ),
        )
        .order_by("-created_at", "id")
    )


def receipts_for(*, user, organization_id, notice_id, params):
    # Lookup publication in authorized org first; never accepts arbitrary delivery IDs.
    get_object_or_404(notices_for(user=user, organization_id=organization_id), pk=notice_id)
    if set(params) - {"page", "read"} or any(len(params.getlist(key)) != 1 for key in params):
        raise ValidationError({"query": ["Only single-valued page and read allowed."]})
    queryset = (
        Delivery.objects.filter(
            notification__notice_id=notice_id,
            notification__organization_id=organization_id,
            status=Delivery.Status.DELIVERED,
            channel=Delivery.Channel.IN_APP,
        )
        .select_related("notification__recipient")
        .order_by("notification__recipient_id", "id")
    )
    if "read" in params:
        if params["read"] not in {"true", "false"}:
            raise ValidationError({"read": ["Expected true or false."]})
        queryset = queryset.filter(read_at__isnull=params["read"] == "false")
    return queryset
