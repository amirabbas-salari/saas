import uuid

from django.conf import settings
from django.db import models


class Wallet(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    balance = models.BigIntegerField(default=0)
    sequence = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product_id", "id"]
        permissions = [("allocate_credits", "Can allocate nonmonetary product credits")]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "product"], name="usage_org_product_wallet"
            ),
            models.CheckConstraint(
                condition=models.Q(balance__gte=0), name="usage_nonnegative_balance"
            ),
        ]


class Reservation(models.Model):
    class Status(models.TextChoices):
        HELD = "held", "Held until expiration"
        CONSUMED = "consumed", "Consumed with remainder released"
        RELEASED = "released", "Released"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="reservations")
    idempotency_key = models.UUIDField()
    amount = models.BigIntegerField()
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.HELD)
    consumed_amount = models.BigIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["wallet", "status", "expires_at"], name="usage_due_reservation"),
            models.Index(fields=["status", "expires_at", "id"], name="usage_expiry_batch"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["wallet", "idempotency_key"], name="usage_reservation_key"
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=1), name="usage_positive_reservation"
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")), name="usage_valid_expiry"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="held", consumed_amount__isnull=True, closed_at__isnull=True)
                    | models.Q(
                        status="consumed",
                        consumed_amount__isnull=False,
                        consumed_amount__gte=1,
                        consumed_amount__lte=models.F("amount"),
                        closed_at__isnull=False,
                    )
                    | models.Q(
                        status__in=["released", "expired"],
                        consumed_amount__isnull=True,
                        closed_at__isnull=False,
                    )
                ),
                name="usage_reservation_state",
            ),
        ]


class LedgerEntry(models.Model):
    """Append-only via services. Reservations affect availability, not settled balance."""

    class Kind(models.TextChoices):
        ALLOCATION = "allocation", "Operator allocation"
        RESERVATION = "reservation", "Reserved"
        CONSUMPTION = "consumption", "Consumed"
        RELEASE = "release", "Released"
        EXPIRATION = "expiration", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    sequence = models.PositiveBigIntegerField()
    delta = models.BigIntegerField()
    balance_after = models.BigIntegerField()
    reservation = models.ForeignKey(Reservation, null=True, on_delete=models.PROTECT)
    allocation_reference = models.CharField(max_length=160, null=True, unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sequence"]
        indexes = []
        constraints = [
            models.UniqueConstraint(
                fields=["wallet", "sequence"], name="usage_wallet_ledger_sequence"
            ),
            models.CheckConstraint(
                condition=models.Q(sequence__gte=1), name="usage_entry_positive_sequence"
            ),
            models.CheckConstraint(
                condition=models.Q(balance_after__gte=0), name="usage_ledger_balance"
            ),
            models.UniqueConstraint(
                fields=["reservation", "kind"], name="usage_one_reservation_entry_kind"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        kind="allocation",
                        delta__gte=1,
                        reservation__isnull=True,
                        allocation_reference__isnull=False,
                        actor__isnull=False,
                    )
                    | models.Q(
                        kind="consumption",
                        delta__lt=0,
                        reservation__isnull=False,
                        allocation_reference__isnull=True,
                        actor__isnull=True,
                    )
                    | models.Q(
                        kind__in=["reservation", "release", "expiration"],
                        delta=0,
                        reservation__isnull=False,
                        allocation_reference__isnull=True,
                        actor__isnull=True,
                    )
                ),
                name="usage_ledger_shape",
            ),
        ]
