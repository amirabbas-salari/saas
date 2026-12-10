import uuid

from django.conf import settings
from django.db import models


class FeatureGrant(models.Model):
    """Organization commercial right; capacity is enforced by product, NOT user permissions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    feature = models.ForeignKey("catalog.Feature", on_delete=models.PROTECT)
    provision_reference = models.CharField(max_length=160, unique=True)
    # Legacy DB/internal name retained for safe migration; HTTP: licensed_user_limit.
    seat_limit = models.PositiveIntegerField()
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["starts_at", "id"]
        permissions = [("manage_entitlements", "Can provision and revoke central entitlements")]
        constraints = [
            models.UniqueConstraint(fields=["organization", "feature"], name="unique_org_feature"),
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")), name="grant_positive_period"
            ),
            models.CheckConstraint(condition=models.Q(seat_limit__gte=1), name="grant_has_seats"),
        ]


class SeatAssignment(models.Model):
    """Frozen legacy records, retained for history; no active assignment writer or API."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grant = models.ForeignKey(FeatureGrant, on_delete=models.PROTECT, related_name="assignments")
    # Tenant is derived ONLY from grant; no second, potentially conflicting org FK.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["grant", "user"], name="unique_grant_user")]
