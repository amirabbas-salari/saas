from rest_framework import serializers

from apps.accounts.serializers import StrictSerializer

from .models import Delivery


class InboxSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source="notification.category", read_only=True)
    source = serializers.CharField(source="notification.source", read_only=True)
    title = serializers.CharField(
        source="notification.title",
        read_only=True,
        help_text="Plain text. Render as escaped text, never HTML.",
    )
    body = serializers.CharField(
        source="notification.body",
        read_only=True,
        help_text="Plain text, optional newlines. Not HTML/Markdown or a trusted link.",
    )

    class Meta:
        model = Delivery
        fields = [
            "id",
            "category",
            "source",
            "title",
            "body",
            "created_at",
            "delivered_at",
            "read_at",
        ]
        read_only_fields = fields


class NotificationPreferencesSerializer(serializers.Serializer):
    activity_enabled = serializers.BooleanField(read_only=True)
    mandatory_categories = serializers.ListField(child=serializers.CharField(), read_only=True)
    channel = serializers.CharField(read_only=True)


class NotificationPreferenceUpdateSerializer(StrictSerializer):
    activity_enabled = serializers.BooleanField()

    def validate_activity_enabled(self, value):
        # DRF accepts 0/1 and boolean strings; the public contract deliberately does not.
        if type(self.initial_data.get("activity_enabled")) is not bool:
            raise serializers.ValidationError("A JSON boolean is required.")
        return value


class UnreadCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField(read_only=True)
