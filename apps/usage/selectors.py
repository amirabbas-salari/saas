from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.organizations.models import Organization
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import LedgerEntry, Reservation, Wallet


def require_reader(*, user, organization_id):
    membership = membership_for(user=user, organization_id=organization_id)
    if membership.role != "owner":
        raise PermissionDenied("Active organization owner required to read usage credits.")


@transaction.atomic
def wallet_snapshot(*, user, organization_id, product_id):
    # Lock the same row as writers to get balance and effective held sum at one point.
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    require_reader(user=user, organization_id=org.pk)
    wallet = get_object_or_404(Wallet, organization=org, product_id=product_id)
    now = timezone.now()
    held = wallet.reservations.filter(status=Reservation.Status.HELD, expires_at__gt=now).aggregate(
        total=Sum("amount", default=0)
    )["total"]
    if held > wallet.balance:
        raise DomainError("credit_integrity_error", "Wallet requires operator reconciliation.")
    return {
        "id": wallet.pk,
        "product_id": wallet.product_id,
        "balance": wallet.balance,
        "reserved": held,
        "available": wallet.balance - held,
        "as_of": now,
    }


def ledger_for(*, user, organization_id, product_id):
    require_reader(user=user, organization_id=organization_id)
    wallet = get_object_or_404(Wallet, organization_id=organization_id, product_id=product_id)
    return LedgerEntry.objects.filter(wallet=wallet)


def reservations_for(*, user, organization_id, product_id):
    require_reader(user=user, organization_id=organization_id)
    wallet = get_object_or_404(Wallet, organization_id=organization_id, product_id=product_id)
    return Reservation.objects.filter(wallet=wallet)


@transaction.atomic
def verify_wallet(*, organization_id, product_id):
    """Operator reconciliation, read-only; streams history under lock, never auto-repairs.

    This is an O(n) offline check. Schedule away from busy periods: it holds the org
    lock for a complete wallet scan. Ledger is not cryptographically tamper-evident.
    """
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    wallet = get_object_or_404(Wallet, organization=org, product_id=product_id)
    running, expected = 0, 0
    for entry in wallet.entries.order_by("sequence").iterator(chunk_size=1000):
        expected += 1
        running += entry.delta
        if entry.sequence != expected or running < 0 or entry.balance_after != running:
            raise DomainError(
                "credit_integrity_error", "Ledger prefix mismatch; manual investigation required."
            )
    if (
        wallet.entries.filter(reservation__isnull=False)
        .exclude(reservation__wallet=wallet)
        .exists()
    ):
        raise DomainError("credit_integrity_error", "Cross-wallet ledger association.")
    reservations = wallet.reservations.annotate(
        openings=Count("ledgerentry", filter=Q(ledgerentry__kind="reservation")),
        consumptions=Count("ledgerentry", filter=Q(ledgerentry__kind="consumption")),
        releases=Count("ledgerentry", filter=Q(ledgerentry__kind="release")),
        expirations=Count("ledgerentry", filter=Q(ledgerentry__kind="expiration")),
        settled=Sum("ledgerentry__delta", default=0),
    )
    shapes = {"held": (0, 0, 0), "consumed": (1, 0, 0), "released": (0, 1, 0), "expired": (0, 0, 1)}
    for reservation in reservations.iterator(chunk_size=1000):
        if (
            reservation.openings != 1
            or (reservation.consumptions, reservation.releases, reservation.expirations)
            != shapes[reservation.status]
            or reservation.settled != (-(reservation.consumed_amount or 0))
        ):
            raise DomainError("credit_integrity_error", "Reservation/ledger mismatch.")
    now = timezone.now()
    held = wallet.reservations.filter(status="held", expires_at__gt=now).aggregate(
        total=Sum("amount", default=0)
    )["total"]
    if (running, expected) != (wallet.balance, wallet.sequence) or held > running:
        raise DomainError(
            "credit_integrity_error", "Wallet mismatch; manual investigation required."
        )
    return {
        "wallet_id": str(wallet.pk),
        "balance": running,
        "entries": expected,
        "reserved": held,
        "available": running - held,
    }
