from rest_framework import serializers

from .models import FeatureGrant
from .policy import GrantStatus


class GrantSerializer(serializers.ModelSerializer):
    licensed_user_limit = serializers.IntegerField(
        source="seat_limit",
        read_only=True,
        help_text=(
            "Commercial capacity only; assigned/enforced by the product, never "
            "platform user permissions."
        ),
    )

    class Meta:
        model = FeatureGrant
        fields = ["id", "feature_id", "licensed_user_limit", "starts_at", "ends_at", "revoked_at"]
        read_only_fields = fields


class SectionFeatureSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    service_feature_id = serializers.CharField(read_only=True, allow_null=True)
    licensed = serializers.BooleanField(read_only=True)


class OrganizationSectionSerializer(serializers.Serializer):
    product_id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    licensed = serializers.BooleanField(read_only=True)
    product_authorization_required = serializers.BooleanField(read_only=True)
    features = SectionFeatureSerializer(many=True, read_only=True)


class GrantDetailSerializer(GrantSerializer):
    status = serializers.ChoiceField(choices=GrantStatus.choices, read_only=True)

    class Meta(GrantSerializer.Meta):
        fields = GrantSerializer.Meta.fields + ["status"]


class FeatureAccessSerializer(serializers.Serializer):
    feature_id = serializers.UUIDField(read_only=True)
    service_feature_id = serializers.CharField(read_only=True, allow_null=True)
    licensed = serializers.BooleanField(read_only=True)
    reason = serializers.ChoiceField(
        choices=["unlicensed", "scheduled", "active", "expired", "revoked"], read_only=True
    )
    product_authorization_required = serializers.BooleanField(read_only=True)
