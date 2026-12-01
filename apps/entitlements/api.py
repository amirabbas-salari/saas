from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations.selectors import membership_for

from .models import FeatureGrant, SeatAssignment
from .services import assign_seat, release_seat


class GrantSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeatureGrant
        fields = ["id", "feature_id", "seat_limit", "starts_at", "ends_at", "revoked_at"]
        read_only_fields = fields


class GrantListView(ListAPIView):
    serializer_class = GrantSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(user=self.request.user, organization_id=org_id, manage=True)
        return FeatureGrant.objects.filter(organization_id=org_id)


class SeatSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeatAssignment
        fields = ["id", "grant_id", "user_id", "created_at"]
        read_only_fields = fields


class SeatListView(ListAPIView):
    serializer_class = SeatSerializer

    def get_queryset(self):
        from django.shortcuts import get_object_or_404

        org_id = self.kwargs["organization_id"]
        membership_for(user=self.request.user, organization_id=org_id, manage=True)
        grant = get_object_or_404(
            FeatureGrant,
            pk=self.kwargs["grant_id"],
            organization_id=org_id,
        )
        return SeatAssignment.objects.filter(grant=grant)


class SeatDetailView(APIView):
    @extend_schema(request=None, responses={200: SeatSerializer})
    def put(self, request, organization_id, grant_id, user_id):
        assignment = assign_seat(
            actor=request.user,
            organization_id=organization_id,
            grant_id=grant_id,
            user_id=user_id,
        )
        return Response(SeatSerializer(assignment).data)

    @extend_schema(responses={204: None})
    def delete(self, request, organization_id, grant_id, user_id):
        release_seat(
            actor=request.user,
            organization_id=organization_id,
            grant_id=grant_id,
            user_id=user_id,
        )
        return Response(status=204)
