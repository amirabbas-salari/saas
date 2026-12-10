from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.response import Response

from apps.accounts.onboarding_limits import charge_attempt
from apps.accounts.serializers import StrictSerializer

from . import notices
from .models import Delivery, OfficialNotice
from .policy import MAX_BODY_LENGTH, MAX_NOTICE_RECIPIENTS, MAX_TITLE_LENGTH


class NoticeCreateSerializer(StrictSerializer):
    idempotency_key = serializers.UUIDField()
    title = serializers.CharField(max_length=MAX_TITLE_LENGTH, trim_whitespace=False)
    body = serializers.CharField(max_length=MAX_BODY_LENGTH, trim_whitespace=False)
    recipient_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        allow_empty=False,
        max_length=MAX_NOTICE_RECIPIENTS,
        help_text=(
            "Optional selected active members; omit for all active members at send time. Max 500."
        ),
    )


class NoticeSerializer(serializers.ModelSerializer):
    recipient_count = serializers.IntegerField(read_only=True)
    read_count = serializers.IntegerField(read_only=True)
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = OfficialNotice
        fields = [
            "id",
            "sender_id",
            "title",
            "body",
            "audience",
            "created_at",
            "recipient_count",
            "read_count",
            "unread_count",
        ]
        read_only_fields = fields

    def get_unread_count(self, obj) -> int:
        return obj.recipient_count - obj.read_count


class NoticeReceiptSerializer(serializers.ModelSerializer):
    recipient_id = serializers.UUIDField(source="notification.recipient_id", read_only=True)
    username = serializers.CharField(source="notification.recipient.username", read_only=True)
    is_read = serializers.SerializerMethodField()

    class Meta:
        model = Delivery
        fields = ["recipient_id", "username", "delivered_at", "read_at", "is_read"]
        read_only_fields = fields

    def get_is_read(self, obj) -> bool:
        return obj.read_at is not None


@extend_schema_view(
    get=extend_schema(
        tags=["Notifications"],
        summary="List organization official notices and read counts",
        description=(
            "Requires notices.send (owner/admin by default). Paginated; official "
            "publications only. No access to private activity/administrative "
            "inboxes. Counts are current observations, not legal acknowledgement."
        ),
    ),
)
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class NoticeListCreateView(ListAPIView):
    serializer_class = NoticeSerializer
    schema_errors = {
        "post": {
            400: "Invalid text or active-member audience (max 500).",
            409: "notice_key_conflict",
            429: "Notice send user budget exhausted.",
        }
    }

    def get_queryset(self):
        return notices.notices_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )

    @extend_schema(
        tags=["Notifications"],
        summary="Send an immutable high-priority official notice",
        description=(
            "Requires notices.send and CSRF. Omit recipient_ids for all currently "
            "active members, or provide 1..500 distinct active member UUIDs. Atomic"
            " in-app fan-out, mandatory despite optional preferences. Exact key "
            "replay preserves recipient snapshot and read states; changed "
            "content/audience/sender conflicts. Unread official notices pinned "
            "first; priority remains high after read. No email, push or legal "
            "acknowledgement."
        ),
        request=NoticeCreateSerializer,
        responses={201: NoticeSerializer},
    )
    def post(self, request, organization_id):
        notices.authorize(user=request.user, organization_id=organization_id)
        charge_attempt(request=request, operation="notice")
        serializer = NoticeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        notice = notices.send_notice(
            actor=request.user, organization_id=organization_id, **serializer.validated_data
        )
        result = notices.notices_for(user=request.user, organization_id=organization_id).get(
            pk=notice.pk
        )
        return Response(NoticeSerializer(result).data, status=201)


@extend_schema_view(
    get=extend_schema(
        tags=["Notifications"],
        summary="Read an official notice and aggregate read counts",
        description=(
            "Requires notices.send in this organization; no global staff bypass. "
            "Returns only the official publication and its counts, never another "
            "user's normal notifications. GET never marks anything read."
        ),
    ),
)
@method_decorator(never_cache, name="dispatch")
class NoticeDetailView(RetrieveAPIView):
    serializer_class = NoticeSerializer
    lookup_url_kwarg = "notice_id"

    def get_queryset(self):
        return notices.notices_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Notifications"],
        summary="List per-recipient official notice read receipts",
        description=(
            "Requires notices.send in this organization. Paginated send-time "
            "recipient snapshot with first read_at. Includes recipients later "
            "suspended; no expansion to new members. Only explicit recipient mark-"
            "read counts; not proof of viewing/comprehension or legal service. GET "
            "cannot mark another person read. Optional read=true/false."
        ),
        parameters=[OpenApiParameter("read", bool, description="Filter by explicit read state.")],
    ),
)
@method_decorator(never_cache, name="dispatch")
class NoticeReceiptListView(ListAPIView):
    serializer_class = NoticeReceiptSerializer
    schema_errors = {"get": {400: "Unknown/repeated query parameter or invalid read boolean."}}

    def get_queryset(self):
        return notices.receipts_for(
            user=self.request.user,
            organization_id=self.kwargs["organization_id"],
            notice_id=self.kwargs["notice_id"],
            params=self.request.query_params,
        )
