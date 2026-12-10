from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, status
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.serializers import StrictSerializer

from .models import Membership, Organization
from .policy import ROLE_PERMISSIONS, PlatformPermission
from .selectors import effective_permissions, membership_for, organizations_for
from .services import change_membership, set_membership_access


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "created_at"]
        read_only_fields = ["id", "created_at"]


class OrganizationCreateSerializer(StrictSerializer):
    name = serializers.CharField(max_length=160)
    idempotency_key = serializers.UUIDField()


@extend_schema_view(
    get=extend_schema(
        tags=["Organizations"],
        summary="List your organizations",
        description=(
            "Only your active memberships; paginated, 50 per page. Create your own "
            "organization with POST."
        ),
    ),
)
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class OrganizationListView(ListAPIView):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        return organizations_for(self.request.user)

    schema_errors = {
        "post": {
            409: "organization_key_conflict",
            429: "Organization creation attempt budget exhausted.",
        }
    }

    @extend_schema(
        tags=["Organizations"],
        summary="Create my organization",
        description=(
            "Authenticated active user, no prior membership required. Server makes caller "
            "the owner; owner_id/role are not accepted. Required UUID idempotency_key is scoped "
            "to caller; exact retries return same tenant, changed name conflicts. No subscription "
            "or seats created. Rate-limited per user, CSRF required. 201 also for "
            "successful replay."
        ),
        request=OrganizationCreateSerializer,
        responses={201: OrganizationSerializer},
    )
    def post(self, request):
        from apps.accounts.onboarding_limits import charge_attempt

        from .services import create_own_organization

        charge_attempt(request=request, operation="organization")
        serializer = OrganizationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organization = create_own_organization(actor=request.user, **serializer.validated_data)
        return Response(OrganizationSerializer(organization).data, status=201)


@extend_schema_view(
    get=extend_schema(
        tags=["Organizations"],
        summary="Read an organization",
        description=(
            "Requires active membership in this organization; out-of-scope and "
            "unknown IDs return 404."
        ),
    ),
)
class OrganizationDetailView(RetrieveAPIView):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        return organizations_for(self.request.user)


class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ["id", "user_id", "role", "is_active", "created_at"]
        read_only_fields = fields


@extend_schema_view(
    get=extend_schema(
        tags=["Memberships"],
        summary="List organization memberships",
        description=(
            "Requires members.view in this organization. Includes inactive "
            "memberships; paginated, 50 per page."
        ),
    ),
)
class MembershipListView(ListAPIView):
    serializer_class = MembershipSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(
            user=self.request.user,
            organization_id=org_id,
            permission=PlatformPermission.MEMBERS_VIEW,
        )
        return Membership.objects.filter(organization_id=org_id)


class MembershipUpdateSerializer(StrictSerializer):
    role = serializers.ChoiceField(choices=Membership.Role.choices)
    is_active = serializers.BooleanField()


@extend_schema_view(
    patch=extend_schema(
        tags=["Memberships"],
        summary="Change a membership role and active state",
        description=(
            "Requires members.manage; role changes additionally require "
            "access.manage. BOTH role and is_active are required. Delegation, self-"
            "change and last-owner guards apply. Reactivation requires a fresh "
            "invitation, not PATCH."
        ),
    ),
)
class MembershipDetailView(APIView):
    schema_errors = {
        "patch": {
            409: (
                "last_owner or invitation_required: the organization must retain an "
                "owner; inactive members must accept a new invitation."
            )
        }
    }

    @extend_schema(request=MembershipUpdateSerializer, responses=MembershipSerializer)
    def patch(self, request, organization_id, membership_id):
        # Both fields are required to make role/state changes explicit.
        serializer = MembershipUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = change_membership(
            actor=request.user,
            organization_id=organization_id,
            membership_id=membership_id,
            **serializer.validated_data,
        )
        return Response(MembershipSerializer(membership).data, status=status.HTTP_200_OK)


class InvitationRequestSerializer(StrictSerializer):
    user_id = serializers.UUIDField()


class InvitationCreatedSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    token = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)


@extend_schema_view(
    post=extend_schema(
        tags=["Memberships"],
        summary="Invite an existing central user",
        description=(
            "Requires members.invite. User must exist and be active. Returns a one-"
            "time secret token with seven-day expiry; replaces pending invitations."
            " No email is sent; no seats are allocated. Do not log the token."
        ),
    ),
)
class InvitationCreateView(APIView):
    schema_errors = {"post": {409: "already_member: user is already an active member."}}

    @extend_schema(
        request=InvitationRequestSerializer, responses={201: InvitationCreatedSerializer}
    )
    def post(self, request, organization_id):
        from .services import invite_existing_user

        serializer = InvitationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invitation, token = invite_existing_user(
            actor=request.user,
            organization_id=organization_id,
            user_id=serializer.validated_data["user_id"],
        )
        response = Response(
            {"id": invitation.id, "token": token, "expires_at": invitation.expires_at},
            status=201,
        )
        response["Cache-Control"] = "no-store"
        return response


class InvitationAcceptSerializer(StrictSerializer):
    token = serializers.CharField(min_length=32, max_length=128, trim_whitespace=False)


@extend_schema_view(
    post=extend_schema(
        tags=["Memberships"],
        summary="Accept your invitation",
        description=(
            "Authenticated target user only; no existing membership required. Send "
            "the secret in the JSON body, never a query string. Invalid, expired, "
            "used, revoked or another user's tokens return 404. Accepting restores "
            "the member role and clears previous overrides. No seats are allocated."
        ),
    ),
)
class InvitationAcceptView(APIView):
    schema_errors = {
        "post": {
            404: (
                "Invitation unknown, outside your identity, expired, revoked or already accepted."
            ),
            409: "already_member: user is already active in the organization.",
        }
    }

    @extend_schema(request=InvitationAcceptSerializer, responses=MembershipSerializer)
    def post(self, request):
        from .services import accept_invitation

        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = accept_invitation(actor=request.user, token=serializer.validated_data["token"])
        return Response(MembershipSerializer(membership).data)


class MembershipAccessSerializer(StrictSerializer):
    role = serializers.ChoiceField(choices=Membership.Role.choices)
    overrides = serializers.DictField(child=serializers.BooleanField())


class MembershipAccessResponseSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField(read_only=True)
    role = serializers.CharField(read_only=True)
    overrides = serializers.DictField(child=serializers.BooleanField(), read_only=True)
    effective_permissions = serializers.ListField(child=serializers.CharField(), read_only=True)


def access_snapshot(membership):
    return {
        "membership_id": membership.id,
        "role": membership.role,
        "overrides": {item.code: item.is_allowed for item in membership.permission_overrides.all()},
        "effective_permissions": sorted(effective_permissions(membership)),
    }


@extend_schema_view(
    get=extend_schema(
        tags=["Memberships"],
        summary="Read membership access",
        description=(
            "Requires access.manage in this organization. Returns role, explicit "
            "overrides and effective platform permissions."
        ),
    ),
    put=extend_schema(
        tags=["Memberships"],
        summary="Replace membership access",
        description=(
            "Requires access.manage and delegation authority. Replaces the COMPLETE"
            " role/overrides snapshot, not a merge. Unknown permission codes and "
            "owner overrides are rejected. Self-change, escalation and last-owner "
            "guards apply. Product seats remain independent."
        ),
    ),
)
class MembershipAccessView(APIView):
    schema_errors = {
        "put": {
            409: (
                "inactive_member or last_owner: access requires an active member and "
                "must preserve an owner."
            )
        }
    }

    @extend_schema(responses=MembershipAccessResponseSerializer)
    def get(self, request, organization_id, membership_id):
        from django.shortcuts import get_object_or_404

        membership_for(
            user=request.user,
            organization_id=organization_id,
            permission=PlatformPermission.ACCESS_MANAGE,
        )
        target = get_object_or_404(
            Membership.objects.select_related("user"),
            pk=membership_id,
            organization_id=organization_id,
        )
        response = Response(access_snapshot(target))
        response["Cache-Control"] = "no-store"
        return response

    @extend_schema(request=MembershipAccessSerializer, responses=MembershipAccessResponseSerializer)
    def put(self, request, organization_id, membership_id):
        serializer = MembershipAccessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = set_membership_access(
            actor=request.user,
            organization_id=organization_id,
            membership_id=membership_id,
            **serializer.validated_data,
        )
        response = Response(access_snapshot(target))
        response["Cache-Control"] = "no-store"
        return response


class AccessOptionsSerializer(serializers.Serializer):
    permissions = serializers.DictField(child=serializers.CharField(), read_only=True)
    roles = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()),
        read_only=True,
    )


@extend_schema_view(
    get=extend_schema(
        tags=["Memberships"],
        summary="List permission codes and role presets",
        description=(
            "Requires access.manage in this organization. Use these permission keys"
            " in overrides; true grants and false denies the preset. Owners retain "
            "all platform permissions."
        ),
    ),
)
class AccessOptionsView(APIView):
    @extend_schema(responses=AccessOptionsSerializer)
    def get(self, request, organization_id):
        membership_for(
            user=request.user,
            organization_id=organization_id,
            permission=PlatformPermission.ACCESS_MANAGE,
        )
        return Response(
            {
                "permissions": {
                    key: label
                    for key, label in PlatformPermission.choices
                    if key != PlatformPermission.LEGACY_SEATS_MANAGE
                },
                "roles": {
                    role: sorted(permissions) for role, permissions in ROLE_PERMISSIONS.items()
                },
            }
        )
