from drf_spectacular.utils import extend_schema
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


class OrganizationListView(ListAPIView):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        return organizations_for(self.request.user)


class OrganizationDetailView(RetrieveAPIView):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        return organizations_for(self.request.user)


class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ["id", "user_id", "role", "is_active", "created_at"]
        read_only_fields = fields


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


class MembershipDetailView(APIView):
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


class InvitationCreateView(APIView):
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


class InvitationAcceptView(APIView):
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


class MembershipAccessView(APIView):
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
                "permissions": dict(PlatformPermission.choices),
                "roles": {
                    role: sorted(permissions) for role, permissions in ROLE_PERMISSIONS.items()
                },
            }
        )
