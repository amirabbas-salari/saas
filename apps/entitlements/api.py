from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors
from .serializers import (
    FeatureAccessSerializer,
    GrantDetailSerializer,
    GrantSerializer,
    OrganizationSectionSerializer,
    SeatSerializer,
)
from .services import assign_seat, release_seat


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
@method_decorator(never_cache, name="dispatch")
class GrantListView(ListAPIView):
    serializer_class = GrantSerializer

    def get_queryset(self):
        return selectors.grants_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="List assigned seats",
        description=(
            "Requires seats.view. Grant must belong to this organization; paginated, 50 per page."
        ),
    ),
)
@method_decorator(never_cache, name="dispatch")
class SeatListView(ListAPIView):
    serializer_class = SeatSerializer

    def get_queryset(self):
        return selectors.seats_for(
            user=self.request.user,
            organization_id=self.kwargs["organization_id"],
            grant_id=self.kwargs["grant_id"],
        )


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
@method_decorator(never_cache, name="dispatch")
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
@method_decorator(never_cache, name="dispatch")
class OrganizationSectionsView(APIView):
    @extend_schema(responses=OrganizationSectionSerializer(many=True))
    def get(self, request, organization_id):
        data = selectors.sections_for(user=request.user, organization_id=organization_id)
        return Response(OrganizationSectionSerializer(data, many=True).data)


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="Read entitlement state and capacity",
        description=(
            "Requires seats.view in this organization; no staff bypass. Unknown/out-of-scope "
            "grant returns 404. status is computed at request time: revoked overrides time; "
            "starts_at is inclusive, ends_at exclusive. seats_used counts stored assignments, "
            "including inactive accounts; seats_available is zero for any non-active grant. "
            "These are read-time observations, not a seat reservation. Reference is not exposed."
        ),
    ),
)
@method_decorator(never_cache, name="dispatch")
class GrantDetailView(APIView):
    @extend_schema(responses=GrantDetailSerializer)
    def get(self, request, organization_id, grant_id):
        grant = selectors.grant_detail(
            user=request.user, organization_id=organization_id, grant_id=grant_id
        )
        return Response(GrantDetailSerializer(grant).data)


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="Check your commercial access to a feature",
        description=(
            "Requires sections.view and active membership in this organization; no staff bypass. "
            "Only the caller's seat is checked; no user_id override. Unknown feature or "
            "out-of-scope "
            "organization returns 404. An existing feature with no grant returns 200 unlicensed. "
            "Revocation and expiration override seat ownership. reason is unlicensed, scheduled, "
            "expired, revoked, seat_required or allowed. This non-cacheable browser snapshot is "
            "NOT service authentication, OIDC introspection, or resource-level authorization; "
            "products must check project/task permissions. No payment or grant is created."
        ),
    ),
)
@method_decorator(never_cache, name="dispatch")
class FeatureAccessView(APIView):
    @extend_schema(responses=FeatureAccessSerializer)
    def get(self, request, organization_id, feature_id):
        data = selectors.feature_access(
            user=request.user, organization_id=organization_id, feature_id=feature_id
        )
        return Response(FeatureAccessSerializer(data).data)
