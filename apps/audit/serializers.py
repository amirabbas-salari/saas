from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.serializers import StrictSerializer

from .models import AuditEntry
from .policy import public_metadata


class AuditSerializer(serializers.ModelSerializer):
    metadata = serializers.SerializerMethodField(
        help_text="Action-specific safe metadata; invalid/unknown legacy fields are omitted."
    )

    class Meta:
        model = AuditEntry
        fields = ["id", "actor_id", "action", "target_id", "metadata", "created_at"]
        read_only_fields = fields

    @extend_schema_field(serializers.DictField())
    def get_metadata(self, obj):
        return public_metadata(action=obj.action, payload=obj.metadata)


class AwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value) if isinstance(value, str) else None
        except (ValueError, OverflowError):
            parsed = None
        if parsed is None or timezone.is_naive(parsed):
            raise serializers.ValidationError(
                "Use an ISO-8601 timestamp with an explicit UTC offset."
            )
        return super().to_internal_value(value)


class StrictBooleanField(serializers.BooleanField):
    def to_internal_value(self, value):
        if not isinstance(value, str) or value not in {"true", "false"}:
            raise serializers.ValidationError("Use true or false.")
        return value == "true"


class AuditFilterSerializer(StrictSerializer):
    action = serializers.RegexField(
        r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\Z",
        max_length=100,
        trim_whitespace=False,
        required=False,
        help_text="Exact case-sensitive action code. Valid unknown codes return no rows.",
    )
    actor_id = serializers.UUIDField(
        required=False, help_text="Exact actor UUID; no account lookup."
    )
    target_id = serializers.UUIDField(
        required=False, help_text="Exact target UUID; not a resource lookup."
    )
    system_only = StrictBooleanField(
        required=False,
        help_text="true: actor is null; false: actor is not null. Only true/false accepted.",
    )
    created_after = AwareDateTimeField(
        required=False,
        help_text="Inclusive lower bound, ISO-8601 with timezone offset.",
    )
    created_before = AwareDateTimeField(
        required=False,
        help_text="Exclusive upper bound, ISO-8601 with timezone offset.",
    )

    def validate(self, attrs):
        if attrs.get("system_only") and "actor_id" in attrs:
            raise serializers.ValidationError("system_only=true cannot be combined with actor_id.")
        if (
            "created_after" in attrs
            and "created_before" in attrs
            and attrs["created_after"] >= attrs["created_before"]
        ):
            raise serializers.ValidationError("created_after must be earlier than created_before.")
        return attrs


def parse_filters(query_params):
    # Reject duplicates (including page) instead of applying an arbitrary first/last value.
    duplicates = {
        key: ["Provide this parameter once."]
        for key in query_params
        if len(query_params.getlist(key)) != 1
    }
    if duplicates:
        raise serializers.ValidationError(duplicates)
    serializer = AuditFilterSerializer(
        data={key: value for key, value in query_params.items() if key != "page"}
    )
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data
