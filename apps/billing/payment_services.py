"""Durable manual verification, then independently retriable commercial registration."""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.integrations.models import OrganizationServiceIdentity, ProductEntitlementSync
from apps.organizations.models import Organization
from config.exceptions import DomainError

from .models import ManualPayment, Order, PaymentAuthorization, SettlementClaim
from .payment_proofs import sign_payment
from .services import _check_subscription, _reference, next_month, require_operator


def require_no_pending_payment(org, product_id, exclude_order_id=None):
    pending = PaymentAuthorization.objects.filter(
        order__organization=org, order__offer__product_id=product_id, applied_at=None
    )
    if exclude_order_id:
        pending = pending.exclude(order_id=exclude_order_id)
    if pending.exists():
        raise DomainError(
            "payment_registration_pending", "Register the previous verified payment first."
        )


def claim_reference(*, order, reference):
    existing = SettlementClaim.objects.filter(order=order).first()
    if existing:
        if existing.reference != reference:
            raise DomainError("payment_conflict", "Order has another settlement reference.")
        return existing
    try:
        with transaction.atomic():
            return SettlementClaim.objects.create(order=order, reference=reference)
    except IntegrityError:
        raise DomainError(
            "payment_reference_used", "Settlement reference already claimed."
        ) from None


@sensitive_variables("settlement_reference")
@transaction.atomic
def verify_manual_payment(
    *, actor, organization_id, order_id, settlement_reference, amount_irr, currency
):
    """Operator MUST verify real settlement first. This function never calls a bank."""
    require_operator(actor)
    return _verify_payment(
        actor=actor,
        organization_id=organization_id,
        order_id=order_id,
        settlement_reference=settlement_reference,
        amount_irr=amount_irr,
        currency=currency,
    )


@sensitive_variables("settlement_reference")
@transaction.atomic
def _verify_payment(
    *,
    actor,
    organization_id,
    order_id,
    settlement_reference,
    amount_irr,
    currency,
    source_credential=None,
    source_service_user_id="",
):
    """Private shared writer; only operator/delegated policy adapters may enter here."""
    if not _reference(settlement_reference) or type(amount_irr) is not int or currency != "IRR":
        raise DomainError("invalid_billing_input", "Invalid settlement input.", 400)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    order = get_object_or_404(Order.objects.select_related("offer"), pk=order_id, organization=org)
    if amount_irr != order.amount_irr:
        raise DomainError("payment_mismatch", "Amount must match the IRR order exactly.")
    existing = PaymentAuthorization.objects.filter(order=order).first()
    if existing:
        claim_reference(order=order, reference=settlement_reference)
        return existing
    if order.status != "pending" or ManualPayment.objects.filter(order=order).exists():
        raise DomainError("order_not_pending", "Only an unpaid pending order can be verified here.")
    require_no_pending_payment(org, order.offer.product_id)
    subscription = _check_subscription(org, order.offer)
    mapping = get_object_or_404(
        OrganizationServiceIdentity, organization=org, product_id=order.offer.product_id
    )
    features = list(order.offer.features.order_by("pk"))
    if any(not feature.service_feature_id for feature in features):
        raise DomainError("service_mapping_required", "Every paid feature needs a real service ID.")
    claim_reference(order=order, reference=settlement_reference)
    now = timezone.now()
    start = max(now, subscription.ends_at) if subscription else now
    authorization = PaymentAuthorization(
        order=order,
        confirmed_by=actor,
        source_credential=source_credential,
        source_service_user_id=source_service_user_id,
        period_start=start,
        period_end=next_month(start),
        previous_end=subscription.ends_at if subscription else None,
    )
    claims = {
        "schema_version": 1,
        "kind": "manual_payment_authorization",
        "issuer": settings.BILLING_RECEIPT_ISSUER,
        "audience": "product:" + str(order.offer.product_id),
        "payment_id": str(authorization.pk),
        "order_id": str(order.pk),
        "product_id": str(order.offer.product_id),
        "platform_organization_id": str(org.pk),
        "service_organization_id": mapping.external_id,
        "offer_id": str(order.offer_id),
        "amount_irr": order.amount_irr,
        "currency": "IRR",
        "verified_at": now.isoformat(),
        "period_start": start.isoformat(),
        "period_end": authorization.period_end.isoformat(),
        "base_revision": ProductEntitlementSync.objects.filter(
            organization=org, product_id=order.offer.product_id
        )
        .values_list("revision", flat=True)
        .first()
        or 0,
        "features": [
            {
                "platform_feature_id": str(f.pk),
                "service_feature_id": f.service_feature_id,
                "licensed_user_limit": order.offer.seat_limit,
            }
            for f in features
        ],
    }
    authorization.proof = sign_payment(claims)
    authorization.save(force_insert=True)
    from apps.integrations.services import record_change

    record_change(
        organization=org,
        actor=actor,
        action="billing.payment_verified",
        target_id=authorization.pk,
        payload={"product_id": str(order.offer.product_id)},
    )
    return authorization


@transaction.atomic
def apply_authorized_payment(*, organization_id, order_id):
    from .services import _apply_manual_payment

    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    order = get_object_or_404(Order.objects.select_related("offer"), pk=order_id, organization=org)
    authorization = get_object_or_404(PaymentAuthorization.objects.select_for_update(), order=order)
    if authorization.applied_at is not None:
        return authorization
    claim = SettlementClaim.objects.get(order=order)
    _apply_manual_payment(
        actor=authorization.confirmed_by,
        organization_id=org.pk,
        order_id=order.pk,
        settlement_reference=claim.reference,
        amount_irr=order.amount_irr,
        currency="IRR",
        authorization=authorization,
    )
    authorization.applied_revision = ProductEntitlementSync.objects.get(
        organization=org, product_id=order.offer.product_id
    ).revision
    authorization.applied_at = timezone.now()
    authorization.last_error = ""
    authorization.save(update_fields=["applied_at", "applied_revision", "last_error"])
    return authorization


def reconcile_payment(*, organization_id, order_id):
    # Never run this under an outer atomic block that would erase attempt/error tracking.
    from django.db import connection
    from django.db.models import F

    if connection.in_atomic_block:
        raise RuntimeError("Payment retry worker requires an independent transaction boundary.")
    PaymentAuthorization.objects.filter(
        order_id=order_id, order__organization_id=organization_id
    ).update(attempts=F("attempts") + 1)
    try:
        return apply_authorized_payment(organization_id=organization_id, order_id=order_id)
    except Exception as exc:
        PaymentAuthorization.objects.filter(
            order_id=order_id, order__organization_id=organization_id, applied_at=None
        ).update(last_error=type(exc).__name__[:120])
        raise
