from django.contrib import admin
from django.urls import include, path
from django.views.decorators.cache import never_cache
from drf_spectacular.views import SpectacularAPIView

from apps.accounts.api import MeView
from apps.audit.api import AuditDetailView, AuditListView
from apps.billing.api import (
    OfferListView,
    OrderCancelView,
    OrderDetailView,
    OrderListView,
    SubscriptionListView,
)
from apps.billing.connection_api import (
    BrowserPaymentStatusView,
    PaymentPublicKeysView,
    ServiceOrderCreateView,
    ServiceOrderDetailView,
    ServicePaymentRegisterView,
    ServicePlanView,
)
from apps.billing.verification_api import (
    ServicePaymentVerificationListView,
    ServicePaymentVerificationView,
)
from apps.catalog.api import FeatureDetailView, FeatureListView, ProductDetailView, ProductListView
from apps.controlplane.api import OrganizationTransferView, PlatformTransferView, ServiceManagerView
from apps.entitlements.api import (
    FeatureAccessView,
    GrantDetailView,
    GrantListView,
    OrganizationSectionsView,
)
from apps.integrations.connection_api import (
    MemberSnapshotCreateView,
    MemberSnapshotPageView,
    ProvisionMembershipView,
    ProvisionOrganizationView,
    ProvisionUserView,
    UsageConsumeView,
    UsageReleaseView,
    UsageReservationView,
    UsageReserveView,
)
from apps.integrations.identity_api import (
    OrganizationServiceIdentityListView,
    ProductEntitlementSyncListView,
    UserServiceIdentityListView,
)
from apps.integrations.service_api import (
    ServiceEntitlementAckView,
    ServiceEntitlementView,
    ServiceOrganizationIdentityView,
    ServiceUserIdentityView,
)
from apps.notifications.api import (
    InboxDetailView,
    InboxListView,
    NotificationPreferencesView,
    NotificationReadView,
    NotificationUnreadView,
)
from apps.notifications.dispatch_api import DispatchCreateView, DispatchReceiptsView
from apps.notifications.metadata_api import NotificationCategoriesView, WebSocketTicketView
from apps.notifications.notice_api import (
    NoticeDetailView,
    NoticeListCreateView,
    NoticeReceiptListView,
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
from apps.organizations.invitation_api import (
    InvitationInspectView,
    InvitationLandingView,
    InvitationRegisterView,
    InvitationRevokeView,
)
from apps.usage.api import LedgerListView, ReservationListView, WalletView

from .docs import SwaggerUIView
from .health import live, ready

org = "api/v1/organizations/<uuid:organization_id>/"
service_org = "api/v1/service/organizations/<uuid:organization_id>/"
urlpatterns = [
    path(
        "api/v1/service/provision/users/",
        ProvisionUserView.as_view(),
        name="service-provision-user",
    ),
    path(
        "api/v1/service/provision/organizations/",
        ProvisionOrganizationView.as_view(),
        name="service-provision-org",
    ),
    path(
        service_org + "memberships/",
        ProvisionMembershipView.as_view(),
        name="service-provision-member",
    ),
    path(
        service_org + "member-snapshots/",
        MemberSnapshotCreateView.as_view(),
        name="service-member-snapshot",
    ),
    path(
        service_org + "member-snapshots/<uuid:snapshot_id>/",
        MemberSnapshotPageView.as_view(),
        name="service-member-page",
    ),
    path(
        service_org + "billing/payment-verifications/",
        ServicePaymentVerificationListView.as_view(),
        name="service-payment-verifications",
    ),
    path(
        service_org + "billing/orders/<uuid:order_id>/payment-verification/",
        ServicePaymentVerificationView.as_view(),
        name="service-payment-verification",
    ),
    path(service_org + "billing/plans/", ServicePlanView.as_view(), name="service-plans"),
    path(
        service_org + "billing/orders/",
        ServiceOrderCreateView.as_view(),
        name="service-order-create",
    ),
    path(
        service_org + "billing/orders/<uuid:order_id>/",
        ServiceOrderDetailView.as_view(),
        name="service-order-detail",
    ),
    path(
        service_org + "billing/orders/<uuid:order_id>/register/",
        ServicePaymentRegisterView.as_view(),
        name="service-payment-register",
    ),
    path(
        org + "billing/orders/<uuid:order_id>/payment/",
        BrowserPaymentStatusView.as_view(),
        name="browser-payment-status",
    ),
    path(
        "api/v1/billing/payment-keys/", PaymentPublicKeysView.as_view(), name="payment-public-keys"
    ),
    path(
        service_org + "usage/reservations/",
        UsageReserveView.as_view(),
        name="service-usage-reserve",
    ),
    path(
        service_org + "usage/reservations/<uuid:reservation_id>/",
        UsageReservationView.as_view(),
        name="service-usage-detail",
    ),
    path(
        service_org + "usage/reservations/<uuid:reservation_id>/consume/",
        UsageConsumeView.as_view(),
        name="service-usage-consume",
    ),
    path(
        service_org + "usage/reservations/<uuid:reservation_id>/release/",
        UsageReleaseView.as_view(),
        name="service-usage-release",
    ),
    path(
        service_org + "identity/",
        ServiceOrganizationIdentityView.as_view(),
        name="service-org-identity",
    ),
    path(
        service_org + "users/<uuid:user_id>/identity/",
        ServiceUserIdentityView.as_view(),
        name="service-user-identity",
    ),
    path(
        service_org + "entitlements/", ServiceEntitlementView.as_view(), name="service-entitlements"
    ),
    path(
        service_org + "entitlements/ack/",
        ServiceEntitlementAckView.as_view(),
        name="service-entitlements-ack",
    ),
    path(
        org + "notification-dispatches/",
        DispatchCreateView.as_view(),
        name="notification-dispatches",
    ),
    path(
        org + "products/<uuid:product_id>/notification-dispatches/",
        DispatchCreateView.as_view(),
        name="organization-product-dispatches",
    ),
    path(
        "api/v1/platform/products/<uuid:product_id>/notification-dispatches/",
        DispatchCreateView.as_view(),
        name="platform-product-dispatches",
    ),
    path(
        "api/v1/notification-dispatches/<uuid:dispatch_id>/receipts/",
        DispatchReceiptsView.as_view(),
        name="dispatch-receipts",
    ),
    path(
        "api/v1/platform/ownership/transfer/",
        PlatformTransferView.as_view(),
        name="platform-transfer",
    ),
    path(
        org + "ownership/transfer/",
        OrganizationTransferView.as_view(),
        name="organization-transfer",
    ),
    path(
        "api/v1/platform/products/<uuid:product_id>/managers/",
        ServiceManagerView.as_view(),
        name="platform-service-managers",
    ),
    path(
        org + "products/<uuid:product_id>/managers/",
        ServiceManagerView.as_view(),
        name="organization-service-managers",
    ),
    path("health/live/", live, name="health-live"),
    path("health/ready/", ready, name="health-ready"),
    path("join/", InvitationLandingView.as_view(), name="invitation-landing"),
    path("api/v1/invitations/inspect/", InvitationInspectView.as_view(), name="invitation-inspect"),
    path(
        "api/v1/invitations/register/", InvitationRegisterView.as_view(), name="invitation-register"
    ),
    path("admin/", admin.site.urls),
    path("api-auth/", include("rest_framework.urls")),
    path("api/v1/schema/", never_cache(SpectacularAPIView.as_view()), name="schema"),
    path("api/docs", SwaggerUIView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/docs/", SwaggerUIView.as_view(url_name="schema"), name="swagger-ui-slash"),
    path("api/v1/accounts/", include("apps.accounts.urls")),
    path("api/v1/me/", MeView.as_view(), name="me"),  # Backward-compatible alias.
    path("api/v1/products/", ProductListView.as_view(), name="products"),
    path("api/v1/products/<uuid:product_id>/", ProductDetailView.as_view(), name="product"),
    path("api/v1/products/<uuid:product_id>/features/", FeatureListView.as_view(), name="features"),
    path(
        "api/v1/products/<uuid:product_id>/features/<uuid:feature_id>/",
        FeatureDetailView.as_view(),
        name="feature",
    ),
    path("api/v1/organizations/", OrganizationListView.as_view(), name="organizations"),
    path("api/v1/organizations/<uuid:pk>/", OrganizationDetailView.as_view(), name="organization"),
    path("api/v1/invitations/accept/", InvitationAcceptView.as_view(), name="invitation-accept"),
    path(org + "invitations/", InvitationCreateView.as_view(), name="invitations"),
    path(
        org + "invitations/<uuid:invitation_id>/revoke/",
        InvitationRevokeView.as_view(),
        name="invitation-revoke",
    ),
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
    path(org + "grants/<uuid:grant_id>/", GrantDetailView.as_view(), name="grant"),
    path(
        org + "feature-access/<uuid:feature_id>/",
        FeatureAccessView.as_view(),
        name="feature-access",
    ),
    path(org + "billing/plans/", OfferListView.as_view(), name="billing-plans"),
    path(org + "billing/orders/", OrderListView.as_view(), name="billing-orders"),
    path(org + "billing/orders/<uuid:order_id>/", OrderDetailView.as_view(), name="billing-order"),
    path(
        org + "billing/orders/<uuid:order_id>/cancel/",
        OrderCancelView.as_view(),
        name="billing-order-cancel",
    ),
    path(
        org + "billing/subscriptions/", SubscriptionListView.as_view(), name="billing-subscriptions"
    ),
    path(
        org + "usage/products/<uuid:product_id>/wallet/", WalletView.as_view(), name="usage-wallet"
    ),
    path(
        org + "usage/products/<uuid:product_id>/ledger/",
        LedgerListView.as_view(),
        name="usage-ledger",
    ),
    path(
        org + "usage/products/<uuid:product_id>/reservations/",
        ReservationListView.as_view(),
        name="usage-reservations",
    ),
    path(org + "notices/", NoticeListCreateView.as_view(), name="notices"),
    path(org + "notices/<uuid:notice_id>/", NoticeDetailView.as_view(), name="notice-detail"),
    path(
        org + "notices/<uuid:notice_id>/receipts/",
        NoticeReceiptListView.as_view(),
        name="notice-receipts",
    ),
    path(
        org + "notifications/categories/",
        NotificationCategoriesView.as_view(),
        name="notification-categories",
    ),
    path(
        org + "notifications/ws-ticket/",
        WebSocketTicketView.as_view(),
        name="notification-ws-ticket",
    ),
    path(org + "notifications/", InboxListView.as_view(), name="notification-inbox"),
    path(
        org + "notifications/unread-count/",
        NotificationUnreadView.as_view(),
        name="notification-unread-count",
    ),
    path(
        org + "notifications/preferences/",
        NotificationPreferencesView.as_view(),
        name="notification-preferences",
    ),
    path(
        org + "notifications/<uuid:delivery_id>/",
        InboxDetailView.as_view(),
        name="notification-detail",
    ),
    path(
        org + "notifications/<uuid:delivery_id>/read/",
        NotificationReadView.as_view(),
        name="notification-read",
    ),
    path(
        "api/v1/accounts/service-identities/",
        UserServiceIdentityListView.as_view(),
        name="user-service-identities",
    ),
    path(
        org + "service-identities/",
        OrganizationServiceIdentityListView.as_view(),
        name="organization-service-identities",
    ),
    path(
        org + "entitlement-sync/", ProductEntitlementSyncListView.as_view(), name="entitlement-sync"
    ),
    path(org + "audit/", AuditListView.as_view(), name="audit"),
    path(org + "audit/<uuid:entry_id>/", AuditDetailView.as_view(), name="audit-entry"),
]
