from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import IsAuthenticated

from apps.organizations.selectors import HasActiveOrganizationMembership

from . import selectors
from .serializers import FeatureSerializer, ProductSerializer


class CatalogReadMixin:
    permission_classes = [IsAuthenticated, HasActiveOrganizationMembership]

    @method_decorator(never_cache)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)


@extend_schema_view(
    get=extend_schema(
        tags=["Catalog"],
        summary="List product catalog",
        description=(
            "Requires at least one active organization membership; no staff bypass. Paginated, "
            "50 per page, ordered by code; includes nested features ordered by code. Global "
            "metadata only: does not grant product access or disclose any organization's licenses."
        ),
    ),
)
class ProductListView(CatalogReadMixin, ListAPIView):
    serializer_class = ProductSerializer

    def get_queryset(self):
        return selectors.products()


@extend_schema_view(
    get=extend_schema(
        tags=["Catalog"],
        summary="Read product metadata",
        description=(
            "Requires at least one active organization membership; no staff bypass. Includes "
            "nested features ordered by code. Unknown product returns 404. Global metadata only; "
            "use organization sections for your licensed/assigned access. No write methods."
        ),
    ),
)
class ProductDetailView(CatalogReadMixin, RetrieveAPIView):
    serializer_class = ProductSerializer
    lookup_url_kwarg = "product_id"

    def get_queryset(self):
        return selectors.products()


@extend_schema_view(
    get=extend_schema(
        tags=["Catalog"],
        summary="List product features",
        description=(
            "Requires at least one active organization membership; no staff bypass. Paginated, "
            "50 per page, ordered by code. Unknown product or invalid page returns 404; an "
            "existing product without features returns an empty page. No entitlement is created."
        ),
    ),
)
class FeatureListView(CatalogReadMixin, ListAPIView):
    serializer_class = FeatureSerializer

    def get_queryset(self):
        return selectors.features_for_product(product_id=self.kwargs["product_id"])


@extend_schema_view(
    get=extend_schema(
        tags=["Catalog"],
        summary="Read a product feature",
        description=(
            "Requires at least one active organization membership; no staff bypass. Feature "
            "must belong to the product in the URL: unknown IDs and product/feature mismatches "
            "return 404. Global metadata, not authorization to use the feature. No write methods."
        ),
    ),
)
class FeatureDetailView(CatalogReadMixin, RetrieveAPIView):
    serializer_class = FeatureSerializer
    lookup_url_kwarg = "feature_id"

    def get_queryset(self):
        return selectors.features_for_product(product_id=self.kwargs["product_id"])
