"""Permissioned ordinary/official publications; service audience is a CENTRAL mapping snapshot."""

from uuid import UUID, uuid5

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.catalog.models import Product
from apps.controlplane.models import GovernanceEvent, PlatformOwnership
from apps.controlplane.services import can_manage_service
from apps.integrations.models import OrganizationServiceIdentity, UserServiceIdentity
from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import Delivery, Notification, NotificationDispatch, OfficialNotice, Preference
from .policy import MAX_BODY_LENGTH, MAX_TITLE_LENGTH
from .services import _text


def authorize(actor, organization_id=None, product_id=None, category="activity"):
    if product_id is not None:
        can_manage_service(actor=actor, product_id=product_id, organization_id=organization_id)
    else:
        membership_for(
            user=actor,
            organization_id=organization_id,
            permission=PlatformPermission.NOTICES_SEND
            if category == "official_notice"
            else PlatformPermission.NOTIFICATIONS_SEND,
        )


def report_authorize(actor, dispatch):
    if dispatch.category != "official_notice":
        raise PermissionDenied("Read reports are restricted to official notices.")
    authorize(actor, dispatch.organization_id, dispatch.product_id, dispatch.category)


@transaction.atomic
def send_dispatch(
    *,
    actor,
    idempotency_key,
    title,
    body,
    category="activity",
    recipient_ids=None,
    organization_id=None,
    product_id=None,
):
    # Global governance lock serializes global manager revocation/ownership with global sends.
    if organization_id is None:
        list(PlatformOwnership.objects.select_for_update().filter(pk=1))
    else:
        get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    authorize(actor, organization_id, product_id, category)
    if product_id is not None:
        get_object_or_404(Product, pk=product_id)
    if (
        not isinstance(idempotency_key, UUID)
        or not isinstance(category, str)
        or category not in {"activity", "official_notice"}
        or not _text(title, MAX_TITLE_LENGTH)
        or not _text(body, MAX_BODY_LENGTH, multiline=True)
    ):
        raise DomainError("invalid_dispatch", "Valid UUID, category and plain text required.", 400)
    if recipient_ids is not None and (
        not isinstance(recipient_ids, list)
        or not 1 <= len(recipient_ids) <= 500
        or any(not isinstance(v, UUID) for v in recipient_ids)
        or len(set(recipient_ids)) != len(recipient_ids)
    ):
        raise DomainError("invalid_dispatch", "1..500 distinct recipient UUIDs required.", 400)
    if product_id is not None and recipient_ids is not None:
        raise DomainError(
            "invalid_dispatch",
            "Service broadcasts select their mapped audience; omit recipient_ids.",
            400,
        )
    selector = sorted(str(v) for v in recipient_ids) if recipient_ids is not None else None
    existing = NotificationDispatch.objects.filter(
        organization_id=organization_id, product_id=product_id, idempotency_key=idempotency_key
    ).first()
    if existing:
        if (
            existing.sender_id,
            existing.category,
            existing.title,
            existing.body,
            existing.selected_recipients,
        ) != (actor.pk, category, title, body, selector):
            raise DomainError("dispatch_key_conflict", "Key has different immutable parameters.")
        return existing
    members = Membership.objects.filter(is_active=True, user__is_active=True)
    if organization_id is not None:
        members = members.filter(organization_id=organization_id)
    if product_id is not None:
        members = members.filter(
            organization_id__in=OrganizationServiceIdentity.objects.filter(
                product_id=product_id
            ).values("organization_id"),
            user_id__in=UserServiceIdentity.objects.filter(product_id=product_id).values("user_id"),
        )
    if recipient_ids is not None:
        members = members.filter(user_id__in=recipient_ids)
    # Bound work before acquiring tenant locks; read audience again after locks.
    initial = list(
        members.order_by("organization_id", "user_id").values_list("organization_id", "user_id")[
            :501
        ]
    )
    if not 1 <= len(initial) <= 500:
        raise DomainError(
            "invalid_dispatch_audience",
            "Mapped active audience must be 1..500 deliveries; no truncation.",
            400,
        )
    org_ids = sorted({org for org, _ in initial})
    organizations = list(
        Organization.objects.select_for_update().filter(pk__in=org_ids).order_by("id")
    )
    # Restrict global send to the tenant set selected before locking; membership changes within
    # those tenants are serialized. New tenant mappings belong to the next publication.
    audience = list(
        members.filter(organization_id__in=org_ids)
        .order_by("organization_id", "user_id")
        .values_list("organization_id", "user_id")[:501]
    )
    if not 1 <= len(audience) <= 500 or (
        recipient_ids is not None and {u for _, u in audience} != set(recipient_ids)
    ):
        raise DomainError(
            "invalid_dispatch_audience",
            "All selected recipients must be active members; max 500.",
            400,
        )
    dispatch = NotificationDispatch.objects.create(
        sender=actor,
        organization_id=organization_id,
        product_id=product_id,
        idempotency_key=idempotency_key,
        category=category,
        title=title,
        body=body,
        selected_recipients=selector,
    )
    for org in organizations:
        users = [u for o, u in audience if o == org.pk]
        if not users:
            continue
        notice = None
        if category == "official_notice":
            notice = OfficialNotice.objects.create(
                organization=org,
                sender=actor,
                idempotency_key=uuid5(dispatch.pk, str(org.pk)),
                title=title,
                body=body,
                audience="selected",
            )
        disabled = set(
            Preference.objects.filter(
                organization=org, user_id__in=users, activity_enabled=False
            ).values_list("user_id", flat=True)
        )
        notifications = [
            Notification(
                organization=org,
                recipient_id=user_id,
                dispatch=dispatch,
                product_id=product_id,
                notice=notice,
                idempotency_key=uuid5(dispatch.pk, str(user_id)),
                source="platform.service_broadcast" if product_id else "platform.publication",
                category=category,
                title=title,
                body=body,
            )
            for user_id in users
        ]
        Notification.objects.bulk_create(notifications)
        now = timezone.now()
        Delivery.objects.bulk_create(
            [
                Delivery(
                    notification=n,
                    status="suppressed"
                    if category == "activity" and n.recipient_id in disabled
                    else "delivered",
                    delivered_at=None
                    if category == "activity" and n.recipient_id in disabled
                    else now,
                )
                for n in notifications
            ]
        )
        record_change(
            organization=org,
            actor=actor,
            action="notice.sent" if notice else "notification.batch_sent",
            target_id=notice.pk if notice else dispatch.pk,
            payload={"recipient_count": len(users)},
        )
    if organization_id is None:
        GovernanceEvent.objects.create(
            actor=actor,
            action="service.broadcast_sent",
            target_id=dispatch.pk,
            product_id=product_id,
        )
    return dispatch


def dispatch_result(dispatch):
    counts = Notification.objects.filter(dispatch=dispatch).aggregate(
        recipient_count=Count("id"),
        delivered_count=Count("id", filter=Q(delivery__status="delivered")),
    )
    return {
        "id": dispatch.pk,
        "category": dispatch.category,
        "organization_id": dispatch.organization_id,
        "product_id": dispatch.product_id,
        "created_at": dispatch.created_at,
        **counts,
    }


def receipts(*, actor, dispatch_id, params):
    dispatch = get_object_or_404(NotificationDispatch, pk=dispatch_id)
    report_authorize(actor, dispatch)
    if set(params) - {"page", "read"} or any(len(params.getlist(k)) != 1 for k in params):
        raise ValidationError({"query": "Only single-valued page and read allowed."})
    qs = (
        Delivery.objects.filter(notification__dispatch=dispatch)
        .select_related("notification__recipient")
        .order_by("notification__organization_id", "notification__recipient_id", "id")
    )
    if "read" in params:
        if params["read"] not in {"true", "false"}:
            raise ValidationError({"read": "Expected true or false."})
        qs = qs.filter(read_at__isnull=params["read"] == "false")
    return qs
