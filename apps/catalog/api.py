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


class ProductListView(ListAPIView):
    permission_classes = [IsAuthenticated, HasActiveOrganizationMembership]
    serializer_class = ProductSerializer
    queryset = Product.objects.prefetch_related("features").all()
