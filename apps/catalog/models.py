import uuid

from django.conf import settings
from django.db import models


class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]
        permissions = [("manage_catalog", "Can synchronize the central product catalog")]


class Feature(models.Model):
    """Commercial projection of an existing service feature, never its permission definition."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="features")
    code = models.SlugField()
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="", max_length=4000)
    service_feature_id = models.CharField(max_length=160, null=True, blank=True)

    class Meta:
        ordering = ["product__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["product", "code"], name="unique_product_feature"),
            models.UniqueConstraint(
                fields=["product", "service_feature_id"], name="unique_product_service_feature"
            ),
            models.CheckConstraint(
                condition=~models.Q(service_feature_id=""), name="service_feature_id_not_empty"
            ),
        ]


class CatalogChange(models.Model):
    """Central metadata history; deliberately not attached to an arbitrary organization.

    Written only by the catalog service in the same transaction as metadata changes.
    Not registered in admin; no update/delete API. This is not tamper-proof storage.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    changes = models.JSONField()

    class Meta:
        ordering = ["created_at", "id"]
