"""Manual settlement only. No browser can assert payment success or mint grants."""

import calendar
import re
from datetime import timezone as datetime_timezone
from uuid import UUID

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Feature, Product
from apps.entitlements.services import provision_grant
from apps.integrations.services import record_change
from apps.organizations.models import Organization
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import (
    ManualPayment,
    Offer,
    OfferFeature,
    OfferPublication,
    Order,
    Subscription,
    SubscriptionGrant,
)


def require_operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("billing.manage_billing")
    ):
        raise PermissionDenied("Active central staff with billing.manage_billing required.")


def require_owner(*, user, organization_id):
    membership = membership_for(user=user, organization_id=organization_id)
    if membership.role != "owner":
        raise PermissionDenied("Organization owner required for billing.")
    return membership


def _invalid():
    raise DomainError("invalid_billing_input", "Invalid billing input.", 400)


def _reference(value):
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 160
        and value == value.strip()
        and not any(ord(c) < 32 or ord(c) == 127 for c in value)
    )


@transaction.atomic
def publish_offer(*, actor, product_id, code, name, amount_irr, seat_limit, feature_ids):
    require_operator(actor)
    if (
        not isinstance(code, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", code)
        or not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 120
        or any(ord(c) < 32 or ord(c) == 127 for c in name)
        or type(amount_irr) is not int
        or not 1 <= amount_irr <= 9223372036854775807
        or type(seat_limit) is not int
        or not 1 <= seat_limit <= 2147483647
        or not isinstance(feature_ids, (list, tuple))
        or not 1 <= len(feature_ids) <= 100
    ):
        _invalid()
    try:
        feature_ids = [UUID(str(value)) for value in feature_ids]
    except (ValueError, TypeError, AttributeError):
        _invalid()
    if len(set(feature_ids)) != len(feature_ids):
        _invalid()
    product = get_object_or_404(Product.objects.select_for_update(), pk=product_id)
    features = list(Feature.objects.filter(pk__in=feature_ids, product=product))
    if len(features) != len(feature_ids):
        _invalid()
    existing = Offer.objects.filter(code=code).first()
    if existing:
        if (
            existing.product_id,
            existing.name,
            existing.amount_irr,
            existing.seat_limit,
            set(existing.features.values_list("pk", flat=True)),
        ) != (product.pk, name.strip(), amount_irr, seat_limit, set(feature_ids)):
            raise DomainError("offer_conflict", "Plan code already has different immutable terms.")
        return existing
    try:
        with transaction.atomic():
            offer = Offer.objects.create(
                product=product,
                code=code,
                name=name.strip(),
                amount_irr=amount_irr,
                seat_limit=seat_limit,
            )
    except IntegrityError as exc:
        if Offer.objects.filter(code=code).exists():
            raise DomainError("offer_conflict", "Plan code is already in use.") from exc
        raise
    OfferFeature.objects.bulk_create(
        [OfferFeature(offer=offer, feature=feature) for feature in features]
    )
    OfferPublication.objects.create(offer=offer, actor=actor, is_available=True)
    return offer


@transaction.atomic
def set_offer_availability(*, actor, offer_id, available):
    require_operator(actor)
    if type(available) is not bool:
        _invalid()
    offer = get_object_or_404(Offer.objects.select_for_update(), pk=offer_id)
    if offer.is_available != available:
        offer.is_available = available
        offer.save(update_fields=["is_available"])
        OfferPublication.objects.create(offer=offer, actor=actor, is_available=available)
    return offer


def _check_subscription(org, offer):
    subscription = Subscription.objects.filter(
        organization=org, product_id=offer.product_id
    ).first()
    if subscription and subscription.offer_id != offer.pk:
        raise DomainError("plan_change_unsupported", "This product already has a different plan.")
    if subscription:
        links = list(subscription.grant_links.select_related("grant"))
        if (
            len(links) != offer.features.count()
            or any(
                link.grant.revoked_at is not None
                or link.grant.ends_at != subscription.ends_at
                or link.grant.seat_limit != offer.seat_limit
                or link.grant.organization_id != org.pk
                for link in links
            )
            or {link.grant.feature_id for link in links}
            != set(offer.features.values_list("pk", flat=True))
        ):
            raise DomainError(
                "subscription_conflict", "Subscription grants require operator reconciliation."
            )
    else:
        from apps.entitlements.models import FeatureGrant

        if FeatureGrant.objects.filter(organization=org, feature__in=offer.features.all()).exists():
            raise DomainError(
                "entitlement_conflict", "Existing entitlements cannot be silently adopted."
            )
    return subscription


@transaction.atomic
def create_order(*, actor, organization_id, offer_id, idempotency_key):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    require_owner(user=actor, organization_id=org.pk)
    if not isinstance(idempotency_key, UUID):
        _invalid()
    existing = Order.objects.filter(organization=org, idempotency_key=idempotency_key).first()
    if existing:
        if existing.offer_id != offer_id:
            raise DomainError("idempotency_conflict", "Key belongs to a different order request.")
        return existing
    offer = get_object_or_404(Offer.objects.select_for_update(), pk=offer_id, is_available=True)
    _check_subscription(org, offer)
    order = Order.objects.create(
        organization=org,
        created_by=actor,
        offer=offer,
        idempotency_key=idempotency_key,
        amount_irr=offer.amount_irr,
    )
    record_change(organization=org, actor=actor, action="billing.order_created", target_id=order.pk)
    return order


@transaction.atomic
def cancel_order(*, actor, organization_id, order_id):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    require_owner(user=actor, organization_id=org.pk)
    order = get_object_or_404(Order, pk=order_id, organization=org)
    from .models import PaymentAuthorization

    if PaymentAuthorization.objects.filter(order=order).exists():
        raise DomainError("payment_already_verified", "Verified payment cannot be cancelled.")
    if order.status == Order.Status.PAID:
        raise DomainError("order_already_paid", "Paid orders cannot be cancelled or refunded here.")
    if order.status == Order.Status.PENDING:
        order.status, order.cancelled_at = Order.Status.CANCELLED, timezone.now()
        order.save(update_fields=["status", "cancelled_at"])
        record_change(
            organization=org, actor=actor, action="billing.order_cancelled", target_id=order.pk
        )
    return order


def next_month(at):
    # One Gregorian calendar month in UTC, clamped at month end; never implicit 30-day billing.
    at = at.astimezone(datetime_timezone.utc)
    year, month = (at.year + 1, 1) if at.month == 12 else (at.year, at.month + 1)
    return at.replace(year=year, month=month, day=min(at.day, calendar.monthrange(year, month)[1]))


@sensitive_variables("settlement_reference")
@transaction.atomic
def _apply_manual_payment(
    *,
    actor,
    organization_id,
    order_id,
    settlement_reference,
    amount_irr,
    currency,
    authorization=None,
):
    if not _reference(settlement_reference) or type(amount_irr) is not int or currency != "IRR":
        _invalid()
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    order = get_object_or_404(Order.objects.select_related("offer"), pk=order_id, organization=org)
    if amount_irr != order.amount_irr:
        raise DomainError("payment_mismatch", "Payment amount must exactly match the order in IRR.")
    if order.status == Order.Status.PAID:
        payment = ManualPayment.objects.get(order=order)
        if payment.settlement_reference != settlement_reference:
            raise DomainError(
                "payment_conflict", "Order was confirmed using another settlement reference."
            )
        return order
    if order.status != Order.Status.PENDING:
        raise DomainError("order_cancelled", "Cancelled orders cannot be paid.")
    from .payment_services import claim_reference, require_no_pending_payment

    require_no_pending_payment(
        org, order.offer.product_id, exclude_order_id=order.pk if authorization else None
    )
    claim_reference(order=order, reference=settlement_reference)
    subscription = _check_subscription(org, order.offer)
    if authorization:
        if authorization.previous_end != (subscription.ends_at if subscription else None):
            raise DomainError("subscription_conflict", "Verified period requires reconciliation.")
        start, end = authorization.period_start, authorization.period_end
    else:
        start = max(timezone.now(), subscription.ends_at) if subscription else timezone.now()
        end = next_month(start)
    # Unique global settlement reference also serializes concurrent cross-tenant reuse.
    try:
        with transaction.atomic():
            ManualPayment.objects.create(
                order=order,
                settlement_reference=settlement_reference,
                amount_irr=amount_irr,
                confirmed_by=actor,
            )
    except IntegrityError as exc:
        if ManualPayment.objects.filter(settlement_reference=settlement_reference).exists():
            raise DomainError(
                "payment_reference_used", "Settlement reference already used."
            ) from exc
        raise
    if subscription is None:
        subscription = Subscription.objects.create(
            organization=org,
            product=order.offer.product,
            offer=order.offer,
            starts_at=start,
            ends_at=end,
        )
        for feature in order.offer.features.order_by("pk"):
            grant = provision_grant(
                organization_id=org.pk,
                feature=feature,
                reference=f"billing:{subscription.pk}:{feature.pk}",
                seat_limit=order.offer.seat_limit,
                starts_at=start,
                ends_at=end,
                actor=actor,
            )
            SubscriptionGrant.objects.create(subscription=subscription, grant=grant)
    else:
        from apps.entitlements.services import extend_billing_grant

        for link in subscription.grant_links.select_related("grant").order_by("grant_id"):
            extend_billing_grant(
                organization=org,
                actor=actor,
                grant=link.grant,
                previous_end=subscription.ends_at,
                starts_at=start,
                ends_at=end,
            )
        subscription.ends_at = end
        subscription.save(update_fields=["ends_at"])
    # provision_grant uses its own locked Organization instance and increments its version.
    # Refresh the shared sequence before appending the payment event in this same transaction.
    org.refresh_from_db(fields=["version"])
    order.status, order.subscription = Order.Status.PAID, subscription
    order.period_start, order.period_end, order.confirmed_at = start, end, timezone.now()
    order.save(
        update_fields=["status", "subscription", "period_start", "period_end", "confirmed_at"]
    )
    record_change(
        organization=org, actor=actor, action="billing.payment_confirmed", target_id=order.pk
    )
    return order


@sensitive_variables("settlement_reference")
@transaction.atomic
def confirm_manual_payment(
    *, actor, organization_id, order_id, settlement_reference, amount_irr, currency
):
    """Legacy atomic path preserved; detached authorizations must use reconciliation."""
    require_operator(actor)
    return _apply_manual_payment(
        actor=actor,
        organization_id=organization_id,
        order_id=order_id,
        settlement_reference=settlement_reference,
        amount_irr=amount_irr,
        currency=currency,
    )
