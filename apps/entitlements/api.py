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
)


@extend_schema_view(
    get=extend_schema(
        tags=["Entitlements"],
        summary="List organization commercial entitlements",
        description=(
            "Requires entitlements.view. Includes expired/revoked/future rights; "
            "paginated 50 per page. Commercial user capacity is enforced by the "
            "product; no platform seat assignments or product permissions."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class GrantListView(ListAPIView):
    serializer_class = GrantSerializer

    def get_queryset(self):
        return selectors.grants_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )


@method_decorator(never_cache, name="dispatch")
class GrantDetailView(APIView):
    @extend_schema(
        tags=["Entitlements"],
        summary="Read organization license state",
        description=(
            "Requires entitlements.view; no staff bypass. Starts inclusive, end "
            "exclusive; revocation overrides time. Capacity is a purchased "
            "commercial limit, not assigned user permissions. No central seats or "
            "provision reference exposed."
        ),
        responses=GrantDetailSerializer,
    )
    def get(self, request, organization_id, grant_id):
        return Response(
            GrantDetailSerializer(
                selectors.grant_detail(
                    user=request.user, organization_id=organization_id, grant_id=grant_id
                )
            ).data
        )


@method_decorator(never_cache, name="dispatch")
class OrganizationSectionsView(APIView):
    @extend_schema(
        tags=["Entitlements"],
        summary="List organization product licenses",
        description=(
            "Requires sections.view. Unpaginated product array. licensed means "
            "organization commercial right only, NOT user authorization or remote "
            "synchronization. Product owns feature definitions and user/resource "
            "permissions. No assigned/can_access fields."
        ),
        responses=OrganizationSectionSerializer(many=True),
    )
    def get(self, request, organization_id):
        return Response(
            OrganizationSectionSerializer(
                selectors.sections_for(user=request.user, organization_id=organization_id),
                many=True,
            ).data
        )


@method_decorator(never_cache, name="dispatch")
class FeatureAccessView(APIView):
    @extend_schema(
        tags=["Entitlements"],
        summary="Read organization feature license",
        description=(
            "Requires sections.view. Commercial license only; no user_id override "
            "or user authorization decision. Product must check its own permissions"
            " and applied entitlement state. Missing feature 404; no grant returns "
            "licensed=false. Not SSO/service auth. Legacy can_access and assigned "
            "removed."
        ),
        responses=FeatureAccessSerializer,
    )
    def get(self, request, organization_id, feature_id):
        return Response(
            FeatureAccessSerializer(
                selectors.feature_access(
                    user=request.user, organization_id=organization_id, feature_id=feature_id
                )
            ).data
        )
