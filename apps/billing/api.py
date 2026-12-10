from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors, services
from .models import Offer
from .serializers import (
    OfferSerializer,
    OrderCreateSerializer,
    OrderSerializer,
    SubscriptionSerializer,
)


class BillingMixin:
    @method_decorator(never_cache)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)


@extend_schema_view(
    get=extend_schema(
        tags=["Billing"],
        summary="List available monthly product plans",
        description=(
            "Active organization owner only; no staff bypass. Paginated, 50 per "
            "page. IRR integer final payable amount, no tax calculation or legal "
            "invoice. Immutable plan revisions; each includes the same seat "
            "capacity for every listed feature, enforced by the product. No purchase made by "
            "reading."
        ),
    )
)
class OfferListView(BillingMixin, ListAPIView):
    serializer_class = OfferSerializer

    def get_queryset(self):
        services.require_owner(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )
        return Offer.objects.filter(is_available=True).prefetch_related("features")


@extend_schema_view(
    get=extend_schema(
        tags=["Billing"],
        summary="List organization orders",
        description=(
            "Active organization owner only; no staff bypass. Paginated, 50 per "
            "page; pending/paid/cancelled history. No bank settlement references or"
            " operator identity returned. Price is snapshotted and plan terms "
            "immutable."
        ),
    )
)
class OrderListView(BillingMixin, ListAPIView):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return selectors.orders_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )

    @extend_schema(
        tags=["Billing"],
        summary="Create a pending manual-payment order",
        description=(
            "Organization owner only. JSON offer_id and client UUID "
            "idempotency_key; server sets amount/currency/status. Same key+offer "
            "returns same order (including cancelled/paid); different offer "
            "conflicts. 201 for both first/replayed requests. No payment, "
            "subscription or entitlement activated. Plan changes and adoption of "
            "existing manual grants are rejected. Monthly UTC calendar period "
            "begins only at operator confirmation."
        ),
        request=OrderCreateSerializer,
        responses={201: OrderSerializer},
    )
    def post(self, request, organization_id):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = services.create_order(
            actor=request.user, organization_id=organization_id, **serializer.validated_data
        )
        return Response(OrderSerializer(order).data, status=201)

    schema_errors = {
        "post": {
            409: (
                "idempotency_conflict, plan_change_unsupported, entitlement_conflict or"
                " subscription_conflict."
            )
        }
    }


@extend_schema_view(
    get=extend_schema(
        tags=["Billing"],
        summary="Read an organization order",
        description=(
            "Active organization owner only. Unknown or foreign-tenant order "
            "returns 404. Immutable commercial terms and exact paid period; not a "
            "fiscal invoice or proof verified by a bank API."
        ),
    )
)
class OrderDetailView(BillingMixin, RetrieveAPIView):
    serializer_class = OrderSerializer
    lookup_url_kwarg = "order_id"

    def get_queryset(self):
        return selectors.orders_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )


class OrderCancelView(BillingMixin, APIView):
    schema_errors = {"post": {409: "order_already_paid: cancellation is not a refund operation."}}

    @extend_schema(
        tags=["Billing"],
        summary="Cancel a pending order",
        description=(
            "Organization owner only; CSRF required. No body. Repeated cancellation"
            " is idempotent. Paid orders return 409; no refunds, grant revocation "
            "or subscription cancellation."
        ),
        request=None,
        responses=OrderSerializer,
    )
    def post(self, request, organization_id, order_id):
        order = services.cancel_order(
            actor=request.user, organization_id=organization_id, order_id=order_id
        )
        return Response(OrderSerializer(order).data)


@extend_schema_view(
    get=extend_schema(
        tags=["Billing"],
        summary="List organization subscriptions",
        description=(
            "Active organization owner only. Paginated, 50 per page. Manual renewal"
            " only, no recurring charge. End is exclusive; expired access is denied"
            " without deleting product data. Revoked linked grants flag revoked "
            "state. User authorization and capacity enforcement belong to the product; "
            "no central assignment occurs on"
            " renewal. No plan change, proration, grace period or refund "
            "automation."
        ),
    )
)
class SubscriptionListView(BillingMixin, ListAPIView):
    serializer_class = SubscriptionSerializer

    def get_queryset(self):
        return selectors.subscriptions_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )
