from rest_framework import serializers

from .models import Feature, Product


class FeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feature
        fields = ["id", "code", "name", "description", "service_feature_id"]
        read_only_fields = fields


class ProductSerializer(serializers.ModelSerializer):
    features = FeatureSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = ["id", "code", "name", "features"]
        read_only_fields = fields
