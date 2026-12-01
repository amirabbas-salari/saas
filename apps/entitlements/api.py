from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for

from .models import FeatureGrant, SeatAssignment
from .services import assign_seat, release_seat


class GrantSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeatureGrant
        fields = ["id", "feature_id", "seat_limit", "starts_at", "ends_at", "revoked_at"]
        read_only_fields = fields


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="List organization entitlements",
        description=(
            "Requires seats.view. Includes inactive/expired/revoked grants; "
            "paginated, 50 per page. Does not provision or purchase entitlements."
        ),
    ),
)
class GrantListView(ListAPIView):
    serializer_class = GrantSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(
            user=self.request.user, organization_id=org_id, permission=PlatformPermission.SEATS_VIEW
        )
        return FeatureGrant.objects.filter(organization_id=org_id)


class SeatSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeatAssignment
        fields = ["id", "grant_id", "user_id", "created_at"]
        read_only_fields = fields


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="List assigned seats",
        description=(
            "Requires seats.view. Grant must belong to this organization; paginated, 50 per page."
        ),
    ),
)
class SeatListView(ListAPIView):
    serializer_class = SeatSerializer

    def get_queryset(self):
        from django.shortcuts import get_object_or_404

        org_id = self.kwargs["organization_id"]
        membership_for(
            user=self.request.user, organization_id=org_id, permission=PlatformPermission.SEATS_VIEW
        )
        grant = get_object_or_404(
            FeatureGrant,
            pk=self.kwargs["grant_id"],
            organization_id=org_id,
        )
        return SeatAssignment.objects.filter(grant=grant)


@extend_schema_view(
    put=extend_schema(
        tags=["Entitlements"],
        summary="Assign a user seat",
        description=(
            "Requires seats.manage. No request body. Target must be an active "
            "organization member; grant must be active and have capacity. "
            "Idempotent: first and repeated assignment both return 200."
        ),
    ),
    delete=extend_schema(
        tags=["Entitlements"],
        summary="Release a user seat",
        description=(
            "Requires seats.manage. No request body. Returns 204 even when this "
            "user has no assignment. Grant must belong to this organization."
        ),
    ),
)
class SeatDetailView(APIView):
    schema_errors = {
        "put": {
            409: (
                "inactive_entitlement or seat_capacity_exceeded: grant is inactive or "
                "no seat capacity remains."
            )
        }
    }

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


class SectionFeatureSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    licensed = serializers.BooleanField(read_only=True)
    assigned = serializers.BooleanField(read_only=True)
    can_access = serializers.BooleanField(read_only=True)


class OrganizationSectionSerializer(serializers.Serializer):
    product_id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    can_access = serializers.BooleanField(read_only=True)
    features = SectionFeatureSerializer(many=True, read_only=True)


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="List your product sections and access",
        description=(
            "Requires sections.view. Unpaginated product array. licensed means "
            "active grant; assigned means your seat; can_access requires both. This"
            " commercial gate does not replace product-level resource "
            "authorization."
        ),
    ),
)
class OrganizationSectionsView(APIView):
    @extend_schema(responses=OrganizationSectionSerializer(many=True))
    def get(self, request, organization_id):
        from django.db.models import Exists, OuterRef
        from django.utils import timezone

        membership_for(
            user=request.user,
            organization_id=organization_id,
            permission=PlatformPermission.SECTIONS_VIEW,
        )
        now = timezone.now()
        grants = (
            FeatureGrant.objects.filter(organization_id=organization_id)
            .select_related("feature__product")
            .annotate(
                assigned=Exists(
                    SeatAssignment.objects.filter(
                        grant_id=OuterRef("pk"),
                        user=request.user,
                    )
                )
            )
            .order_by("feature__product__code", "feature__code")
        )
        sections = {}
        for grant in grants:
            product = grant.feature.product
            section = sections.setdefault(
                product.id,
                {
                    "product_id": product.id,
                    "code": product.code,
                    "name": product.name,
                    "can_access": False,
                    "features": [],
                },
            )
            licensed = grant.revoked_at is None and grant.starts_at <= now < grant.ends_at
            can_access = licensed and grant.assigned
            section["features"].append(
                {
                    "id": grant.feature_id,
                    "code": grant.feature.code,
                    "name": grant.feature.name,
                    "licensed": licensed,
                    "assigned": grant.assigned,
                    "can_access": can_access,
                }
            )
            section["can_access"] |= can_access
        response = Response(OrganizationSectionSerializer(list(sections.values()), many=True).data)
        response["Cache-Control"] = "no-store"
        return response
