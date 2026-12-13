import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections

from apps.billing.models import ManualPayment, Order, SettlementClaim, Subscription
from apps.billing.services import cancel_order, confirm_manual_payment, create_order, publish_offer
from apps.entitlements.models import FeatureGrant
from apps.integrations.models import OutboxEvent
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def parallel(functions):
    if connection.vendor != "postgresql":
        pytest.skip("financial race correctness requires PostgreSQL")
    barrier = Barrier(2)

    def execute(function):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return function()
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute, function) for function in functions]
        return [future.result(timeout=25) for future in futures]


@pytest.fixture
def offer(platform_operator, feature):
    return publish_offer(
        actor=platform_operator,
        product_id=feature.product_id,
        code="monthly",
        name="Monthly",
        amount_irr=100000,
        seat_limit=2,
        feature_ids=[feature.pk],
    )


def make_order(owner, org, offer):
    return create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )


def pay(order, operator_id, reference):
    return confirm_manual_payment(
        actor=get_user_model().objects.get(pk=operator_id),
        organization_id=order.organization_id,
        order_id=order.pk,
        settlement_reference=reference,
        amount_irr=order.amount_irr,
        currency="IRR",
    )


def test_duplicate_confirmation_activates_one_period(owner, org, offer, platform_operator):
    order = make_order(owner, org, offer)
    results = parallel([lambda: pay(order, platform_operator.pk, "same-reference")] * 2)
    assert results[0].period_end == results[1].period_end
    assert (
        ManualPayment.objects.count()
        == Subscription.objects.count()
        == FeatureGrant.objects.count()
        == 1
    )
    assert OutboxEvent.objects.filter(event_type="billing.payment_confirmed").count() == 1


def test_two_payments_extend_serially_without_lost_month(owner, org, offer, platform_operator):
    first, second = make_order(owner, org, offer), make_order(owner, org, offer)
    results = parallel(
        [
            lambda: pay(first, platform_operator.pk, "ref-a"),
            lambda: pay(second, platform_operator.pk, "ref-b"),
        ]
    )
    results.sort(key=lambda order: order.period_start)
    assert results[0].period_end == results[1].period_start
    assert Subscription.objects.get().ends_at == results[1].period_end
    assert FeatureGrant.objects.get().ends_at == results[1].period_end
    assert ManualPayment.objects.count() == 2


def test_settlement_reference_race_across_tenants(owner, org, outsider, offer, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    first, second = make_order(owner, org, offer), make_order(outsider, other, offer)
    insertion_barrier = Barrier(2)
    # Global uniqueness now lives at the common legacy/detached claim boundary.
    original_create = SettlementClaim.objects.create

    def competing_create(**kwargs):
        insertion_barrier.wait(timeout=10)
        return original_create(**kwargs)

    with patch(
        "apps.billing.payment_services.SettlementClaim.objects.create", side_effect=competing_create
    ):
        results = parallel(
            [
                lambda: pay(first, platform_operator.pk, "global-ref"),
                lambda: pay(second, platform_operator.pk, "global-ref"),
            ]
        )
    assert results.count("payment_reference_used") == 1
    assert (
        ManualPayment.objects.count()
        == Subscription.objects.count()
        == FeatureGrant.objects.count()
        == 1
    )
    assert Order.objects.filter(status="pending").count() == 1


def test_cancel_and_payment_serialize(owner, org, offer, platform_operator):
    order = make_order(owner, org, offer)

    def cancel():
        return cancel_order(
            actor=get_user_model().objects.get(pk=owner.pk),
            organization_id=org.pk,
            order_id=order.pk,
        )

    results = parallel([lambda: pay(order, platform_operator.pk, "bank-ref"), cancel])
    order.refresh_from_db()
    if order.status == "paid":
        assert "order_already_paid" in results
        assert ManualPayment.objects.count() == FeatureGrant.objects.count() == 1
    else:
        assert "order_cancelled" in results and order.status == "cancelled"
        assert not ManualPayment.objects.exists() and not FeatureGrant.objects.exists()


def test_order_idempotency_under_concurrent_requests(owner, org, offer):
    key = uuid.uuid4()

    def create():
        return create_order(
            actor=get_user_model().objects.get(pk=owner.pk),
            organization_id=org.pk,
            offer_id=offer.pk,
            idempotency_key=key,
        )

    results = parallel([create, create])
    assert results[0].pk == results[1].pk and Order.objects.count() == 1
