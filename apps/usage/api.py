from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors
from .serializers import LedgerSerializer, ReservationSerializer, WalletSerializer


@method_decorator(never_cache, name="dispatch")
class WalletView(APIView):
    schema_errors = {
        "get": {409: "credit_integrity_error: wallet requires operator reconciliation."}
    }

    @extend_schema(
        tags=["Usage"],
        summary="Read a product credit wallet snapshot",
        description=(
            "Active organization owner only; no staff bypass. Nonmonetary integer credits "
            "isolated by product. Balance minus unexpired reservations equals available. "
            "Snapshot is serialized with writers and timestamped as_of. Missing wallet 404, "
            "not implicitly created. No public allocation or debit API. Credits do not expire; "
            "holds cease blocking at expires_at even before cleanup runs."
        ),
        responses=WalletSerializer,
    )
    def get(self, request, organization_id, product_id):
        return Response(
            WalletSerializer(
                selectors.wallet_snapshot(
                    user=request.user, organization_id=organization_id, product_id=product_id
                )
            ).data
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Usage"],
        summary="List product credit ledger entries",
        description=(
            "Active organization owner only, same-tenant wallet required. Paginated 50 per page, "
            "newest ledger sequence first. Append-only service history: allocation positive, "
            "consumption negative, reservation/release/expiration zero. balance_after is settled "
            "balance at entry creation, not available balance or a currency. Operator and private "
            "allocation reference are never returned. No DELETE/PATCH or refund endpoint."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class LedgerListView(ListAPIView):
    serializer_class = LedgerSerializer

    def get_queryset(self):
        return selectors.ledger_for(user=self.request.user, **self.kwargs)


@extend_schema_view(
    get=extend_schema(
        tags=["Usage"],
        summary="List product credit reservations",
        description=(
            "Active organization owner only. Paginated 50 per page, newest first. effective_status "
            "reports expired at expires_at regardless of cleanup; stored status may still be held. "
            "Consumed amount is final and releases any remainder. Reservation UUID is not a "
            "credential; no browser mutation API exists. Idempotency keys are internal only."
        ),
    )
)
@method_decorator(never_cache, name="dispatch")
class ReservationListView(ListAPIView):
    serializer_class = ReservationSerializer

    def get_queryset(self):
        return selectors.reservations_for(user=self.request.user, **self.kwargs)
