"""Authenticated network adapters for existing mappings and commercial snapshots only."""

from django.db.models import Subquery
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.serializers import StrictSerializer
from apps.organizations.models import Membership

from .entitlement_sync import acknowledge_product_entitlements, export_product_entitlements
from .models import UserServiceIdentity
from .service_authentication import ServiceCredentialAuthentication, ServiceCredentialPermission
from .service_credentials import authorized_service_organization


class ServiceOrganizationIdentitySerializer(serializers.Serializer):
    product_id = serializers.UUIDField(read_only=True)
    platform_organization_id = serializers.UUIDField(read_only=True)
    service_organization_id = serializers.CharField(read_only=True)


class ServiceUserIdentitySerializer(ServiceOrganizationIdentitySerializer):
    platform_user_id = serializers.UUIDField(read_only=True)
    service_user_id = serializers.CharField(read_only=True)


class EntitlementSnapshotFeatureSerializer(serializers.Serializer):
    platform_feature_id = serializers.UUIDField(read_only=True)
    service_feature_id = serializers.CharField(read_only=True)
    starts_at = serializers.DateTimeField(read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)
    revoked = serializers.BooleanField(read_only=True)
    licensed_user_limit = serializers.IntegerField(read_only=True)


class EntitlementSnapshotSerializer(ServiceOrganizationIdentitySerializer):
    schema_version = serializers.IntegerField(read_only=True)
    revision = serializers.IntegerField(read_only=True)
    mode = serializers.ChoiceField(choices=["replace"], read_only=True)
    features = EntitlementSnapshotFeatureSerializer(many=True, read_only=True)


class EntitlementExportSerializer(serializers.Serializer):
    snapshot = EntitlementSnapshotSerializer(read_only=True)
    digest = serializers.CharField(read_only=True)


class EntitlementAckSerializer(StrictSerializer):
    revision = serializers.IntegerField(min_value=1, max_value=9223372036854775807)
    digest = serializers.RegexField(
        r"\A[0-9a-f]{64}\Z", trim_whitespace=False, min_length=64, max_length=64
    )

    def to_internal_value(self, data):
        # DRF IntegerField coerces strings and booleans; this wire contract must not.
        if isinstance(data, dict) and type(data.get("revision")) is not int:
            raise serializers.ValidationError({"revision": "An integer is required."})
        if isinstance(data, dict) and not isinstance(data.get("digest"), str):
            raise serializers.ValidationError({"digest": "A digest string is required."})
        return super().to_internal_value(data)


@method_decorator(never_cache, name="dispatch")
class ServiceAPIView(APIView):
    authentication_classes = [ServiceCredentialAuthentication]
    permission_classes = [ServiceCredentialPermission]
    service_only = True
    allowed_query_params = frozenset()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if set(request.query_params) - self.allowed_query_params or any(
            len(request.query_params.getlist(key)) != 1 for key in request.query_params
        ):
            raise serializers.ValidationError("Unsupported or repeated query parameter.")

    def authorize(self, request, organization_id, scope):
        return authorized_service_organization(
            credential_id=request.auth.pk, organization_id=organization_id, scope=scope
        )


class ServiceOrganizationIdentityView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Resolve an authorized organization's existing product mapping",
        description=(
            "Backend credential with identities.read; explicit organization allowlist. "
            "No provisioning, binding, remote verification, user impersonation or SSO. "
            "Product is derived from the credential. Query parameters are rejected."
        ),
        responses=ServiceOrganizationIdentitySerializer,
    )
    def get(self, request, organization_id):
        with self.authorize(request, organization_id, "identities.read") as (credential, mapping):
            return Response(
                {
                    "product_id": str(credential.product_id),
                    "platform_organization_id": str(mapping.organization_id),
                    "service_organization_id": mapping.external_id,
                }
            )


class ServiceUserIdentityView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Resolve a mapped active member within an authorized organization",
        description=(
            "Backend credential with identities.read. User must be active, mapped to this "
            "product and an active member of the allowed organization. No global lookup, "
            "email matching, provisioning or product permission assertion."
        ),
        responses=ServiceUserIdentitySerializer,
    )
    def get(self, request, organization_id, user_id):
        with self.authorize(request, organization_id, "identities.read") as (credential, mapping):
            users = Membership.objects.filter(
                organization_id=organization_id, is_active=True, user__is_active=True
            ).values("user_id")
            identity = get_object_or_404(
                UserServiceIdentity,
                user_id=user_id,
                product_id=credential.product_id,
                user_id__in=Subquery(users),
            )
            return Response(
                {
                    "product_id": str(credential.product_id),
                    "platform_organization_id": str(mapping.organization_id),
                    "service_organization_id": mapping.external_id,
                    "platform_user_id": str(identity.user_id),
                    "service_user_id": identity.external_id,
                }
            )


class ServiceEntitlementView(ServiceAPIView):
    schema_errors = {"get": {409: "service_mapping_required: every grant needs a real feature ID."}}

    @extend_schema(
        tags=["Service integration"],
        summary="Export the current full commercial entitlement snapshot",
        description=(
            "Backend credential with entitlements.read. Full replace snapshot and canonical "
            "SHA-256 digest, including future, expired and revoked grants. No user permissions. "
            "Product comes only from credential. Records exported revision, NOT applied state. "
            "Missing sync state is 404; no synthetic revision or remote IDs are created."
        ),
        responses=EntitlementExportSerializer,
    )
    def get(self, request, organization_id):
        with self.authorize(request, organization_id, "entitlements.read") as (credential, mapping):
            # Return exact canonical timestamp strings: reserializing datetimes could change hash.
            return Response(
                export_product_entitlements(
                    organization_id=organization_id, product_id=credential.product_id
                )
            )


class ServiceEntitlementAckView(ServiceAPIView):
    schema_errors = {"post": {409: "stale_sync_ack: fetch/reconcile the latest snapshot."}}

    @extend_schema(
        tags=["Service integration"],
        summary="Acknowledge the exact current exported entitlement after product commit",
        description=(
            "Backend credential with entitlements.ack. Send revision and digest only, after "
            "durably applying the snapshot to product DB. Exact replay is 204; older, newer or "
            "mismatched acknowledgements conflict. This trusts the authenticated product's "
            "commit assertion; the platform cannot inspect the remote DB. Cookie auth is not "
            "accepted and this method alone is centrally CSRF-exempt."
        ),
        request=EntitlementAckSerializer,
        responses={204: None},
    )
    def post(self, request, organization_id):
        with self.authorize(request, organization_id, "entitlements.ack") as (credential, mapping):
            serializer = EntitlementAckSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            acknowledge_product_entitlements(
                organization_id=organization_id,
                product_id=credential.product_id,
                **serializer.validated_data,
            )
            return Response(status=204)
