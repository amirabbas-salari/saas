import uuid

from django.conf import settings
from django.db import models


class Offer(models.Model):
    """Immutable monthly plan revision. Publish another code to change terms."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    amount_irr = models.PositiveBigIntegerField()
    seat_limit = models.PositiveIntegerField()
    features = models.ManyToManyField("catalog.Feature", through="OfferFeature")
    is_available = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        permissions = [("manage_billing", "Can publish billing plans and confirm manual payments")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_irr__gte=1), name="billing_positive_price"
            ),
            models.CheckConstraint(
                condition=models.Q(seat_limit__gte=1), name="billing_positive_seats"
            ),
        ]


class OfferFeature(models.Model):
    offer = models.ForeignKey(Offer, on_delete=models.PROTECT)
    feature = models.ForeignKey("catalog.Feature", on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["offer", "feature"], name="billing_offer_feature")
        ]


class Subscription(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    offer = models.ForeignKey(Offer, on_delete=models.PROTECT)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        ordering = ["starts_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "product"], name="billing_org_product"),
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")),
                name="billing_subscription_period",
            ),
        ]


class SubscriptionGrant(models.Model):
    subscription = models.ForeignKey(
        Subscription, on_delete=models.PROTECT, related_name="grant_links"
    )
    grant = models.OneToOneField("entitlements.FeatureGrant", on_delete=models.PROTECT)


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending manual payment"
        PAID = "paid", "Payment confirmed"
        CANCELLED = "cancelled", "Cancelled before payment"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    offer = models.ForeignKey(Offer, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    amount_irr = models.PositiveBigIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    subscription = models.ForeignKey(Subscription, null=True, on_delete=models.PROTECT)
    period_start = models.DateTimeField(null=True)
    period_end = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True)
    cancelled_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"], name="billing_order_key"
            ),
            models.CheckConstraint(
                condition=models.Q(amount_irr__gte=1), name="billing_order_positive_amount"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "paid", "cancelled"]),
                name="billing_valid_order_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="pending",
                        subscription__isnull=True,
                        confirmed_at__isnull=True,
                        cancelled_at__isnull=True,
                        period_start__isnull=True,
                        period_end__isnull=True,
                    )
                    | models.Q(
                        status="cancelled",
                        subscription__isnull=True,
                        confirmed_at__isnull=True,
                        cancelled_at__isnull=False,
                        period_start__isnull=True,
                        period_end__isnull=True,
                    )
                    | models.Q(
                        status="paid",
                        subscription__isnull=False,
                        confirmed_at__isnull=False,
                        cancelled_at__isnull=True,
                        period_start__isnull=False,
                        period_end__isnull=False,
                        period_end__gt=models.F("period_start"),
                    )
                ),
                name="billing_order_consistent_state",
            ),
        ]


class ManualPayment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(Order, on_delete=models.PROTECT)
    settlement_reference = models.CharField(max_length=160, unique=True)
    amount_irr = models.PositiveBigIntegerField()
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_irr__gte=1), name="billing_payment_positive_amount"
            )
        ]


class OfferPublication(models.Model):
    offer = models.ForeignKey(Offer, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    is_available = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)


class SettlementClaim(models.Model):
    """One global namespace for legacy and detached manual settlement references."""

    reference = models.CharField(max_length=160, unique=True)
    order = models.OneToOneField(Order, on_delete=models.PROTECT)


class PaymentAuthorization(models.Model):
    """Durable verified payment, independent of applying subscription/grants."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(Order, on_delete=models.PROTECT)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_credential = models.ForeignKey(
        "integrations.ServiceCredential", null=True, blank=True, on_delete=models.PROTECT
    )
    source_service_user_id = models.CharField(max_length=160, blank=True, default="")
    verified_at = models.DateTimeField(auto_now_add=True)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    previous_end = models.DateTimeField(null=True)
    proof = models.JSONField()
    applied_at = models.DateTimeField(null=True)
    applied_revision = models.PositiveBigIntegerField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(period_end__gt=models.F("period_start")),
                name="payment_authorization_positive_period",
            )
        ]


class PaymentVerifierGrant(models.Model):
    """Explicit central delegation to a mapped financial approver in one organization."""

    mapping = models.ForeignKey(
        "integrations.OrganizationServiceIdentity", on_delete=models.PROTECT
    )
    service_user = models.ForeignKey("integrations.UserServiceIdentity", on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("delegate_payment_verification", "Can delegate manual settlement verification")
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["mapping", "service_user"],
                name="billing_unique_payment_verifier",
            )
        ]


class PaymentVerifierGrantEvent(models.Model):
    grant = models.ForeignKey(PaymentVerifierGrant, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    enabled = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)


class PaymentVerificationSubmission(models.Model):
    """Immutable product-scoped request receipt; neither another payment nor subscription."""

    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    verification_id = models.UUIDField()
    order = models.ForeignKey(Order, on_delete=models.PROTECT)
    credential = models.ForeignKey("integrations.ServiceCredential", on_delete=models.PROTECT)
    verifier = models.ForeignKey(PaymentVerifierGrant, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "verification_id"],
                name="billing_verification_request_key",
            )
        ]
