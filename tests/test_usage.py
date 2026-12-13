from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.audit.models import AuditEntry
from apps.catalog.models import Product
from apps.integrations.models import OutboxEvent
from apps.organizations.services import create_organization
from apps.usage.models import LedgerEntry, Reservation, Wallet
from apps.usage.selectors import wallet_snapshot
from apps.usage.services import (
    MAX_CREDITS,
    ProductConsumer,
    allocate_credits,
    consume_credits,
    expire_reservations,
    release_credits,
    reserve_credits,
)
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


@pytest.fixture
def wallet(org, feature, platform_operator):
    return allocate_credits(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        amount=100,
        reference="allocation-1",
    ).wallet


@pytest.fixture
def consumer(feature):
    return ProductConsumer(feature.product_id)


def reserve(wallet, consumer, amount=50, **changes):
    params = dict(
        consumer=consumer,
        organization_id=wallet.organization_id,
        amount=amount,
        idempotency_key=uuid4(),
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return reserve_credits(**(params | changes))


def consume(reservation, consumer, amount=30):
    return consume_credits(
        consumer=consumer,
        organization_id=reservation.wallet.organization_id,
        reservation_id=reservation.pk,
        amount=amount,
    )


def release(reservation, consumer):
    return release_credits(
        consumer=consumer,
        organization_id=reservation.wallet.organization_id,
        reservation_id=reservation.pk,
    )


def snapshot(wallet, owner):
    return wallet_snapshot(
        user=owner, organization_id=wallet.organization_id, product_id=wallet.product_id
    )


def test_allocation_idempotent_and_ledger_reconciles(wallet, platform_operator, owner):
    before = OutboxEvent.objects.count()
    entry = allocate_credits(
        actor=platform_operator,
        organization_id=wallet.organization_id,
        product_id=wallet.product_id,
        amount=100,
        reference="allocation-1",
    )
    assert entry.wallet_id == wallet.pk and OutboxEvent.objects.count() == before
    assert (
        Wallet.objects.get().balance
        == LedgerEntry.objects.aggregate(total=Sum("delta"))["total"]
        == 100
    )
    assert snapshot(wallet, owner)["available"] == 100


@pytest.mark.parametrize("amount", [0, -1, True, False, "1", 1.2, MAX_CREDITS + 1, None])
def test_invalid_allocation_amount(org, feature, platform_operator, amount):
    with pytest.raises(DomainError):
        allocate_credits(
            actor=platform_operator,
            organization_id=org.pk,
            product_id=feature.product_id,
            amount=amount,
            reference="bad",
        )
    assert not Wallet.objects.exists() and not LedgerEntry.objects.exists()


@pytest.mark.parametrize("reference", ["", " a", "a ", "a\n", "a\x00", "x" * 161, None])
def test_invalid_reference(org, feature, platform_operator, reference):
    with pytest.raises(DomainError):
        allocate_credits(
            actor=platform_operator,
            organization_id=org.pk,
            product_id=feature.product_id,
            amount=10,
            reference=reference,
        )
    assert not Wallet.objects.exists()


def test_allocation_overflow_atomic(wallet, platform_operator):
    with pytest.raises(DomainError) as exc:
        allocate_credits(
            actor=platform_operator,
            organization_id=wallet.organization_id,
            product_id=wallet.product_id,
            amount=MAX_CREDITS,
            reference="overflow",
        )
    assert exc.value.code == "credit_overflow"
    wallet.refresh_from_db()
    assert wallet.balance == 100 and LedgerEntry.objects.count() == 1


@pytest.mark.parametrize("kind", ["owner", "staff", "nonstaff_permission", "inactive", "anonymous"])
def test_operator_boundary(wallet, owner, kind):
    actor = owner
    if kind == "staff":
        owner.is_staff = True
        owner.save()
    if kind == "nonstaff_permission":
        owner.user_permissions.add(Permission.objects.get(codename="allocate_credits"))
    if kind == "inactive":
        owner.is_staff = owner.is_superuser = True
        owner.is_active = False
        owner.save()
    if kind == "anonymous":
        actor = AnonymousUser()
    with pytest.raises(PermissionDenied):
        allocate_credits(
            actor=actor,
            organization_id=wallet.organization_id,
            product_id=wallet.product_id,
            amount=5,
            reference="no",
        )


def test_delegated_staff_can_allocate_without_tenant_membership(wallet, outsider):
    outsider.is_staff = True
    outsider.save()
    outsider.user_permissions.add(Permission.objects.get(codename="allocate_credits"))
    allocate_credits(
        actor=outsider,
        organization_id=wallet.organization_id,
        product_id=wallet.product_id,
        amount=1,
        reference="staff",
    )
    wallet.refresh_from_db()
    assert wallet.balance == 101


def test_reference_conflict_amount_product_and_tenant(wallet, platform_operator, outsider):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    product = Product.objects.create(code="other", name="Other")
    for org_id, product_id, amount in [
        (wallet.organization_id, wallet.product_id, 99),
        (other.pk, wallet.product_id, 100),
        (wallet.organization_id, product.pk, 100),
    ]:
        with pytest.raises(DomainError) as exc:
            allocate_credits(
                actor=platform_operator,
                organization_id=org_id,
                product_id=product_id,
                amount=amount,
                reference="allocation-1",
            )
        assert exc.value.code == "allocation_reference_conflict"
    assert Wallet.objects.count() == 1


def test_reserve_consume_partial_and_retry(wallet, consumer, owner):
    reservation = reserve(wallet, consumer, 80)
    assert snapshot(wallet, owner)["available"] == 20
    assert LedgerEntry.objects.get(kind="reservation").delta == 0
    consumed = consume(reservation, consumer, 30)
    assert consumed.status == "consumed"
    data = snapshot(wallet, owner)
    assert (data["balance"], data["reserved"], data["available"]) == (70, 0, 70)
    count = LedgerEntry.objects.count()
    assert consume(reservation, consumer, 30).pk == reservation.pk
    assert LedgerEntry.objects.count() == count
    assert LedgerEntry.objects.aggregate(total=Sum("delta"))["total"] == 70
    with pytest.raises(DomainError):
        consume(reservation, consumer, 31)
    with pytest.raises(DomainError):
        release(reservation, consumer)


def test_reservation_retry_exact_parameters_and_no_resurrection(wallet, consumer):
    key, expiry = uuid4(), timezone.now() + timedelta(minutes=10)
    first = reserve(wallet, consumer, 40, idempotency_key=key, expires_at=expiry)
    assert reserve(wallet, consumer, 40, idempotency_key=key, expires_at=expiry).pk == first.pk
    release(first, consumer)
    assert (
        reserve(wallet, consumer, 40, idempotency_key=key, expires_at=expiry).status == "released"
    )
    for changes in ({"amount": 41}, {"expires_at": expiry + timedelta(seconds=1)}):
        with pytest.raises(DomainError) as exc:
            reserve(
                wallet,
                consumer,
                **({"amount": 40, "idempotency_key": key, "expires_at": expiry} | changes),
            )
        assert exc.value.code == "reservation_key_conflict"


def test_release_idempotent(wallet, consumer, owner):
    reservation = reserve(wallet, consumer)
    for _ in range(2):
        assert release(reservation, consumer).status == "released"
    assert snapshot(wallet, owner)["available"] == 100
    assert LedgerEntry.objects.filter(kind="release").count() == 1
    with pytest.raises(DomainError):
        consume(reservation, consumer)


def test_insufficient_and_excess_commit(wallet, consumer):
    first = reserve(wallet, consumer, 80)
    with pytest.raises(DomainError) as exc:
        reserve(wallet, consumer, 21)
    assert exc.value.code == "insufficient_credits"
    with pytest.raises(DomainError) as exc:
        consume(first, consumer, 81)
    assert exc.value.code == "reservation_amount_exceeded"
    assert Reservation.objects.count() == 1 and Wallet.objects.get().balance == 100


@pytest.mark.parametrize("amount", [0, -1, True, "1", MAX_CREDITS + 1])
def test_invalid_reserve_and_consume_amount(wallet, consumer, amount):
    with pytest.raises(DomainError):
        reserve(wallet, consumer, amount)
    first = reserve(wallet, consumer)
    with pytest.raises(DomainError):
        consume(first, consumer, amount)


@pytest.mark.parametrize("delta", [-1, 0, 0.5, 7 * 86400 + 60])
def test_invalid_reservation_deadlines(wallet, consumer, delta):
    with pytest.raises(DomainError):
        reserve(wallet, consumer, expires_at=timezone.now() + timedelta(seconds=delta))
    assert not Reservation.objects.exists()


def test_naive_deadline_and_string_key_rejected(wallet, consumer):
    with pytest.raises(DomainError):
        reserve(wallet, consumer, expires_at=timezone.now().replace(tzinfo=None))
    with pytest.raises(DomainError):
        reserve(wallet, consumer, idempotency_key=str(uuid4()))


def test_expired_hold_never_blocks_even_before_cleanup(wallet, consumer, owner):
    first = reserve(wallet, consumer, 100)
    at = first.expires_at
    with patch("django.utils.timezone.now", return_value=at):
        assert snapshot(wallet, owner)["available"] == 100
        with pytest.raises(DomainError) as exc:
            consume(first, consumer)
        assert exc.value.code == "reservation_expired"
        second = reserve(wallet, consumer, 100)
        assert snapshot(wallet, owner)["available"] == 0
        assert expire_reservations(limit=1) == 1
        assert expire_reservations(limit=1) == 0
        assert release(first, consumer).status == "expired"
    assert Reservation.objects.get(pk=second.pk).status == "held"
    assert LedgerEntry.objects.filter(kind="expiration").count() == 1
    assert Wallet.objects.get().balance == 100


def test_missing_wallet_not_created_by_consumer(org, consumer):
    with pytest.raises(Http404):
        reserve_credits(
            consumer=consumer,
            organization_id=org.pk,
            amount=1,
            idempotency_key=uuid4(),
            expires_at=timezone.now() + timedelta(minutes=1),
        )
    assert not Wallet.objects.exists()


def test_product_and_tenant_scope(wallet, consumer, outsider, platform_operator):
    first = reserve(wallet, consumer)
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    different = ProductConsumer(uuid4())
    for identity, org_id in ((different, wallet.organization_id), (consumer, other.pk)):
        with pytest.raises(Http404):
            consume_credits(
                consumer=identity, organization_id=org_id, reservation_id=first.pk, amount=1
            )
        with pytest.raises(Http404):
            release_credits(consumer=identity, organization_id=org_id, reservation_id=first.pk)
    with pytest.raises(PermissionDenied):
        reserve(wallet, str(consumer.product_id))
    with pytest.raises(ValueError):
        ProductConsumer(str(consumer.product_id))


@pytest.mark.parametrize(
    "operation", ["allocation", "reservation", "consumption", "release", "expiration"]
)
def test_outbox_failure_rolls_back_whole_operation(wallet, consumer, platform_operator, operation):
    first = reserve(wallet, consumer)
    count, audits = LedgerEntry.objects.count(), AuditEntry.objects.count()

    def perform():
        if operation == "allocation":
            return allocate_credits(
                actor=platform_operator,
                organization_id=wallet.organization_id,
                product_id=wallet.product_id,
                amount=10,
                reference="rollback",
            )
        if operation == "reservation":
            return reserve(wallet, consumer, 1)
        if operation == "consumption":
            return consume(first, consumer, 10)
        return release(first, consumer)

    at = first.expires_at if operation == "expiration" else timezone.now()
    with (
        patch("django.utils.timezone.now", return_value=at),
        patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError),
    ):
        with pytest.raises(RuntimeError):
            perform()
    assert LedgerEntry.objects.count() == count and AuditEntry.objects.count() == audits
    assert Wallet.objects.get().balance == 100
    assert Reservation.objects.get().status == "held"


def test_api_snapshot_ledger_reservations_no_private_data(client, wallet, consumer):
    first = reserve(wallet, consumer)
    args = [wallet.organization_id, wallet.product_id]
    response = client.get(reverse("usage-wallet", args=args))
    assert response.status_code == 200 and response.data["available"] == 50
    assert "no-store" in response["Cache-Control"]
    response = client.get(reverse("usage-ledger", args=args))
    assert response.status_code == 200 and response.data["count"] == 2
    assert "allocation-1" not in response.content.decode()
    assert "actor" not in response.content.decode()
    with patch("django.utils.timezone.now", return_value=first.expires_at):
        response = client.get(reverse("usage-reservations", args=args))
    assert response.data["results"][0]["effective_status"] == "expired"
    assert response.data["results"][0]["status"] == "held"
    assert "idempotency_key" not in response.content.decode()
    for name in ("usage-wallet", "usage-ledger", "usage-reservations"):
        assert client.post(reverse(name, args=args), {"balance": 999}).status_code == 405


@pytest.mark.parametrize("who", ["anonymous", "member", "admin", "inactive", "outsider", "staff"])
def test_read_permission_no_staff_bypass(
    client, wallet, member, membership, outsider, platform_operator, who
):
    actor = {"anonymous": None, "outsider": outsider, "staff": platform_operator}.get(who, member)
    if who == "admin":
        membership.role = "admin"
        membership.save()
    if who == "inactive":
        membership.is_active = False
        membership.save()
    client.force_authenticate(actor)
    expected = 403 if who in {"anonymous", "member", "admin"} else 404
    for name in ("usage-wallet", "usage-ledger", "usage-reservations"):
        response = client.get(reverse(name, args=[wallet.organization_id, wallet.product_id]))
        assert response.status_code == expected
        assert "no-store" in response["Cache-Control"]


def test_database_guards(wallet, consumer):
    first = reserve(wallet, consumer)
    for changes in ({"balance": -1},):
        with pytest.raises(IntegrityError), transaction.atomic():
            Wallet.objects.filter(pk=wallet.pk).update(**changes)
    for changes in ({"status": "consumed"}, {"amount": 0}, {"status": "oops"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Reservation.objects.filter(pk=first.pk).update(**changes)


def test_cli_allocation_and_expiration(org, feature, owner, platform_operator):
    output = StringIO()
    args = [
        "--organization",
        str(org.pk),
        "--product",
        str(feature.product_id),
        "--amount",
        "20",
        "--reference",
        "cli-reference",
    ]
    with pytest.raises(CommandError):
        call_command("allocate_credits", "--operator", owner.username, *args, stdout=output)
    for _ in range(2):
        call_command(
            "allocate_credits", "--operator", platform_operator.username, *args, stdout=output
        )
    assert LedgerEntry.objects.count() == 1
    assert "cli-reference" not in output.getvalue()
    call_command("expire_credit_reservations", "--limit", "1", stdout=output)
    with pytest.raises(CommandError):
        call_command("expire_credit_reservations", "--limit", "0", stdout=output)


def test_reconciliation_and_tamper_detection(wallet, consumer):
    from apps.usage.selectors import verify_wallet

    first = reserve(wallet, consumer)
    consume(first, consumer, 20)

    def verify():
        return verify_wallet(organization_id=wallet.organization_id, product_id=wallet.product_id)

    assert verify()["balance"] == 80
    Wallet.objects.filter(pk=wallet.pk).update(balance=81)
    with pytest.raises(DomainError) as exc:
        verify()
    assert exc.value.code == "credit_integrity_error"
    Wallet.objects.filter(pk=wallet.pk).update(balance=80)
    LedgerEntry.objects.filter(kind="consumption").update(balance_after=79)
    with pytest.raises(DomainError):
        verify()


def test_cleanup_bounded_and_invalid_limits(wallet, consumer):
    reservations = [reserve(wallet, consumer, 10) for _ in range(3)]
    with patch("django.utils.timezone.now", return_value=max(r.expires_at for r in reservations)):
        assert expire_reservations(limit=2) == 2
        assert expire_reservations(limit=2) == 1
    assert LedgerEntry.objects.filter(kind="expiration").count() == 3
    for limit in (0, -1, True, 5001, "1"):
        with pytest.raises(DomainError):
            expire_reservations(limit=limit)


def test_independent_product_balances(wallet, platform_operator, consumer, owner):
    other = Product.objects.create(code="other", name="Other")
    allocate_credits(
        actor=platform_operator,
        organization_id=wallet.organization_id,
        product_id=other.pk,
        amount=200,
        reference="other-product",
    )
    reserve(wallet, consumer, 100)
    assert snapshot(wallet, owner)["available"] == 0
    other_snapshot = wallet_snapshot(
        user=owner, organization_id=wallet.organization_id, product_id=other.pk
    )
    assert other_snapshot["balance"] == other_snapshot["available"] == 200


def test_ledger_pagination_stable_sequence(client, wallet, platform_operator):
    for index in range(51):
        allocate_credits(
            actor=platform_operator,
            organization_id=wallet.organization_id,
            product_id=wallet.product_id,
            amount=1,
            reference=f"pagination-{index}",
        )
    url = reverse("usage-ledger", args=[wallet.organization_id, wallet.product_id])
    response = client.get(url)
    assert response.data["count"] == 52 and len(response.data["results"]) == 50
    assert response.data["results"][0]["sequence"] == 52
    response = client.get(url, {"page": 2})
    assert [row["sequence"] for row in response.data["results"]] == [2, 1]


def test_credit_consumption_not_a_commercial_access_bypass(wallet, consumer, owner):
    from apps.entitlements.services import organization_has_feature

    consume(reserve(wallet, consumer), consumer, 10)
    assert not organization_has_feature(
        organization_id=wallet.organization_id,
        product_code="hiflow",
        feature_code="projects",
    )


def test_verifier_detects_missing_reservation_terminal_entry(wallet, consumer):
    from apps.usage.selectors import verify_wallet

    first = reserve(wallet, consumer)
    release(first, consumer)
    # Consistent direct model edits can evade DB row-level constraints, not reconciliation.
    Reservation.objects.filter(pk=first.pk).update(status="held", closed_at=None)
    with pytest.raises(DomainError) as exc:
        verify_wallet(organization_id=wallet.organization_id, product_id=wallet.product_id)
    assert exc.value.code == "credit_integrity_error"


def test_zero_and_max_credit_integer_boundary(org, feature, platform_operator, owner):
    wallet = allocate_credits(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        amount=MAX_CREDITS,
        reference="max-int",
    ).wallet
    identity = ProductConsumer(wallet.product_id)
    hold = reserve(wallet, identity, MAX_CREDITS)
    assert snapshot(wallet, owner)["available"] == 0
    consume(hold, identity, MAX_CREDITS)
    assert snapshot(wallet, owner)["balance"] == 0
    with pytest.raises(DomainError):
        reserve(wallet, identity, 1)


def test_reservation_terminal_replay_after_expiry(wallet, consumer):
    first = reserve(wallet, consumer)
    consume(first, consumer, 20)
    with patch("django.utils.timezone.now", return_value=first.expires_at + timedelta(days=1)):
        assert consume(first, consumer, 20).status == "consumed"
        assert (
            reserve(
                wallet,
                consumer,
                50,
                idempotency_key=first.idempotency_key,
                expires_at=first.expires_at,
            ).status
            == "consumed"
        )
    assert LedgerEntry.objects.filter(kind="consumption").count() == 1


def test_verify_command_has_no_mutation(wallet):
    output = StringIO()
    count = OutboxEvent.objects.count()
    call_command(
        "verify_credit_wallet",
        "--organization",
        str(wallet.organization_id),
        "--product",
        str(wallet.product_id),
        stdout=output,
    )
    assert '"balance": 100' in output.getvalue()
    assert OutboxEvent.objects.count() == count


def test_owner_in_another_org_cannot_read_foreign_wallet(client, wallet, owner, platform_operator):
    other = create_organization(actor=platform_operator, owner=owner, name="Other")
    for name in ("usage-wallet", "usage-ledger", "usage-reservations"):
        assert client.get(reverse(name, args=[other.pk, wallet.product_id])).status_code == 404


def test_usage_models_not_editable_from_admin():
    from django.contrib import admin

    from config.admin import OperationalRecordAdmin

    assert all(
        isinstance(admin.site._registry[model], OperationalRecordAdmin)
        for model in (Wallet, Reservation, LedgerEntry)
    )


@pytest.mark.parametrize("seconds", [1, 7 * 86400])
def test_reservation_deadline_inclusive_limits(wallet, consumer, seconds):
    at = timezone.now()
    with patch("django.utils.timezone.now", return_value=at):
        assert (
            reserve(wallet, consumer, expires_at=at + timedelta(seconds=seconds)).status == "held"
        )


def test_ledger_sequence_exhaustion_rolls_back(wallet, consumer):
    Wallet.objects.filter(pk=wallet.pk).update(sequence=MAX_CREDITS)
    with pytest.raises(DomainError) as exc:
        reserve(wallet, consumer)
    assert exc.value.code == "credit_sequence_overflow"
    assert not Reservation.objects.exists()
    assert LedgerEntry.objects.count() == 1


def test_database_cannot_store_consumed_with_null_amount(wallet, consumer):
    first = reserve(wallet, consumer)
    with pytest.raises(IntegrityError), transaction.atomic():
        Reservation.objects.filter(pk=first.pk).update(status="consumed", closed_at=timezone.now())
