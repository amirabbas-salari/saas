"""Global catalog metadata only; these queries never imply a commercial access grant."""

from django.db.models import Prefetch
from django.shortcuts import get_object_or_404

from .models import Feature, Product


def products():
    return Product.objects.order_by("code").prefetch_related(
        Prefetch("features", queryset=Feature.objects.order_by("code"))
    )


def features_for_product(*, product_id):
    # Distinguish an existing product with no features (200 empty page) from an unknown one (404).
    product = get_object_or_404(Product, pk=product_id)
    return Feature.objects.filter(product=product).order_by("code")
