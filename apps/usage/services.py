"""Trusted internal product adapter. Never expose consumer identity from HTTP input.

All writers lock Organization FIRST (shared with membership, Billing and Outbox). No
network calls in these transactions. Availability derives from unexpired holds, so cleanup
is operational housekeeping, never a correctness dependency.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Product
from apps.integrations.services import record_change
from apps.organizations.models import Organization
from config.exceptions import DomainError

from .models import LedgerEntry, Reservation, Wallet

MAX_CREDITS = 9223372036854775807
MAX_RESERVATION_TTL = timedelta(days=7)


@dataclass(frozen=True)
class ProductConsumer:
    """Explicit trusted in-process identity, NOT a credential or service authentication."""

    product_id: UUID

    def __post_init__(self):
        if not isinstance(self.product_id, UUID):
            raise ValueError("ProductConsumer requires a product UUID.")


def _invalid():
    raise DomainError("invalid_usage_input", "Invalid credit operation parameters.", 400)


def _amount(value):
    if type(value) is not int or not 1 <= value <= MAX_CREDITS:
        _invalid()


def _consumer(value):
    if not isinstance(value, ProductConsumer):
        raise PermissionDenied("Trusted ProductConsumer required.")
    return value.product_id


def _operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("usage.allocate_credits")
    ):
        raise PermissionDenied("Active central staff with usage.allocate_credits required.")


def held_credits(wallet, *, at):
    return wallet.reservations.filter(status=Reservation.Status.HELD, expires_at__gt=at).aggregate(
        total=Sum("amount", default=0)
    )["total"]


def _entry(*, org, wallet, kind, delta=0, reservation=None, reference=None, actor=None):
    if wallet.sequence >= MAX_CREDITS:
        raise DomainError("credit_sequence_overflow", "Ledger sequence exhausted.")
    wallet.sequence += 1
    wallet.save(update_fields=["sequence"])
    entry = LedgerEntry.objects.create(
        wallet=wallet,
        sequence=wallet.sequence,
        kind=kind,
        delta=delta,
        balance_after=wallet.balance,
        reservation=reservation,
        allocation_reference=reference,
        actor=actor,
    )
    record_change(
        organization=org,
        actor=actor,
        action=f"usage.{kind}",
        target_id=entry.pk,
        payload={"product_id": str(wallet.product_id)},
    )
    return entry


@transaction.atomic
def allocate_credits(*, actor, organization_id, product_id, amount, reference):
    _operator(actor)
    _amount(amount)
    if (
        not isinstance(reference, str)
        or not 1 <= len(reference) <= 160
        or reference != reference.strip()
        or any(ord(c) < 32 or ord(c) == 127 for c in reference)
    ):
        _invalid()
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    product = get_object_or_404(Product, pk=product_id)
    existing = (
        LedgerEntry.objects.select_related("wallet").filter(allocation_reference=reference).first()
    )
    if existing:
        if (existing.wallet.organization_id, existing.wallet.product_id, existing.delta) != (
            org.pk,
            product.pk,
            amount,
        ):
            raise DomainError(
                "allocation_reference_conflict", "Allocation reference has different parameters."
            )
        return existing
    wallet, _ = Wallet.objects.get_or_create(organization=org, product=product)
    if wallet.balance > MAX_CREDITS - amount:
        raise DomainError("credit_overflow", "Credit balance limit exceeded.")
    try:
        with transaction.atomic():
            wallet.balance += amount
            wallet.save(update_fields=["balance"])
            return _entry(
                org=org,
                wallet=wallet,
                kind=LedgerEntry.Kind.ALLOCATION,
                delta=amount,
                reference=reference,
                actor=actor,
            )
    except IntegrityError as exc:
        if LedgerEntry.objects.filter(allocation_reference=reference).exists():
            raise DomainError(
                "allocation_reference_conflict", "Allocation reference already used."
            ) from exc
        raise


@transaction.atomic
def reserve_credits(*, consumer, organization_id, amount, idempotency_key, expires_at):
    product_id = _consumer(consumer)
    _amount(amount)
    if (
        not isinstance(idempotency_key, UUID)
        or not isinstance(expires_at, datetime)
        or timezone.is_naive(expires_at)
    ):
        _invalid()
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    wallet = get_object_or_404(Wallet, organization=org, product_id=product_id)
    existing = Reservation.objects.filter(wallet=wallet, idempotency_key=idempotency_key).first()
    if existing:
        if (existing.amount, existing.expires_at) != (amount, expires_at):
            raise DomainError(
                "reservation_key_conflict", "Reservation key has different parameters."
            )
        return existing  # Never resurrect terminal or expired holds on retry.
    now = timezone.now()
    if not now + timedelta(seconds=1) <= expires_at <= now + MAX_RESERVATION_TTL:
        _invalid()
    if wallet.balance - held_credits(wallet, at=now) < amount:
        raise DomainError("insufficient_credits", "Not enough available product credits.")
    reservation = Reservation.objects.create(
        wallet=wallet, amount=amount, idempotency_key=idempotency_key, expires_at=expires_at
    )
    _entry(org=org, wallet=wallet, kind=LedgerEntry.Kind.RESERVATION, reservation=reservation)
    return reservation


def _locked_reservation(consumer, organization_id, reservation_id):
    product_id = _consumer(consumer)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    reservation = get_object_or_404(
        Reservation.objects.select_related("wallet"),
        pk=reservation_id,
        wallet__organization=org,
        wallet__product_id=product_id,
    )
    return org, reservation


@transaction.atomic
def consume_credits(*, consumer, organization_id, reservation_id, amount):
    _amount(amount)
    org, reservation = _locked_reservation(consumer, organization_id, reservation_id)
    if reservation.status == Reservation.Status.CONSUMED and reservation.consumed_amount == amount:
        return reservation
    if reservation.status != Reservation.Status.HELD:
        raise DomainError(
            "reservation_closed", "Reservation is already closed or consumed differently."
        )
    now = timezone.now()
    if reservation.expires_at <= now:
        raise DomainError("reservation_expired", "Expired reservations cannot be consumed.")
    if amount > reservation.amount:
        raise DomainError("reservation_amount_exceeded", "Consumption exceeds the reserved amount.")
    wallet = reservation.wallet
    if wallet.balance < amount:
        raise DomainError("credit_integrity_error", "Ledger reconciliation required.")
    wallet.balance -= amount
    wallet.save(update_fields=["balance"])
    reservation.status, reservation.consumed_amount = Reservation.Status.CONSUMED, amount
    reservation.closed_at = now
    reservation.save(update_fields=["status", "consumed_amount", "closed_at"])
    _entry(
        org=org,
        wallet=wallet,
        kind=LedgerEntry.Kind.CONSUMPTION,
        delta=-amount,
        reservation=reservation,
    )
    return reservation


@transaction.atomic
def release_credits(*, consumer, organization_id, reservation_id):
    org, reservation = _locked_reservation(consumer, organization_id, reservation_id)
    if reservation.status in (Reservation.Status.RELEASED, Reservation.Status.EXPIRED):
        return reservation
    if reservation.status != Reservation.Status.HELD:
        raise DomainError("reservation_closed", "Consumed credits cannot be refunded by releasing.")
    now = timezone.now()
    expired = reservation.expires_at <= now
    reservation.status = Reservation.Status.EXPIRED if expired else Reservation.Status.RELEASED
    reservation.closed_at = now
    reservation.save(update_fields=["status", "closed_at"])
    _entry(
        org=org,
        wallet=reservation.wallet,
        reservation=reservation,
        kind=LedgerEntry.Kind.EXPIRATION if expired else LedgerEntry.Kind.RELEASE,
    )
    return reservation


def expire_reservations(*, limit=500):
    """Bounded batch; each release rechecks expiry/status under the org lock. Safe to race."""
    if type(limit) is not int or not 1 <= limit <= 5000:
        _invalid()
    candidates = list(
        Reservation.objects.filter(status=Reservation.Status.HELD, expires_at__lte=timezone.now())
        .order_by("expires_at", "pk")
        .values_list("pk", "wallet__organization_id", "wallet__product_id")[:limit]
    )
    for reservation_id, org_id, product_id in candidates:
        try:
            release_credits(
                consumer=ProductConsumer(product_id),
                organization_id=org_id,
                reservation_id=reservation_id,
            )
        except DomainError as exc:
            if exc.code != "reservation_closed":
                raise
    return len(candidates)
