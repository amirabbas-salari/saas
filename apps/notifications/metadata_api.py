from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.onboarding_limits import charge_attempt
from apps.accounts.serializers import StrictSerializer
from apps.organizations.selectors import effective_permissions, membership_for

from .policy import MANDATORY_CATEGORIES, Category
from .tickets import issue_ticket


class CategorySerializer(serializers.Serializer):
    code = serializers.ChoiceField(choices=Category.choices)
    label = serializers.CharField()
    mandatory = serializers.BooleanField()
    priority = serializers.ChoiceField(choices=["normal", "high"])
    pinned_until_read = serializers.BooleanField()
    supports_read_receipts = serializers.BooleanField()
    internal_only = serializers.BooleanField()
    send_permission = serializers.CharField(allow_null=True)
    can_send_to_organization = serializers.BooleanField()


class CategoriesSerializer(serializers.Serializer):
    categories = CategorySerializer(many=True)


@method_decorator(never_cache, name="dispatch")
class NotificationCategoriesView(APIView):
    schema_errors = {"get": {400: "No query parameters supported."}}

    @extend_schema(
        tags=["Notifications"],
        summary="List notification category metadata",
        description=(
            "Active organization member only. All categories are returned, including "
            "internal-only administrative. can_send_to_organization reflects ordinary "
            "organization publication permissions, NOT separate product-manager scopes. "
            "Read-only; no rows created."
        ),
        responses=CategoriesSerializer,
    )
    def get(self, request, organization_id):
        member = membership_for(user=request.user, organization_id=organization_id)
        if request.query_params:
            raise ValidationError({"query": "No query parameters supported."})
        permissions = effective_permissions(member)
        names = {
            Category.ACTIVITY: "اعلان عادی",
            Category.OFFICIAL_NOTICE: "ابلاغیه",
            Category.ADMINISTRATIVE: "اعلان سیستمی",
        }
        required = {
            Category.ACTIVITY: "notifications.send",
            Category.OFFICIAL_NOTICE: "notices.send",
            Category.ADMINISTRATIVE: None,
        }
        result = [
            {
                "code": category,
                "label": names[category],
                "mandatory": category in MANDATORY_CATEGORIES,
                "priority": "high" if category == Category.OFFICIAL_NOTICE else "normal",
                "pinned_until_read": category == Category.OFFICIAL_NOTICE,
                "supports_read_receipts": category == Category.OFFICIAL_NOTICE,
                "internal_only": category == Category.ADMINISTRATIVE,
                "send_permission": required[category],
                "can_send_to_organization": required[category] is not None
                and required[category] in permissions,
            }
            for category in Category.values
        ]
        return Response(CategoriesSerializer({"categories": result}).data)


class TicketRequestSerializer(StrictSerializer):
    pass


class TicketResponseSerializer(serializers.Serializer):
    ticket = serializers.CharField(
        help_text="Single-use secret. Keep only in memory; never log or put in URL."
    )
    expires_in = serializers.IntegerField()
    expires_at = serializers.DateTimeField()
    websocket_path = serializers.CharField()
    subprotocol = serializers.CharField()


@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class WebSocketTicketView(APIView):
    schema_errors = {
        "post": {
            400: "Only an empty JSON object is accepted.",
            429: "Ticket issuance user budget exhausted.",
        }
    }

    @extend_schema(
        tags=["Notifications"],
        summary="Issue a short-lived single-use WebSocket ticket",
        description=(
            "Active DB session, organization membership and central CSRF required. "
            "Ticket is bound to this session/user/org/exact same-origin and expires in "
            "30 seconds by default. Negotiate notifications.ticket.v1, then send "
            "authenticate with ticket as the first WebSocket message within five seconds. "
            "No ticket in query string. Not a CORS/SSO or arbitrary-origin bypass. "
            "A fresh ticket is required per reconnect."
        ),
        request=TicketRequestSerializer,
        responses={201: TicketResponseSerializer},
    )
    @sensitive_variables()
    def post(self, request, organization_id):
        membership_for(user=request.user, organization_id=organization_id)
        charge_attempt(request=request, operation="ws_ticket")
        data = TicketRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            TicketResponseSerializer(
                issue_ticket(request=request, organization_id=organization_id)
            ).data,
            status=201,
        )
