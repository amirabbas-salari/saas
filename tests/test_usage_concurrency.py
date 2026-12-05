from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.utils import timezone

from apps.organizations.services import create_organization
from apps.usage.models import LedgerEntry, Reservation, Wallet
from apps.usage.selectors import verify_wallet
from apps.usage.services import (
    ProductConsumer,
    allocate_credits,
    consume_credits,
    expire_reservations,
    release_credits,
    reserve_credits,
)
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("credit writer concurrency requires PostgreSQL row locks")


def parallel(functions):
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
        futures = [pool.submit(execute, fn) for fn in functions]
        return [future.result(timeout=25) for future in futures]


@pytest.fixture
def wallet(org, feature, platform_operator):
    return allocate_credits(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        amount=100,
        reference="initial",
    ).wallet


def reserve(wallet, amount=80, key=None):
    return reserve_credits(
        consumer=ProductConsumer(wallet.product_id),
        organization_id=wallet.organization_id,
        amount=amount,
        idempotency_key=key or uuid4(),
        expires_at=timezone.now() + timedelta(minutes=5),
    )


def commit(wallet, reservation, amount=80):
    return consume_credits(
        consumer=ProductConsumer(wallet.product_id),
        organization_id=wallet.organization_id,
        reservation_id=reservation.pk,
        amount=amount,
    )


def release(wallet, reservation):
    return release_credits(
        consumer=ProductConsumer(wallet.product_id),
        organization_id=wallet.organization_id,
        reservation_id=reservation.pk,
    )


def verify(wallet):
    return verify_wallet(organization_id=wallet.organization_id, product_id=wallet.product_id)


def test_competing_reserves_cannot_overspend(wallet):
    results = parallel([lambda: reserve(wallet), lambda: reserve(wallet)])
    assert results.count("insufficient_credits") == 1
    assert Reservation.objects.count() == 1
    assert verify(wallet)["available"] == 20


def test_duplicate_reserve_is_one_hold(wallet):
    key, expiry = uuid4(), timezone.now() + timedelta(minutes=5)

    def create():
        return reserve_credits(
            consumer=ProductConsumer(wallet.product_id),
            organization_id=wallet.organization_id,
            amount=80,
            idempotency_key=key,
            expires_at=expiry,
        )

    results = parallel([create, create])
    assert results[0].pk == results[1].pk
    assert LedgerEntry.objects.filter(kind="reservation").count() == 1
    assert verify(wallet)["reserved"] == 80


def test_duplicate_commit_is_one_debit(wallet):
    reservation = reserve(wallet)
    results = parallel([lambda: commit(wallet, reservation)] * 2)
    assert all(result.status == "consumed" for result in results)
    assert LedgerEntry.objects.filter(kind="consumption").count() == 1
    assert verify(wallet)["balance"] == 20


def test_commit_and_release_only_one_wins(wallet):
    reservation = reserve(wallet)
    results = parallel([lambda: commit(wallet, reservation), lambda: release(wallet, reservation)])
    reservation.refresh_from_db()
    assert results.count("reservation_closed") == 1
    assert verify(wallet)["balance"] == (20 if reservation.status == "consumed" else 100)
    assert verify(wallet)["reserved"] == 0


def test_simultaneous_allocations_do_not_lose_balance(wallet, platform_operator):
    def allocate(reference):
        return allocate_credits(
            actor=get_user_model().objects.get(pk=platform_operator.pk),
            organization_id=wallet.organization_id,
            product_id=wallet.product_id,
            amount=10,
            reference=reference,
        )

    parallel([lambda: allocate("add-a"), lambda: allocate("add-b")])
    assert verify(wallet)["balance"] == 120


def test_global_reference_race_does_not_mint_in_both_tenants(wallet, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")

    def allocate(org_id):
        return allocate_credits(
            actor=get_user_model().objects.get(pk=platform_operator.pk),
            organization_id=org_id,
            product_id=wallet.product_id,
            amount=10,
            reference="global-ref",
        )

    insertion = Barrier(2)
    original = LedgerEntry.objects.create

    def competing_insert(**kwargs):
        insertion.wait(timeout=10)
        return original(**kwargs)

    with patch("apps.usage.services.LedgerEntry.objects.create", side_effect=competing_insert):
        results = parallel([lambda: allocate(wallet.organization_id), lambda: allocate(other.pk)])
    assert results.count("allocation_reference_conflict") == 1
    assert sum(Wallet.objects.values_list("balance", flat=True)) == 110
    assert LedgerEntry.objects.filter(allocation_reference="global-ref").count() == 1
    for instance in Wallet.objects.all():
        verify(instance)


def test_two_cleanup_workers_append_one_expiration(wallet):
    reservation = reserve(wallet)
    with patch("django.utils.timezone.now", return_value=reservation.expires_at):
        parallel([lambda: expire_reservations(limit=1)] * 2)
    assert LedgerEntry.objects.filter(kind="expiration").count() == 1
    assert verify(wallet)["available"] == 100


def test_duplicate_allocation_does_not_create_extra_credits(wallet, platform_operator):
    def allocate():
        return allocate_credits(
            actor=get_user_model().objects.get(pk=platform_operator.pk),
            organization_id=wallet.organization_id,
            product_id=wallet.product_id,
            amount=20,
            reference="same-topup",
        )

    results = parallel([allocate, allocate])
    assert results[0].pk == results[1].pk
    assert verify(wallet)["balance"] == 120
    assert LedgerEntry.objects.count() == 2
