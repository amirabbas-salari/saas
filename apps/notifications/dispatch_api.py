from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.response import Response

from apps.accounts.onboarding_limits import charge_attempt
from apps.accounts.serializers import StrictSerializer
from apps.catalog.models import Product
from apps.organizations.selectors import effective_permissions, membership_for

from . import dispatches
from .models import NotificationDispatch
from .notice_api import NoticeReceiptSerializer


class DispatchCreateSerializer(StrictSerializer):
    idempotency_key = serializers.UUIDField()
    category = serializers.ChoiceField(choices=["activity", "official_notice"], default="activity")
    title = serializers.CharField(max_length=160, trim_whitespace=False)
    body = serializers.CharField(max_length=4000, trim_whitespace=False)
    recipient_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=False, max_length=500
    )


class DispatchResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    organization_id = serializers.UUIDField(allow_null=True)
    product_id = serializers.UUIDField(allow_null=True)
    category = serializers.ChoiceField(choices=["activity", "official_notice"])
    recipient_count = serializers.IntegerField(
        help_text="Number of user/organization deliveries, not necessarily distinct users."
    )
    delivered_count = serializers.IntegerField()
    created_at = serializers.DateTimeField()


@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class DispatchCreateView(ListAPIView):
    serializer_class = DispatchResultSerializer

    @extend_schema(
        tags=["Notifications"],
        summary="List publications in the authorized scope",
        description=(
            "Paginated publication metadata and delivery counts. Service manager/owner "
            "required for product scopes; organization lists include only categories currently "
            "authorized by notifications.send and/or notices.send. No ordinary read receipts."
        ),
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        org_id = self.kwargs.get("organization_id")
        product_id = self.kwargs.get("product_id")
        categories = ["activity", "official_notice"]
        if product_id is not None:
            dispatches.authorize(self.request.user, org_id, product_id)
            get_object_or_404(Product, pk=product_id)
        else:
            membership = membership_for(user=self.request.user, organization_id=org_id)
            permissions = effective_permissions(membership)
            categories = [
                category
                for category, permission in [
                    ("activity", "notifications.send"),
                    ("official_notice", "notices.send"),
                ]
                if permission in permissions
            ]
            if not categories:
                raise PermissionDenied("Publication permission required.")
        return (
            NotificationDispatch.objects.filter(
                organization_id=org_id, product_id=product_id, category__in=categories
            )
            .annotate(
                recipient_count=Count("notification"),
                delivered_count=Count(
                    "notification", filter=Q(notification__delivery__status="delivered")
                ),
            )
            .order_by("-created_at", "id")
        )

    schema_errors = {
        "post": {409: "dispatch_key_conflict", 429: "Publication user budget exhausted."}
    }

    @extend_schema(
        tags=["Notifications"],
        summary="Publish ordinary notifications or official notices to a scoped audience",
        request=DispatchCreateSerializer,
        responses={201: DispatchResultSerializer},
        description=(
            "Send ordinary activity or official_notice. Organization publication "
            "requires notifications.send or notices.send respectively. Product "
            "broadcast requires that scope's service manager or owner; omit "
            "recipient_ids for product broadcasts. Audience is centrally mapped "
            "active users/memberships in mapped organizations, NOT proof of all "
            "remote accounts. Max 500 user/org deliveries; oversize fails atomically."
            " Activity respects preferences. Replay preserves snapshot. Service "
            "management grants no internal product permissions."
        ),
    )
    def post(self, request, organization_id=None, product_id=None):
        # Check basic scope before charging; validate requested category in the transaction too.
        if product_id is not None:
            dispatches.authorize(request.user, organization_id, product_id)
        else:
            membership_for(user=request.user, organization_id=organization_id)
        charge_attempt(request=request, operation="notice")
        serializer = DispatchCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dispatch = dispatches.send_dispatch(
            actor=request.user,
            organization_id=organization_id,
            product_id=product_id,
            **serializer.validated_data,
        )
        return Response(
            DispatchResultSerializer(dispatches.dispatch_result(dispatch)).data, status=201
        )


class DispatchReceiptSerializer(NoticeReceiptSerializer):
    organization_id = serializers.UUIDField(source="notification.organization_id", read_only=True)

    class Meta(NoticeReceiptSerializer.Meta):
        fields = NoticeReceiptSerializer.Meta.fields + ["organization_id"]


@method_decorator(never_cache, name="dispatch")
class DispatchReceiptsView(ListAPIView):
    serializer_class = DispatchReceiptSerializer
    schema_errors = {"get": {400: "Invalid or repeated query parameters."}}

    @extend_schema(
        tags=["Notifications"],
        summary="Report explicit read state of an official publication",
        parameters=[OpenApiParameter("read", bool)],
        description=(
            "Official publications only. Current notices.send or current "
            "manager/owner authority for the original service scope required. Never "
            "exposes ordinary-notification read reports. Cross-organization service "
            "reports include only this publication's recipients. GET never marks "
            "read."
        ),
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return dispatches.receipts(
            actor=self.request.user,
            dispatch_id=self.kwargs["dispatch_id"],
            params=self.request.query_params,
        )
