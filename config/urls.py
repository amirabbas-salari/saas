from django.contrib import admin
from django.urls import include, path
from django.views.decorators.cache import never_cache
from drf_spectacular.views import SpectacularAPIView

from apps.accounts.api import MeView
from apps.audit.api import AuditListView
from apps.catalog.api import ProductListView
from apps.entitlements.api import (
    GrantListView,
    OrganizationSectionsView,
    SeatDetailView,
    SeatListView,
)
from apps.organizations.api import (
    AccessOptionsView,
    InvitationAcceptView,
    InvitationCreateView,
    MembershipAccessView,
    MembershipDetailView,
    MembershipListView,
    OrganizationDetailView,
    OrganizationListView,
)

from .docs import SwaggerUIView
from .health import live, ready

org = "api/v1/organizations/<uuid:organization_id>/"
urlpatterns = [
    path("health/live/", live, name="health-live"),
    path("health/ready/", ready, name="health-ready"),
    path("admin/", admin.site.urls),
    path("api-auth/", include("rest_framework.urls")),
    path("api/v1/schema/", never_cache(SpectacularAPIView.as_view()), name="schema"),
    path("api/v1/docs/", SwaggerUIView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/accounts/", include("apps.accounts.urls")),
    path("api/v1/me/", MeView.as_view(), name="me"),  # Backward-compatible alias.
    path("api/v1/products/", ProductListView.as_view(), name="products"),
    path("api/v1/organizations/", OrganizationListView.as_view(), name="organizations"),
    path("api/v1/organizations/<uuid:pk>/", OrganizationDetailView.as_view(), name="organization"),
    path("api/v1/invitations/accept/", InvitationAcceptView.as_view(), name="invitation-accept"),
    path(org + "invitations/", InvitationCreateView.as_view(), name="invitations"),
    path(org + "memberships/", MembershipListView.as_view(), name="memberships"),
    path(
        org + "memberships/<uuid:membership_id>/", MembershipDetailView.as_view(), name="membership"
    ),
    path(org + "access-options/", AccessOptionsView.as_view(), name="access-options"),
    path(
        org + "memberships/<uuid:membership_id>/access/",
        MembershipAccessView.as_view(),
        name="membership-access",
    ),
    path(org + "sections/", OrganizationSectionsView.as_view(), name="sections"),
    path(org + "grants/", GrantListView.as_view(), name="grants"),
    path(org + "grants/<uuid:grant_id>/seats/", SeatListView.as_view(), name="seats"),
    path(
        org + "grants/<uuid:grant_id>/seats/<uuid:user_id>/", SeatDetailView.as_view(), name="seat"
    ),
    path(org + "audit/", AuditListView.as_view(), name="audit"),
]
