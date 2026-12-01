from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.generics import ListAPIView, ListCreateAPIView, RetrieveAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Membership, Organization
from .selectors import membership_for, organizations_for
from .services import change_membership, create_organization


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name", "created_at"]
        read_only_fields = ["id", "created_at"]


class OrganizationListView(ListCreateAPIView):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        return organizations_for(self.request.user)

    def perform_create(self, serializer):
        serializer.instance = create_organization(
            actor=self.request.user,
            name=serializer.validated_data["name"],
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


class MembershipListView(ListAPIView):
    serializer_class = MembershipSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(user=self.request.user, organization_id=org_id, manage=True)
        return Membership.objects.filter(organization_id=org_id)


class MembershipUpdateSerializer(serializers.Serializer):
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


class InvitationRequestSerializer(serializers.Serializer):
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


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=32, max_length=128, trim_whitespace=False)


class InvitationAcceptView(APIView):
    @extend_schema(request=InvitationAcceptSerializer, responses=MembershipSerializer)
    def post(self, request):
        from .services import accept_invitation

        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = accept_invitation(actor=request.user, token=serializer.validated_data["token"])
        return Response(MembershipSerializer(membership).data)
