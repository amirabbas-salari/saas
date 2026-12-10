from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors, services
from .serializers import (
    InboxSerializer,
    NotificationPreferencesSerializer,
    NotificationPreferenceUpdateSerializer,
    UnreadCountSerializer,
)


@extend_schema_view(
    get=extend_schema(
        tags=["Notifications"],
        summary="List my organization inbox",
        description=(
            "Active membership required; strictly current recipient, no owner/staff bypass. "
            "Visible in-app deliveries only. Paginated 50 per page; unread official notices "
            "pinned first, then newest with "
            "UUID tie-breaker. "
            "Optional unread=true/false and category; unknown or repeated query parameters return "
            "400. Plain text "
            "content must be escaped by clients. Suppressed notifications never appear. "
            "Official notice sending/reporting is a separate permission-gated API."
        ),
        parameters=[
            OpenApiParameter(
                "product_id", str, description="Filter own inbox by originating product UUID."
            ),
            OpenApiParameter(
                "category", str, description="activity, administrative, official_notice"
            ),
            OpenApiParameter(
                "unread", bool, description="true = unread; false = read; omit for both."
            ),
        ],
    )
)
@method_decorator(never_cache, name="dispatch")
class InboxListView(ListAPIView):
    serializer_class = InboxSerializer
    schema_errors = {"get": {400: "Invalid, repeated or unsupported query parameter."}}

    def get_queryset(self):
        return selectors.filtered_inbox(
            user=self.request.user,
            organization_id=self.kwargs["organization_id"],
            params=self.request.query_params,
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Notifications"],
        summary="Read my notification details",
        description=(
            "Active membership and current recipient only. Another user's, suppressed or "
            "foreign-tenant delivery is 404, even for organization owners and central staff. "
            "GET does not mark read. Response body and title are plain text, never trusted HTML."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class InboxDetailView(RetrieveAPIView):
    serializer_class = InboxSerializer
    lookup_url_kwarg = "delivery_id"

    def get_queryset(self):
        return selectors.inbox_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )


@method_decorator(never_cache, name="dispatch")
class NotificationReadView(APIView):
    @extend_schema(
        tags=["Notifications"],
        summary="Mark my notification read",
        description=(
            "Active membership/current recipient only; session CSRF required, no body. "
            "Idempotent: repeated calls preserve the first read_at and do not add "
            "duplicate events. "
            "No mark-unread, mark-all, deletion or other-user access. GET never changes read state."
        ),
        request=None,
        responses=InboxSerializer,
    )
    def post(self, request, organization_id, delivery_id):
        delivery = services.mark_read(
            actor=request.user, organization_id=organization_id, delivery_id=delivery_id
        )
        return Response(InboxSerializer(delivery).data)


@method_decorator(never_cache, name="dispatch")
class NotificationUnreadView(APIView):
    @extend_schema(
        tags=["Notifications"],
        summary="Count my unread organization notifications",
        description=(
            "Active organization membership required. Current recipient's delivered in-app "
            "notifications with read_at=null only; excludes suppressed and other tenants/users. "
            "Point-in-time count; a separate inbox request is not the same database snapshot."
        ),
        responses=UnreadCountSerializer,
    )
    def get(self, request, organization_id):
        count = (
            selectors.inbox_for(user=request.user, organization_id=organization_id)
            .filter(read_at__isnull=True)
            .count()
        )
        return Response({"unread_count": count})


@method_decorator(never_cache, name="dispatch")
class NotificationPreferencesView(APIView):
    @extend_schema(
        tags=["Notifications"],
        summary="Read my organization notification preferences",
        description=(
            "Active membership/current user only. Missing preference means activity_enabled=true "
            "without creating a row. Administrative and official_notice are mandatory. "
            "Only in_app exists; "
            "no email or external delivery is configured. Preferences are independent "
            "per organization."
        ),
        responses=NotificationPreferencesSerializer,
    )
    def get(self, request, organization_id):
        return Response(
            selectors.preference_snapshot(user=request.user, organization_id=organization_id)
        )

    @extend_schema(
        tags=["Notifications"],
        summary="Set my optional organization notifications",
        description=(
            "Active membership/current user only; CSRF required. Exact JSON boolean "
            "activity_enabled is required; unknown fields, numeric/string booleans are rejected. "
            "Changes affect only future NEW notification keys. Existing delivered messages remain "
            "visible; suppressed retries remain suppressed. Mandatory categories cannot "
            "be disabled."
        ),
        request=NotificationPreferenceUpdateSerializer,
        responses=NotificationPreferencesSerializer,
    )
    def put(self, request, organization_id):
        # Authorize tenant before validating input, consistent with other scoped read/write APIs.
        selectors.preference_snapshot(user=request.user, organization_id=organization_id)
        serializer = NotificationPreferenceUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        preference = services.update_preferences(
            actor=request.user, organization_id=organization_id, **serializer.validated_data
        )
        return Response(selectors.preference_data(preference.activity_enabled))
