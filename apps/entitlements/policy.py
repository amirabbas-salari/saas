"""Time-derived commercial state; no jobs, caches, or payment assumptions."""

from django.db import models
from django.utils import timezone


class GrantStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SCHEDULED = "scheduled", "Scheduled"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"


def grant_status(grant, *, at=None):
    at = at if at is not None else timezone.now()
    if grant.revoked_at is not None:
        return GrantStatus.REVOKED
    if at < grant.starts_at:
        return GrantStatus.SCHEDULED
    if at >= grant.ends_at:
        return GrantStatus.EXPIRED
    return GrantStatus.ACTIVE
