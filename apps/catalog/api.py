from rest_framework import serializers
from rest_framework.generics import ListAPIView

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
    serializer_class = ProductSerializer
    queryset = Product.objects.prefetch_related("features").all()
