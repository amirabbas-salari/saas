from collections.abc import Mapping

from rest_framework import serializers

from .models import SecurityEvent, User


class StrictSerializer(serializers.Serializer):
    """Do not silently accept privilege fields or misspelled credential fields."""

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unexpected = set(data) - set(self.fields)
            if unexpected:
                raise serializers.ValidationError(
                    {key: ["This field is not allowed."] for key in sorted(unexpected)}
                )
        return super().to_internal_value(data)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name"]
        read_only_fields = fields


class ProfileUpdateSerializer(StrictSerializer):
    first_name = serializers.CharField(max_length=150, allow_blank=True, required=False)
    last_name = serializers.CharField(max_length=150, allow_blank=True, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one profile field.")
        return attrs


class LoginSerializer(StrictSerializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=4096, write_only=True, trim_whitespace=False)


class LoginResponseSerializer(serializers.Serializer):
    user = UserSerializer(read_only=True)
    csrf_token = serializers.CharField(read_only=True)


class CSRFSerializer(serializers.Serializer):
    csrf_token = serializers.CharField(read_only=True)


class PasswordChangeSerializer(StrictSerializer):
    current_password = serializers.CharField(
        max_length=4096, write_only=True, trim_whitespace=False
    )
    new_password = serializers.CharField(max_length=4096, write_only=True, trim_whitespace=False)
    new_password_confirm = serializers.CharField(
        max_length=4096, write_only=True, trim_whitespace=False
    )

    def validate(self, attrs):
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError({"new_password_confirm": ["Passwords do not match."]})
        return attrs


class SecurityEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = SecurityEvent
        fields = ["id", "kind", "created_at"]
        read_only_fields = fields


class OrganizationContextSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField(source="id", read_only=True)
    organization_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    role = serializers.CharField(read_only=True)
    permissions = serializers.SerializerMethodField()

    def get_permissions(self, membership) -> list[str]:
        from apps.organizations.selectors import effective_permissions

        return sorted(effective_permissions(membership))


class RegistrationSerializer(StrictSerializer):
    username = serializers.CharField(max_length=150, trim_whitespace=False)
    password = serializers.CharField(max_length=4096, write_only=True, trim_whitespace=False)
    password_confirm = serializers.CharField(
        max_length=4096, write_only=True, trim_whitespace=False
    )
