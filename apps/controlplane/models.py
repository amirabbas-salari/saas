"""Central governance, deliberately distinct from Django staff/superuser."""

import uuid

from django.conf import settings
from django.db import models


class PlatformOwnership(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="singleton_platform")]


class ServiceManager(models.Model):
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "user"], name="unique_service_manager")
        ]


class OrganizationServiceManager(models.Model):
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT)
    membership = models.ForeignKey("organizations.Membership", on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "membership"], name="unique_org_service_manager"
            )
        ]


class GovernanceEvent(models.Model):
    """Non-tenant history. No public arbitrary payload writer or edit admin."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=64)
    target_id = models.UUIDField()
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class DemoDataset(models.Model):
    """Local-only seed receipt; retry returns this manifest instead of recreating data."""

    namespace = models.SlugField(max_length=32, unique=True)
    schema_version = models.PositiveSmallIntegerField(default=1, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    manifest = models.JSONField(editable=False)
