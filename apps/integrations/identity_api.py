from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView

from apps.organizations.selectors import membership_for

from .models import OrganizationServiceIdentity, ProductEntitlementSync, UserServiceIdentity


class UserServiceIdentitySerializer(serializers.ModelSerializer):
    platform_user_id = serializers.UUIDField(source="user_id", read_only=True)
    service_user_id = serializers.CharField(source="external_id", read_only=True)

    class Meta:
        model = UserServiceIdentity
        fields = ["id", "product_id", "platform_user_id", "service_user_id", "created_at"]
        read_only_fields = fields


class OrganizationServiceIdentitySerializer(serializers.ModelSerializer):
    platform_organization_id = serializers.UUIDField(source="organization_id", read_only=True)
    service_organization_id = serializers.CharField(source="external_id", read_only=True)

    class Meta:
        model = OrganizationServiceIdentity
        fields = [
            "id",
            "product_id",
            "platform_organization_id",
            "service_organization_id",
            "created_at",
        ]
        read_only_fields = fields


@extend_schema_view(
    get=extend_schema(
        tags=["Service identities"],
        summary="List my service identity mappings",
        description=(
            "Current user's mappings only; no membership required, no other-user lookup. "
            "Paginated 50 per page. A mapping is not authentication, subscription or "
            "proof of remote "
            "account existence. No self-binding or write API. Staff cannot read other users here."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class UserServiceIdentityListView(ListAPIView):
    serializer_class = UserServiceIdentitySerializer

    def get_queryset(self):
        return UserServiceIdentity.objects.filter(user=self.request.user)


@extend_schema_view(
    get=extend_schema(
        tags=["Service identities"],
        summary="List organization service mappings",
        description=(
            "Active owner only, no staff bypass. Paginated 50 per page. Central-side recorded "
            "mapping, not proof of remote synchronization. No write/rebind/unlink API. "
            "User mappings "
            "are global per product, while tenant organization mapping is separate."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class OrganizationServiceIdentityListView(ListAPIView):
    serializer_class = OrganizationServiceIdentitySerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership = membership_for(user=self.request.user, organization_id=org_id)
        if membership.role != "owner":
            raise PermissionDenied("Organization owner required.")
        return OrganizationServiceIdentity.objects.filter(organization_id=org_id)


class ProductEntitlementSyncSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = ProductEntitlementSync
        fields = [
            "id",
            "product_id",
            "revision",
            "applied_revision",
            "status",
            "acknowledged_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(
        serializers.ChoiceField(choices=["blocked_mapping", "pending", "acknowledged"])
    )
    def get_status(self, obj) -> str:
        # This is adapter acknowledgement, never a per-user authorization assertion.
        if not obj.has_org_mapping or obj.has_unmapped_features:
            return "blocked_mapping"
        return (
            "acknowledged"
            if obj.revision > 0 and obj.revision == obj.applied_revision
            else "pending"
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Service identities"],
        summary="List commercial entitlement sync revisions",
        description=(
            "Owner-only, no staff bypass; paginated 50 per page. blocked_mapping if "
            "organization/feature mapping is missing; otherwise pending until a "
            "trusted product adapter acknowledges the exact exported revision after"
            " its DB commit. No HiFlow transport is installed. Broker confirms do "
            "not mean applied. No browser write/ack; scoped backend endpoints are separate."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class ProductEntitlementSyncListView(ListAPIView):
    serializer_class = ProductEntitlementSyncSerializer

    def get_queryset(self):
        from .entitlement_sync import states_for

        return states_for(user=self.request.user, organization_id=self.kwargs["organization_id"])
