"""Product-scoped manual purchases without a separate browser session at the platform."""

from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.integrations.connection_api import EmptyInput
from apps.integrations.models import UserServiceIdentity
from apps.integrations.service_api import ServiceAPIView
from config.exceptions import DomainError

from .models import Offer, Order, PaymentAuthorization
from .payment_proofs import public_keys
from .payment_services import apply_authorized_payment
from .serializers import OfferSerializer, OrderCreateSerializer, OrderSerializer
from .services import create_order, require_owner


class PaymentProofSerializer(serializers.Serializer):
    algorithm = serializers.ChoiceField(choices=["Ed25519"])
    key_id = serializers.CharField()
    claims = serializers.JSONField(
        help_text="Versioned, signed manual payment claims; see integration runbook."
    )
    signature = serializers.CharField()


class PaymentStatusSerializer(serializers.Serializer):
    state = serializers.ChoiceField(
        choices=["unverified", "verified_pending_registration", "registered"]
    )
    proof = PaymentProofSerializer(allow_null=True)
    applied_at = serializers.DateTimeField(allow_null=True)
    applied_revision = serializers.IntegerField(allow_null=True)


class PurchaseOutput(serializers.Serializer):
    order = OrderSerializer()
    payment = PaymentStatusSerializer()


class DelegatedOrderInput(OrderCreateSerializer):
    service_user_id = serializers.RegexField(r"\A[a-zA-Z0-9_.:-]{1,160}\Z", trim_whitespace=False)


def payment_status(order):
    authorization = PaymentAuthorization.objects.filter(order=order).first()
    if authorization is None:
        return {
            "state": "registered" if order.status == "paid" else "unverified",
            "proof": None,
            "applied_at": order.confirmed_at,
            "applied_revision": None,
        }
    return {
        "state": "registered" if authorization.applied_at else "verified_pending_registration",
        "proof": authorization.proof,
        "applied_at": authorization.applied_at,
        "applied_revision": authorization.applied_revision,
    }


def purchase_output(order):
    return {"order": OrderSerializer(order).data, "payment": payment_status(order)}


class ServicePlanView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Read this product's manual IRR plans",
        description=(
            "billing.read and allowed organization. At most 100 available plans; no "
            "other product terms returned. No checkout or automatic bank debit."
        ),
        responses=OfferSerializer(many=True),
    )
    def get(self, request, organization_id):
        with self.authorize(request, organization_id, "billing.read") as (credential, _):
            offers = list(
                Offer.objects.filter(
                    product_id=credential.product_id, is_available=True
                ).prefetch_related("features")[:101]
            )
            if len(offers) > 100:
                raise DomainError("too_many_plans", "Operator must reduce available product plans.")
            return Response(OfferSerializer(offers, many=True).data)


class ServiceOrderCreateView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Create a delegated manual-payment order",
        description=(
            "billing.write; backend asserts the authenticated local user's mapped "
            "subject. Central user must be active organization OWNER. Price/currency "
            "are server-owned. Same organization/idempotency key and offer returns same "
            "order; no payment asserted by this API."
        ),
        request=DelegatedOrderInput,
        responses={201: PurchaseOutput},
    )
    def post(self, request, organization_id):
        with self.authorize(request, organization_id, "billing.write") as (credential, _):
            data = DelegatedOrderInput(data=request.data)
            data.is_valid(raise_exception=True)
            params = dict(data.validated_data)
            link = get_object_or_404(
                UserServiceIdentity.objects.select_related("user"),
                product_id=credential.product_id,
                external_id=params.pop("service_user_id"),
                user__is_active=True,
            )
            # Prevent cross-product terms even when a key is replayed.
            get_object_or_404(Offer, pk=params["offer_id"], product_id=credential.product_id)
            order = create_order(actor=link.user, organization_id=organization_id, **params)
            return Response(purchase_output(order), status=201)


class ServiceOrderDetailView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Recover purchase and signed verification status",
        description=(
            "billing.read; product and organization are credential-bound. unverified "
            "has no activation proof. Legacy paid orders without detached proof remain "
            "registered but do not fabricate a proof. Includes pending verified "
            "evidence even if commercial registration failed."
        ),
        responses=PurchaseOutput,
    )
    def get(self, request, organization_id, order_id):
        with self.authorize(request, organization_id, "billing.read") as (credential, _):
            order = get_object_or_404(
                Order.objects.select_related("offer"),
                pk=order_id,
                organization_id=organization_id,
                offer__product_id=credential.product_id,
            )
            return Response(purchase_output(order))


class ServicePaymentRegisterView(ServiceAPIView):
    @extend_schema(
        tags=["Service integration"],
        summary="Register an already verified manual payment",
        description=(
            "billing.write; no browser payment-success flag or uploaded receipt is "
            "accepted. Requires durable operator verification. Exact retries cannot add "
            "another period. Pending verification is 409. Period is fixed at "
            "verification, not recomputed on retry."
        ),
        request=EmptyInput,
        responses=PurchaseOutput,
    )
    def post(self, request, organization_id, order_id):
        with self.authorize(request, organization_id, "billing.write") as (credential, _):
            data = EmptyInput(data=request.data)
            data.is_valid(raise_exception=True)
            order = get_object_or_404(
                Order,
                pk=order_id,
                organization_id=organization_id,
                offer__product_id=credential.product_id,
            )
            if not PaymentAuthorization.objects.filter(order=order).exists():
                raise DomainError("payment_not_verified", "Manual payment has not been verified.")
            apply_authorized_payment(organization_id=organization_id, order_id=order_id)
            order.refresh_from_db()
            return Response(purchase_output(order))


class BrowserPaymentStatusView(APIView):
    @method_decorator(never_cache)
    @extend_schema(
        tags=["Billing"],
        summary="Read detached manual-payment verification",
        description=(
            "Session-authenticated active organization owner only. Additive endpoint; "
            "old order response is unchanged. No payment verification is performed by "
            "GET."
        ),
        responses=PaymentStatusSerializer,
    )
    def get(self, request, organization_id, order_id):
        require_owner(user=request.user, organization_id=organization_id)
        order = get_object_or_404(Order, pk=order_id, organization_id=organization_id)
        return Response(payment_status(order))


class PublicKeySerializer(serializers.Serializer):
    kid = serializers.CharField()
    kty = serializers.CharField()
    crv = serializers.CharField()
    alg = serializers.CharField()
    use = serializers.CharField()
    x = serializers.CharField()


class PaymentKeysSerializer(serializers.Serializer):
    keys = PublicKeySerializer(many=True)


class PaymentPublicKeysView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @method_decorator(never_cache)
    @extend_schema(
        tags=["Billing"],
        summary="Discover payment authorization verification keys",
        description=(
            "Public Ed25519 keys ONLY, not an OIDC issuer or login JWKS. Pin expected "
            "issuer and use trusted HTTPS. Retain public keys for outstanding receipts "
            "during rotation. Empty when unconfigured; signing is then unavailable."
        ),
        responses=PaymentKeysSerializer,
        auth=[],
    )
    def get(self, request):
        return Response(
            {
                "keys": [
                    {
                        "kid": kid,
                        "kty": "OKP",
                        "crv": "Ed25519",
                        "alg": "EdDSA",
                        "use": "sig",
                        "x": key,
                    }
                    for kid, key in public_keys().items()
                ]
            }
        )
