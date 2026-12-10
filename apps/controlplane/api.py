from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.onboarding_limits import charge_attempt
from apps.accounts.serializers import StrictSerializer
from apps.catalog.models import Product

from . import services
from .models import OrganizationServiceManager, ServiceManager


class TransferSerializer(StrictSerializer):
    user_id = serializers.UUIDField()
    current_password = serializers.CharField(
        write_only=True, trim_whitespace=False, max_length=4096
    )


class OrgTransferSerializer(StrictSerializer):
    membership_id = serializers.UUIDField()
    current_password = serializers.CharField(
        write_only=True, trim_whitespace=False, max_length=4096
    )


class ManagerSerializer(StrictSerializer):
    user_id = serializers.UUIDField()
    enabled = serializers.BooleanField()

    def validate_enabled(self, value):
        if type(self.initial_data.get("enabled")) is not bool:
            raise serializers.ValidationError("A JSON boolean is required.")
        return value


@method_decorator(never_cache, name="dispatch")
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(sensitive_post_parameters("current_password"), name="dispatch")
class PlatformTransferView(APIView):
    @extend_schema(
        tags=["Governance"],
        summary="Transfer central platform ownership",
        request=TransferSerializer,
        responses={204: None},
        description=(
            "Current platform owner and current password required. Target must be "
            "active. Does not grant Django staff/superuser. Outgoing owner's "
            "delegated global manager roles are removed."
        ),
    )
    @sensitive_variables()
    def post(self, request):
        services.require_platform_owner(request.user)
        charge_attempt(request=request, operation="governance")
        data = TransferSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.transfer_platform(actor=request.user, **data.validated_data)
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(sensitive_post_parameters("current_password"), name="dispatch")
class OrganizationTransferView(APIView):
    @extend_schema(
        tags=["Governance"],
        summary="Transfer organization ownership",
        request=OrgTransferSerializer,
        responses={204: None},
        description=(
            "Current organization owner and password required. Target must be an "
            "active member of this organization. Demotes caller to member; clears "
            "both permission overrides and caller's organization service-manager "
            "assignments. Other existing owners are preserved."
        ),
    )
    @sensitive_variables()
    def post(self, request, organization_id):
        services.require_org_owner(request.user, organization_id)
        charge_attempt(request=request, operation="governance")
        data = OrgTransferSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.transfer_organization(
            actor=request.user, organization_id=organization_id, **data.validated_data
        )
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class ServiceManagerView(ListAPIView):
    class AssignmentSerializer(serializers.Serializer):
        product_id = serializers.UUIDField()
        user_id = serializers.UUIDField()

    serializer_class = AssignmentSerializer

    @extend_schema(
        tags=["Governance"],
        summary="List scoped service-manager assignments",
        description=(
            "Platform owner or the URL organization owner only. Paginated, "
            "including inactive assignments so owners can revoke them. No staff bypass."
        ),
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        org_id = self.kwargs.get("organization_id")
        product_id = self.kwargs["product_id"]
        if org_id is None:
            services.require_platform_owner(self.request.user)
        else:
            services.require_org_owner(self.request.user, org_id)
        get_object_or_404(Product, pk=product_id)
        if org_id is None:
            return (
                ServiceManager.objects.filter(product_id=product_id)
                .order_by("user_id")
                .values("product_id", "user_id")
            )
        return (
            OrganizationServiceManager.objects.filter(
                product_id=product_id, membership__organization_id=org_id
            )
            .order_by("membership__user_id")
            .values("product_id", user_id=F("membership__user_id"))
        )

    @extend_schema(
        tags=["Governance"],
        summary="Assign or remove a scoped service manager",
        request=ManagerSerializer,
        responses={204: None},
        description=(
            "Platform owner assigns/removes global service managers; organization "
            "owner assigns/removes organization-scoped service managers. No grant of "
            "internal product permissions or purchasing rights."
        ),
    )
    def put(self, request, product_id, organization_id=None):
        data = ManagerSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_service_manager(
            actor=request.user,
            product_id=product_id,
            organization_id=organization_id,
            **data.validated_data,
        )
        return Response(status=204)
