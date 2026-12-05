from django.utils import timezone
from rest_framework import serializers

from .models import LedgerEntry, Reservation


class WalletSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    product_id = serializers.UUIDField(read_only=True)
    balance = serializers.IntegerField(
        read_only=True, help_text="Settled nonmonetary credits; allocations minus consumed credits."
    )
    reserved = serializers.IntegerField(read_only=True, help_text="Unexpired holds at as_of.")
    available = serializers.IntegerField(
        read_only=True, help_text="balance minus reserved at as_of."
    )
    as_of = serializers.DateTimeField(read_only=True)


class LedgerSerializer(serializers.ModelSerializer):
    class Meta:
        model = LedgerEntry
        fields = [
            "id",
            "sequence",
            "kind",
            "delta",
            "balance_after",
            "reservation_id",
            "created_at",
        ]
        read_only_fields = fields


class ReservationSerializer(serializers.ModelSerializer):
    effective_status = serializers.SerializerMethodField()

    class Meta:
        model = Reservation
        fields = [
            "id",
            "amount",
            "status",
            "effective_status",
            "consumed_amount",
            "expires_at",
            "created_at",
            "closed_at",
        ]
        read_only_fields = fields

    def get_effective_status(self, obj) -> str:
        at = self.context["as_of"]
        return "expired" if obj.status == "held" and obj.expires_at <= at else obj.status

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.context.setdefault("as_of", timezone.now())
