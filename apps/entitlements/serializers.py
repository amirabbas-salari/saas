from rest_framework import serializers

from .models import FeatureGrant, SeatAssignment
from .policy import GrantStatus


class GrantSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeatureGrant
        fields = ["id", "feature_id", "seat_limit", "starts_at", "ends_at", "revoked_at"]
        read_only_fields = fields


class SeatSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeatAssignment
        fields = ["id", "grant_id", "user_id", "created_at"]
        read_only_fields = fields


class SectionFeatureSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    licensed = serializers.BooleanField(read_only=True)
    assigned = serializers.BooleanField(read_only=True)
    can_access = serializers.BooleanField(read_only=True)


class OrganizationSectionSerializer(serializers.Serializer):
    product_id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    can_access = serializers.BooleanField(read_only=True)
    features = SectionFeatureSerializer(many=True, read_only=True)


class GrantDetailSerializer(GrantSerializer):
    status = serializers.ChoiceField(choices=GrantStatus.choices, read_only=True)
    seats_used = serializers.IntegerField(min_value=0, read_only=True)
    seats_available = serializers.IntegerField(min_value=0, read_only=True)

    class Meta(GrantSerializer.Meta):
        fields = GrantSerializer.Meta.fields + ["status", "seats_used", "seats_available"]
        read_only_fields = fields


class FeatureAccessSerializer(serializers.Serializer):
    feature_id = serializers.UUIDField(read_only=True)
    licensed = serializers.BooleanField(read_only=True)
    assigned = serializers.BooleanField(read_only=True)
    can_access = serializers.BooleanField(read_only=True)
    reason = serializers.ChoiceField(
        choices=["unlicensed", "scheduled", "expired", "revoked", "seat_required", "allowed"],
        read_only=True,
    )
