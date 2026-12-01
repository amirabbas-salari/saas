import uuid

from django.db import models


class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]


class Feature(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="features")
    code = models.SlugField()
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["product__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["product", "code"], name="unique_product_feature")
        ]
