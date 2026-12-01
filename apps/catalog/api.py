from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated

from apps.organizations.selectors import HasActiveOrganizationMembership

from .models import Feature, Product


class FeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feature
        fields = ["id", "code", "name"]
        read_only_fields = fields


class ProductSerializer(serializers.ModelSerializer):
    features = FeatureSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = ["id", "code", "name", "features"]
        read_only_fields = fields


@extend_schema_view(
    get=extend_schema(
        tags=["Catalog"],
        summary="List product catalog",
        description=(
            "Requires at least one active organization membership. Paginated, 50 "
            "per page; includes nested feature metadata. Does not grant product "
            "access."
        ),
    ),
)
class ProductListView(ListAPIView):
    permission_classes = [IsAuthenticated, HasActiveOrganizationMembership]
    serializer_class = ProductSerializer
    queryset = Product.objects.prefetch_related("features").all()
