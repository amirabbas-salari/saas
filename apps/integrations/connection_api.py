"""Additive federation, immutable member exports and trusted product usage endpoints."""

from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.accounts.serializers import StrictSerializer
from apps.usage.models import Reservation
from apps.usage.serializers import ReservationSerializer
from apps.usage.services import ProductConsumer, consume_credits, release_credits, reserve_credits

from .federation import capture_members, provision_member, provision_organization, provision_user
from .models import MemberSnapshot
from .service_api import ServiceAPIView
from .service_credentials import authorized_service


class RemoteUserInput(StrictSerializer):
    service_user_id = serializers.RegexField(r"\A[a-zA-Z0-9_.:-]{1,160}\Z", trim_whitespace=False)


class RemoteUserOutput(serializers.Serializer):
    platform_user_id = serializers.UUIDField()
    service_user_id = serializers.CharField()
    product_id = serializers.UUIDField()


class RemoteOrganizationInput(StrictSerializer):
    service_organization_id = serializers.RegexField(
        r"\A[a-zA-Z0-9_.:-]{1,160}\Z", trim_whitespace=False
    )
    owner_service_user_id = serializers.RegexField(
        r"\A[a-zA-Z0-9_.:-]{1,160}\Z", trim_whitespace=False
    )
    name = serializers.CharField(max_length=160)


class RemoteOrganizationOutput(serializers.Serializer):
    platform_organization_id = serializers.UUIDField()
    service_organization_id = serializers.CharField()
    product_id = serializers.UUIDField()


class MembershipOutput(serializers.Serializer):
    membership_id = serializers.UUIDField()
    platform_user_id = serializers.UUIDField()
    is_active = serializers.BooleanField()


class EmptyInput(StrictSerializer):
    pass


class ProvisionUserView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Provision a new federated central user",
        description=(
            "provisioning.write; stable product subject is the idempotency key. "
            "Unusable password, no login or email matching. Existing subject mapping is "
            "not reassigned."
        ),
        request=RemoteUserInput,
        responses={201: RemoteUserOutput},
    )
    def post(self, request):
        with authorized_service(
            credential_id=request.auth.pk, scope="provisioning.write"
        ) as credential:
            data = RemoteUserInput(data=request.data)
            data.is_valid(raise_exception=True)
            link = provision_user(credential=credential, **data.validated_data)
            return Response(
                {
                    "platform_user_id": link.user_id,
                    "service_user_id": link.external_id,
                    "product_id": link.product_id,
                },
                status=201,
            )


class ProvisionOrganizationView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Provision a new product-linked organization",
        description=(
            "provisioning.write; only a NEW organization can be created and "
            "automatically allowlisted. Owner must already be mapped. Cannot claim "
            "existing central organizations. Exact replay is 201; changed terms "
            "conflict."
        ),
        request=RemoteOrganizationInput,
        responses={201: RemoteOrganizationOutput},
    )
    def post(self, request):
        with authorized_service(
            credential_id=request.auth.pk, scope="provisioning.write"
        ) as credential:
            data = RemoteOrganizationInput(data=request.data)
            data.is_valid(raise_exception=True)
            mapping = provision_organization(credential=credential, **data.validated_data)
            return Response(
                {
                    "platform_organization_id": mapping.organization_id,
                    "service_organization_id": mapping.external_id,
                    "product_id": mapping.product_id,
                },
                status=201,
            )


class ProvisionMembershipView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Add a mapped user as a central member",
        description=(
            "provisioning.write and explicit organization allowlist. New membership is "
            "member only, never owner/admin. Exact replay preserves role; inactive "
            "membership requires invitation, not resurrection."
        ),
        request=RemoteUserInput,
        responses={201: MembershipOutput},
    )
    def post(self, request, organization_id):
        with self.authorize(request, organization_id, "provisioning.write") as (
            credential,
            mapping,
        ):
            data = RemoteUserInput(data=request.data)
            data.is_valid(raise_exception=True)
            row = provision_member(credential=credential, mapping=mapping, **data.validated_data)
            return Response(
                {
                    "membership_id": row.pk,
                    "platform_user_id": row.user_id,
                    "is_active": row.is_active,
                },
                status=201,
            )


class SnapshotMember(serializers.Serializer):
    membership_id = serializers.UUIDField()
    platform_user_id = serializers.UUIDField()
    service_user_id = serializers.CharField(allow_null=True)
    is_active = serializers.BooleanField()


class SnapshotOutput(serializers.Serializer):
    snapshot_id = serializers.UUIDField()
    organization_version = serializers.IntegerField()
    digest = serializers.CharField()
    expires_at = serializers.DateTimeField()
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    next_offset = serializers.IntegerField(allow_null=True)
    members = SnapshotMember(many=True)


def snapshot_page(row, offset=0):
    count = len(row.rows)
    return {
        "snapshot_id": row.pk,
        "organization_version": row.version,
        "digest": row.digest,
        "expires_at": row.expires_at,
        "count": count,
        "offset": offset,
        "next_offset": offset + 250 if offset + 250 < count else None,
        "members": row.rows[offset : offset + 250],
    }


class MemberSnapshotCreateView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Capture an immutable member snapshot",
        description=(
            "memberships.read; captures active/inactive and unmapped members in one SQL "
            "statement. Max 5000 members, pages of 250, TTL 5 minutes. "
            "organization_version is informational, not an account lifecycle cursor. "
            "Full snapshot polling reconciles lost events."
        ),
        request=EmptyInput,
        responses={201: SnapshotOutput},
    )
    def post(self, request, organization_id):
        with self.authorize(request, organization_id, "memberships.read") as (credential, mapping):
            data = EmptyInput(data=request.data)
            data.is_valid(raise_exception=True)
            return Response(
                snapshot_page(capture_members(credential=credential, mapping=mapping)), status=201
            )


class MemberSnapshotPageView(ServiceAPIView):
    allowed_query_params = frozenset({"offset"})

    @extend_schema(
        tags=["Service integration"],
        summary="Read a page of an immutable member snapshot",
        description=(
            "memberships.read; same product and allowed organization required. Expired "
            "snapshot is 404. Offset must be a nonnegative multiple of 250. Digest "
            "covers the COMPLETE captured member array, not this page."
        ),
        parameters=[OpenApiParameter("offset", int, description="Page offset, multiple of 250.")],
        responses=SnapshotOutput,
    )
    def get(self, request, organization_id, snapshot_id):
        with self.authorize(request, organization_id, "memberships.read") as (_, mapping):
            row = get_object_or_404(
                MemberSnapshot, pk=snapshot_id, mapping=mapping, expires_at__gt=timezone.now()
            )
            raw = request.query_params.get("offset", "0")
            if not raw.isascii() or not raw.isdecimal() or len(raw) > 5:
                raise serializers.ValidationError("Invalid offset.")
            offset = int(raw)
            if offset % 250 or (offset and offset >= len(row.rows)):
                raise serializers.ValidationError("Invalid offset.")
            return Response(snapshot_page(row, offset))


class ReserveInput(StrictSerializer):
    amount = serializers.IntegerField(min_value=1, max_value=9223372036854775807)
    idempotency_key = serializers.UUIDField()
    expires_at = serializers.DateTimeField()

    def validate(self, attrs):
        if type(self.initial_data.get("amount")) is not int:
            raise serializers.ValidationError("amount must be an integer JSON value.")
        return attrs


class ConsumeInput(StrictSerializer):
    amount = serializers.IntegerField(min_value=1, max_value=9223372036854775807)

    def validate(self, attrs):
        if type(self.initial_data.get("amount")) is not int:
            raise serializers.ValidationError("amount must be an integer JSON value.")
        return attrs


class UsageReserveView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Reserve product credit idempotently",
        description=(
            "usage.write; existing wallet required. Stable key, amount and deadline on "
            "retries. Does not authorize product work; caller must enforce local "
            "permissions and entitlement. No credit allocation."
        ),
        request=ReserveInput,
        responses={201: ReservationSerializer},
    )
    def post(self, request, organization_id):
        with self.authorize(request, organization_id, "usage.write") as (credential, _):
            data = ReserveInput(data=request.data)
            data.is_valid(raise_exception=True)
            row = reserve_credits(
                consumer=ProductConsumer(credential.product_id),
                organization_id=organization_id,
                **data.validated_data,
            )
            return Response(ReservationSerializer(row).data, status=201)


class UsageReservationView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Recover a reservation's current state",
        description=(
            "usage.write; reservation must belong to the credential product and allowed "
            "organization. Reports effective expiry. Use to recover uncertain network "
            "results."
        ),
        responses=ReservationSerializer,
    )
    def get(self, request, organization_id, reservation_id):
        with self.authorize(request, organization_id, "usage.write") as (credential, _):
            row = get_object_or_404(
                Reservation,
                pk=reservation_id,
                wallet__organization_id=organization_id,
                wallet__product_id=credential.product_id,
            )
            return Response(ReservationSerializer(row).data)


class UsageConsumeView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Consume a reservation once",
        description=(
            "usage.write; one final amount up to held amount. Exact retry is "
            "idempotent. Expired or closed reservation conflicts. Partial final "
            "consumption releases all remaining hold."
        ),
        request=ConsumeInput,
        responses=ReservationSerializer,
    )
    def post(self, request, organization_id, reservation_id):
        with self.authorize(request, organization_id, "usage.write") as (credential, _):
            data = ConsumeInput(data=request.data)
            data.is_valid(raise_exception=True)
            row = consume_credits(
                consumer=ProductConsumer(credential.product_id),
                organization_id=organization_id,
                reservation_id=reservation_id,
                **data.validated_data,
            )
            return Response(ReservationSerializer(row).data)


class UsageReleaseView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Release a product reservation",
        description=(
            "usage.write; idempotent for released/expired holds. Cannot refund consumed "
            "credits. No body fields accepted."
        ),
        request=EmptyInput,
        responses=ReservationSerializer,
    )
    def post(self, request, organization_id, reservation_id):
        with self.authorize(request, organization_id, "usage.write") as (credential, _):
            data = EmptyInput(data=request.data)
            data.is_valid(raise_exception=True)
            row = release_credits(
                consumer=ProductConsumer(credential.product_id),
                organization_id=organization_id,
                reservation_id=reservation_id,
            )
            return Response(ReservationSerializer(row).data)
