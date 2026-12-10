from rest_framework import serializers

from apps.accounts.serializers import StrictSerializer

from .models import Offer, Order, Subscription


class OfferSerializer(serializers.ModelSerializer):
    licensed_user_limit = serializers.IntegerField(
        source="seat_limit",
        read_only=True,
        help_text="Commercial capacity enforced inside product; not a platform user permission.",
    )
    feature_ids = serializers.PrimaryKeyRelatedField(source="features", many=True, read_only=True)
    currency = serializers.SerializerMethodField()
    interval = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = [
            "id",
            "code",
            "name",
            "product_id",
            "amount_irr",
            "currency",
            "interval",
            "licensed_user_limit",
            "feature_ids",
        ]
        read_only_fields = fields

    def get_currency(self, obj) -> str:
        return "IRR"

    def get_interval(self, obj) -> str:
        return "calendar_month_utc"


class OrderCreateSerializer(StrictSerializer):
    offer_id = serializers.UUIDField()
    idempotency_key = serializers.UUIDField(
        help_text="Client-generated UUID. Reuse for retries of the SAME offer."
    )


class OrderSerializer(serializers.ModelSerializer):
    offer = OfferSerializer(read_only=True)
    currency = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "offer",
            "amount_irr",
            "currency",
            "status",
            "subscription_id",
            "period_start",
            "period_end",
            "created_at",
            "confirmed_at",
            "cancelled_at",
        ]
        read_only_fields = fields

    def get_currency(self, obj) -> str:
        return "IRR"


class SubscriptionSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = ["id", "product_id", "offer_id", "starts_at", "ends_at", "status"]
        read_only_fields = fields

    def get_status(self, obj) -> str:
        from django.utils import timezone

        if obj.has_revoked:
            return "revoked"
        return "active" if obj.ends_at > timezone.now() else "expired"
