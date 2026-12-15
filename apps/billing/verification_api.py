"""Backend-only delegated settlement and full reconciliation for authorized organizations."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.accounts.serializers import StrictSerializer
from apps.integrations.service_api import ServiceAPIView
from apps.organizations.models import Organization

from .connection_api import PaymentStatusSerializer, purchase_output
from .models import ManualPayment, Order, PaymentAuthorization, SettlementClaim
from .payment_delegation import verify_delegated_payment
from .serializers import OrderSerializer


class PaymentVerificationInput(StrictSerializer):
    service_user_id = serializers.RegexField(r"\A[a-zA-Z0-9_.:-]{1,160}\Z", trim_whitespace=False)
    verification_id = serializers.UUIDField()
    settlement_reference = serializers.CharField(
        max_length=160, trim_whitespace=False, write_only=True
    )
    amount_irr = serializers.IntegerField(min_value=1, max_value=9223372036854775807)
    currency = serializers.ChoiceField(choices=["IRR"])
    bank_verified = serializers.BooleanField()

    def validate(self, attrs):
        if type(self.initial_data.get("amount_irr")) is not int:
            raise serializers.ValidationError({"amount_irr": "Integer JSON value required."})
        if self.initial_data.get("bank_verified") is not True:
            raise serializers.ValidationError({"bank_verified": "Explicit boolean true required."})
        return attrs


class VerificationRecordSerializer(serializers.Serializer):
    payment_id = serializers.UUIDField()
    source = serializers.ChoiceField(choices=["central", "service", "legacy"])
    confirmed_by_platform_user_id = serializers.UUIDField()
    source_service_user_id = serializers.CharField(allow_null=True)
    settlement_reference = serializers.CharField(help_text="Financial scope only; do not log.")
    amount_irr = serializers.IntegerField()
    currency = serializers.ChoiceField(choices=["IRR"])
    verified_at = serializers.DateTimeField()


class FinancialPurchaseSerializer(serializers.Serializer):
    order = OrderSerializer()
    payment = PaymentStatusSerializer()
    verification = VerificationRecordSerializer(allow_null=True)


class FinancialPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = FinancialPurchaseSerializer(many=True)


def financial_output(order):
    data = purchase_output(order)
    auth = PaymentAuthorization.objects.filter(order=order).first()
    legacy = None if auth else ManualPayment.objects.filter(order=order).first()
    record = auth or legacy
    data["verification"] = None
    if record:
        data["verification"] = {
            "payment_id": str(record.pk),
            "source": ("service" if auth.source_credential_id else "central") if auth else "legacy",
            "confirmed_by_platform_user_id": str(record.confirmed_by_id),
            "source_service_user_id": auth.source_service_user_id or None if auth else None,
            "settlement_reference": SettlementClaim.objects.get(order=order).reference,
            "amount_irr": order.amount_irr,
            "currency": "IRR",
            "verified_at": auth.verified_at if auth else legacy.confirmed_at,
        }
    return data


@method_decorator(sensitive_post_parameters(), name="dispatch")
class ServicePaymentVerificationView(ServiceAPIView):
    schema_errors = {
        "post": {
            409: "payment_reference_used, payment_conflict, verification_key_conflict, "
            "payment_mismatch, payment_registration_pending, order_not_pending.",
            503: "payment_signing_unavailable: durable verification was not committed.",
        }
    }

    @extend_schema(
        tags=["Service integration"],
        request=PaymentVerificationInput,
        responses=FinancialPurchaseSerializer,
        summary="Record a centrally delegated product financial approval",
        description=(
            "billing.verify_payment AND an explicit active approver grant for this product/org. "
            "The backend must authenticate its financial approver and verify bank settlement. "
            "Not a bank lookup. Stable verification_id, reference, amount and approver on retry. "
            "Shares global settlement claims with central approval; identical approval returns "
            "the original evidence, never another period. Does NOT register subscription. "
            "Financial response contains sensitive settlement reference: never log/cache."
        ),
    )
    def post(self, request, organization_id, order_id):
        data = PaymentVerificationInput(data=request.data)
        data.is_valid(raise_exception=True)
        order = verify_delegated_payment(
            credential_id=request.auth.pk,
            organization_id=organization_id,
            order_id=order_id,
            **data.validated_data,
        )
        # Verification is already committed. Re-read under the shared org lock so a
        # concurrent registration cannot produce a mixed order/payment response.
        with self.authorize(request, organization_id, "billing.verify_payment"):
            Organization.objects.select_for_update().get(pk=organization_id)
            order = Order.objects.select_related("offer").get(pk=order.pk)
            return Response(financial_output(order))

    @extend_schema(
        tags=["Service integration"],
        responses=FinancialPurchaseSerializer,
        summary="Recover central or delegated settlement evidence",
        description="billing.verify_payment and allowed organization. Read-only; no approval grant "
        "needed to reconcile. Reference is visible only in this financial API.",
    )
    def get(self, request, organization_id, order_id):
        with self.authorize(request, organization_id, "billing.verify_payment") as (credential, _):
            Organization.objects.select_for_update().get(pk=organization_id)
            order = get_object_or_404(
                Order.objects.select_related("offer"),
                pk=order_id,
                organization_id=organization_id,
                offer__product_id=credential.product_id,
            )
            return Response(financial_output(order))


class ServicePaymentVerificationListView(ServiceAPIView):
    allowed_query_params = frozenset({"page"})

    @extend_schema(
        tags=["Service integration"],
        responses=FinancialPageSerializer,
        parameters=[
            OpenApiParameter("page", int, description="Page number, 50 payments per page.")
        ],
        summary="Reconcile all central/delegated verified orders in this product/organization",
        description=(
            "billing.verify_payment. Includes central purchases unknown to product and historic "
            "paid orders without signed proof. Full paginated scan, NOT changes-since or a "
            "consistent snapshot. Poll periodically and rescan after reconnect; new approvals "
            "during pagination may require another full scan. Never log sensitive references."
        ),
    )
    def get(self, request, organization_id):
        with self.authorize(request, organization_id, "billing.verify_payment") as (credential, _):
            Organization.objects.select_for_update().get(pk=organization_id)
            orders = (
                Order.objects.filter(
                    Q(paymentauthorization__isnull=False) | Q(manualpayment__isnull=False),
                    organization_id=organization_id,
                    offer__product_id=credential.product_id,
                )
                .select_related("offer")
                .order_by("created_at", "pk")
            )
            pagination = PageNumberPagination()
            pagination.page_size = 50
            page = pagination.paginate_queryset(orders, request, view=self)
            return pagination.get_paginated_response([financial_output(order) for order in page])
