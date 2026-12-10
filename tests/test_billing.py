import uuid
from datetime import datetime, timedelta
from datetime import timezone as tz
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import Http404
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.billing.models import ManualPayment, Offer, OfferPublication, Order, Subscription
from apps.billing.services import (
    cancel_order,
    confirm_manual_payment,
    create_order,
    next_month,
    publish_offer,
    set_offer_availability,
)
from apps.catalog.models import Feature, Product
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.services import organization_has_feature, revoke_grant
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Membership
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


@pytest.fixture
def offer_params(feature):
    return dict(
        product_id=feature.product_id,
        code="hiflow-monthly-v1",
        name="Monthly",
        amount_irr=1200000,
        seat_limit=5,
        feature_ids=[feature.pk],
    )


@pytest.fixture
def offer(platform_operator, offer_params):
    return publish_offer(actor=platform_operator, **offer_params)


@pytest.fixture
def order(owner, org, offer):
    return create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )


def pay(order, operator, reference="bank-settlement-1"):
    return confirm_manual_payment(
        actor=operator,
        organization_id=order.organization_id,
        order_id=order.pk,
        amount_irr=order.amount_irr,
        currency="IRR",
        settlement_reference=reference,
    )


def test_plan_immutable_idempotent_and_no_grants(platform_operator, offer_params, offer):
    assert publish_offer(actor=platform_operator, **offer_params).pk == offer.pk
    assert OfferPublication.objects.count() == 1
    with pytest.raises(DomainError) as exc:
        publish_offer(actor=platform_operator, **{**offer_params, "amount_irr": 1})
    assert exc.value.code == "offer_conflict"
    assert not FeatureGrant.objects.exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("code", "bad/code"),
        ("code", "UPPER"),
        ("code", ""),
        ("name", " "),
        ("name", "a" * 121),
        ("name", "x\n"),
        ("amount_irr", True),
        ("amount_irr", 0),
        ("amount_irr", -1),
        ("amount_irr", "100"),
        ("amount_irr", 9223372036854775808),
        ("seat_limit", False),
        ("seat_limit", 0),
        ("seat_limit", 2147483648),
        ("feature_ids", []),
        ("feature_ids", ["bad"]),
        ("feature_ids", [uuid.uuid4()]),
    ],
)
def test_bad_offer_inputs_have_no_writes(platform_operator, offer_params, field, value):
    with pytest.raises(DomainError):
        publish_offer(actor=platform_operator, **{**offer_params, field: value})
    assert not Offer.objects.exists() and not OfferPublication.objects.exists()


def test_offer_rejects_cross_product_and_duplicate_feature(
    platform_operator, offer_params, feature
):
    other = Product.objects.create(code="other", name="Other")
    foreign = Feature.objects.create(product=other, code="x", name="X")
    for ids in ([foreign.pk], [feature.pk, feature.pk]):
        with pytest.raises(DomainError):
            publish_offer(actor=platform_operator, **{**offer_params, "feature_ids": ids})


@pytest.mark.parametrize("kind", ["owner", "staff", "inactive", "nonstaff_perm", "anonymous"])
def test_manual_financial_authority_not_tenant_role(owner, order, offer_params, kind):
    actor = owner
    if kind == "anonymous":
        actor = AnonymousUser()
    elif kind == "staff":
        owner.is_staff = True
        owner.save()
    elif kind == "inactive":
        owner.is_staff = owner.is_superuser = True
        owner.is_active = False
        owner.save()
    elif kind == "nonstaff_perm":
        owner.user_permissions.add(Permission.objects.get(codename="manage_billing"))
    with pytest.raises(PermissionDenied):
        publish_offer(actor=actor, **offer_params)
    with pytest.raises(PermissionDenied):
        pay(order, actor)
    assert not ManualPayment.objects.exists()


def test_delegated_operator_without_membership_can_confirm(outsider, order):
    outsider.is_staff = True
    outsider.save()
    outsider.user_permissions.add(Permission.objects.get(codename="manage_billing"))
    assert pay(order, outsider).status == "paid"


def test_order_does_not_activate_and_retries_do_not_duplicate(owner, org, offer):
    key = uuid.uuid4()
    first = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=key
    )
    second = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=key
    )
    assert first.pk == second.pk and first.status == "pending"
    assert first.amount_irr == offer.amount_irr
    assert not Subscription.objects.exists() and not FeatureGrant.objects.exists()
    assert OutboxEvent.objects.filter(event_type="billing.order_created").count() == 1


def test_key_conflict(owner, org, offer, platform_operator, offer_params):
    key = uuid.uuid4()
    create_order(actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=key)
    other = publish_offer(actor=platform_operator, **{**offer_params, "code": "v2"})
    with pytest.raises(DomainError) as exc:
        create_order(actor=owner, organization_id=org.pk, offer_id=other.pk, idempotency_key=key)
    assert exc.value.code == "idempotency_conflict"


def test_disable_plan_preserves_existing_order_and_terms(
    order, platform_operator, owner, org, offer
):
    set_offer_availability(actor=platform_operator, offer_id=offer.pk, available=False)
    with pytest.raises(Http404):
        create_order(
            actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
        )
    assert pay(order, platform_operator).status == "paid"


def test_payment_grants_org_license_without_product_user_authorization(
    platform_operator, offer_params, feature, owner, org
):
    second = Feature.objects.create(product=feature.product, code="reports", name="Reports")
    offer = publish_offer(
        actor=platform_operator, **{**offer_params, "feature_ids": [feature.pk, second.pk]}
    )
    order = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    catalog_before = list(Feature.objects.order_by("pk").values())
    paid = pay(order, platform_operator)
    assert paid.status == "paid" and paid.period_end == next_month(paid.period_start)
    assert FeatureGrant.objects.count() == 2 and Subscription.objects.count() == 1
    assert all(grant.seat_limit == 5 for grant in FeatureGrant.objects.all())
    assert list(Feature.objects.order_by("pk").values()) == catalog_before
    from apps.integrations.models import ProductEntitlementSync

    sync = ProductEntitlementSync.objects.get(organization=org, product=feature.product)
    assert sync.revision == 2 and sync.applied_revision == 0  # Two features, one transaction.
    assert not SeatAssignment.objects.exists()
    assert organization_has_feature(
        organization_id=org.pk, product_code="hiflow", feature_code="projects"
    )
    assert ManualPayment.objects.get().confirmed_by_id == platform_operator.pk


def test_payment_replay_is_noop_and_reference_cannot_change(order, platform_operator):
    paid = pay(order, platform_operator)
    before = (OutboxEvent.objects.count(), AuditEntry.objects.count(), FeatureGrant.objects.count())
    repeated = pay(order, platform_operator)
    assert repeated.period_end == paid.period_end
    assert (
        OutboxEvent.objects.count(),
        AuditEntry.objects.count(),
        FeatureGrant.objects.count(),
    ) == before
    with pytest.raises(DomainError) as exc:
        pay(order, platform_operator, "other-ref")
    assert exc.value.code == "payment_conflict"


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"amount_irr": 1}, "payment_mismatch"),
        ({"amount_irr": True}, "invalid_billing_input"),
        ({"currency": "IRT"}, "invalid_billing_input"),
        ({"currency": "EUR"}, "invalid_billing_input"),
        ({"settlement_reference": " "}, "invalid_billing_input"),
        ({"settlement_reference": "a" * 161}, "invalid_billing_input"),
        ({"settlement_reference": "x\n"}, "invalid_billing_input"),
    ],
)
def test_payment_matching_and_validation(order, platform_operator, changes, code):
    params = dict(
        actor=platform_operator,
        organization_id=order.organization_id,
        order_id=order.pk,
        amount_irr=order.amount_irr,
        currency="IRR",
        settlement_reference="verified",
    )
    with pytest.raises(DomainError) as exc:
        confirm_manual_payment(**{**params, **changes})
    assert exc.value.code == code
    assert not ManualPayment.objects.exists() and not FeatureGrant.objects.exists()


def test_settlement_reference_global_uniqueness(order, platform_operator, outsider, offer):
    pay(order, platform_operator)
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    other_order = create_order(
        actor=outsider, organization_id=other.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    with pytest.raises(DomainError) as exc:
        pay(other_order, platform_operator)
    assert exc.value.code == "payment_reference_used"
    other_order.refresh_from_db()
    assert other_order.status == "pending" and ManualPayment.objects.count() == 1


def test_cancel_idempotent_and_confirm_cancelled_refused(order, owner):
    for _ in range(2):
        cancel_order(actor=owner, organization_id=order.organization_id, order_id=order.pk)
    assert OutboxEvent.objects.filter(event_type="billing.order_cancelled").count() == 1


def test_paid_order_cannot_cancel(order, owner, platform_operator):
    pay(order, platform_operator)
    with pytest.raises(DomainError) as exc:
        cancel_order(actor=owner, organization_id=order.organization_id, order_id=order.pk)
    assert exc.value.code == "order_already_paid"


def test_cancelled_order_cannot_pay(order, owner, platform_operator):
    cancel_order(actor=owner, organization_id=order.organization_id, order_id=order.pk)
    with pytest.raises(DomainError) as exc:
        pay(order, platform_operator)
    assert exc.value.code == "order_cancelled"


@pytest.mark.parametrize("late", [False, True])
def test_renewal_periods_and_preserved_legacy_history(
    order, owner, platform_operator, org, offer, late
):
    first = pay(order, platform_operator)
    grant = FeatureGrant.objects.get()
    SeatAssignment.objects.create(grant=grant, user=owner)
    second = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    at = first.period_end + timedelta(days=2) if late else first.period_end - timedelta(days=2)
    with patch("django.utils.timezone.now", return_value=at):
        paid = pay(second, platform_operator, "renewal-ref")
    assert paid.period_start == (at if late else first.period_end)
    assert paid.period_end == next_month(paid.period_start)
    grant.refresh_from_db()
    assert grant.ends_at == paid.period_end
    assert grant.starts_at == (at if late else first.period_start)
    assert SeatAssignment.objects.count() == 1
    assert OutboxEvent.objects.filter(event_type="entitlement.extended").count() == 1


def test_manual_grants_cannot_be_adopted(owner, org, offer, grant):
    with pytest.raises(DomainError) as exc:
        create_order(
            actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
        )
    assert exc.value.code == "entitlement_conflict"


def test_revoked_grant_never_resurrected_by_payment(order, owner, platform_operator, org, offer):
    pay(order, platform_operator)
    second = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    grant = FeatureGrant.objects.get()
    revoke_grant(organization_id=org.pk, grant_id=grant.pk)
    with pytest.raises(DomainError) as exc:
        pay(second, platform_operator, "next-payment")
    assert exc.value.code == "subscription_conflict"
    assert ManualPayment.objects.count() == 1


def test_plan_switch_not_supported(order, platform_operator, owner, org, offer_params):
    pay(order, platform_operator)
    other = publish_offer(actor=platform_operator, **{**offer_params, "code": "v2"})
    with pytest.raises(DomainError) as exc:
        create_order(
            actor=owner, organization_id=org.pk, offer_id=other.pk, idempotency_key=uuid.uuid4()
        )
    assert exc.value.code == "plan_change_unsupported"


def test_failed_event_rolls_back_payment_subscription_and_all_grants(order, platform_operator):
    before = OutboxEvent.objects.count(), AuditEntry.objects.count()
    with patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            pay(order, platform_operator)
    order.refresh_from_db()
    assert order.status == "pending"
    assert (
        not ManualPayment.objects.exists()
        and not Subscription.objects.exists()
        and not FeatureGrant.objects.exists()
    )
    assert (OutboxEvent.objects.count(), AuditEntry.objects.count()) == before


@pytest.mark.parametrize(
    "date,expected",
    [
        ((2026, 1, 31), (2026, 2, 28)),
        ((2028, 1, 31), (2028, 2, 29)),
        ((2026, 12, 15), (2027, 1, 15)),
        ((2026, 4, 30), (2026, 5, 30)),
    ],
)
def test_calendar_month_clamping(date, expected):
    assert next_month(datetime(*date, tzinfo=tz.utc)) == datetime(*expected, tzinfo=tz.utc)


def test_api_contracts_no_payment_reference_leak(client, order, org, offer, platform_operator):
    assert (
        client.get(reverse("billing-plans", args=[org.pk])).data["results"][0]["currency"] == "IRR"
    )
    response = client.get(reverse("billing-order", args=[org.pk, order.pk]))
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert response.data["offer"]["interval"] == "calendar_month_utc"
    pay(order, platform_operator, "sensitive-settlement-reference")
    for name in ("billing-orders", "billing-subscriptions"):
        response = client.get(reverse(name, args=[org.pk]))
        assert response.status_code == 200
        assert "sensitive-settlement-reference" not in response.content.decode()
        assert "confirmed_by" not in response.content.decode()


@pytest.mark.parametrize(
    "identity", ["anonymous", "outsider", "staff", "member", "admin", "inactive"]
)
def test_api_tenant_and_owner_boundary(
    client, org, order, outsider, platform_operator, member, membership, identity
):
    actor = {"anonymous": None, "outsider": outsider, "staff": platform_operator}.get(
        identity, member
    )
    if identity == "admin":
        membership.role = "admin"
        membership.save()
    if identity == "inactive":
        membership.is_active = False
        membership.save()
    client.force_authenticate(actor)
    expected = 403 if identity in {"anonymous", "member", "admin"} else 404
    for name, args in [
        ("billing-plans", [org.pk]),
        ("billing-orders", [org.pk]),
        ("billing-order", [org.pk, order.pk]),
        ("billing-subscriptions", [org.pk]),
    ]:
        assert client.get(reverse(name, args=args)).status_code == expected


def test_cross_tenant_order_hidden(client, org, order, outsider, platform_operator, owner):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    Membership.objects.create(organization=other, user=owner, role="owner")
    assert client.get(reverse("billing-order", args=[other.pk, order.pk])).status_code == 404
    assert (
        client.post(reverse("billing-order-cancel", args=[other.pk, order.pk])).status_code == 404
    )


def test_api_strict_order_input_and_csrf(owner, org, offer):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = reverse("billing-orders", args=[org.pk])
    body = {"offer_id": str(offer.pk), "idempotency_key": str(uuid.uuid4())}
    assert browser.post(url, body, format="json").status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    assert (
        browser.post(
            url, {**body, "status": "paid"}, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 400
    )
    assert browser.post(url, body, format="json", HTTP_X_CSRFTOKEN=token).status_code == 201
    assert browser.post(url, body, format="json", HTTP_X_CSRFTOKEN=token).status_code == 201
    assert Order.objects.count() == 1 and not ManualPayment.objects.exists()


def test_cli_plan_and_manual_confirmation(platform_operator, feature, org, owner, monkeypatch):
    output = StringIO()
    call_command(
        "publish_billing_plan",
        "--operator",
        platform_operator.username,
        "--product",
        str(feature.product_id),
        "--code",
        "monthly-v1",
        "--name",
        "Monthly",
        "--amount-irr",
        "100000",
        "--seat-limit",
        "2",
        "--feature",
        str(feature.pk),
        stdout=output,
    )
    order = create_order(
        actor=owner,
        organization_id=org.pk,
        offer_id=Offer.objects.get().pk,
        idempotency_key=uuid.uuid4(),
    )
    monkeypatch.setattr(
        "apps.billing.management.commands.confirm_manual_payment.getpass",
        lambda prompt: "private-ref",
    )
    call_command(
        "confirm_manual_payment",
        "--operator",
        platform_operator.username,
        "--organization",
        str(org.pk),
        "--order",
        str(order.pk),
        "--amount-irr",
        "100000",
        "--currency",
        "IRR",
        stdout=output,
    )
    assert ManualPayment.objects.count() == 1
    assert "private-ref" not in output.getvalue()


def test_partial_multi_feature_activation_rolls_back_all(
    platform_operator, offer_params, feature, owner, org
):
    from apps.integrations.services import record_change as real_record

    extra = Feature.objects.create(product=feature.product, code="extra", name="Extra")
    offer = publish_offer(
        actor=platform_operator, **{**offer_params, "feature_ids": [feature.pk, extra.pk]}
    )
    order = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    count = 0

    def fail_on_second_grant(**kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise RuntimeError("Second grant failed")
        return real_record(**kwargs)

    with patch("apps.entitlements.services.record_change", side_effect=fail_on_second_grant):
        with pytest.raises(RuntimeError):
            pay(order, platform_operator)
    assert not FeatureGrant.objects.exists() and not ManualPayment.objects.exists()
    assert not Subscription.objects.exists()
    assert not OutboxEvent.objects.filter(event_type="entitlement.provisioned").exists()


def test_duplicate_order_after_terminal_state_is_same_order(order, owner, platform_operator):
    pay(order, platform_operator)
    repeat = create_order(
        actor=owner,
        organization_id=order.organization_id,
        offer_id=order.offer_id,
        idempotency_key=order.idempotency_key,
    )
    assert repeat.pk == order.pk and repeat.status == "paid"


def test_subscription_list_states_and_expiration_does_not_delete(
    client, order, org, platform_operator
):
    paid = pay(order, platform_operator)
    url = reverse("billing-subscriptions", args=[org.pk])
    assert client.get(url).data["results"][0]["status"] == "active"
    with patch("django.utils.timezone.now", return_value=paid.period_end):
        assert client.get(url).data["results"][0]["status"] == "expired"
    assert FeatureGrant.objects.count() == 1
    grant = FeatureGrant.objects.get()
    revoke_grant(organization_id=org.pk, grant_id=grant.pk)
    assert client.get(url).data["results"][0]["status"] == "revoked"


def test_order_pagination(client, owner, org, offer):
    Order.objects.bulk_create(
        [
            Order(
                organization=org,
                created_by=owner,
                offer=offer,
                idempotency_key=uuid.uuid4(),
                amount_irr=offer.amount_irr,
            )
            for _ in range(51)
        ]
    )
    url = reverse("billing-orders", args=[org.pk])
    first = client.get(url)
    assert first.data["count"] == 51 and len(first.data["results"]) == 50
    assert len(client.get(url, {"page": 2}).data["results"]) == 1
    assert client.get(url, {"page": 3}).status_code == 404


def test_order_state_cannot_be_marked_paid_by_one_database_field(order):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.filter(pk=order.pk).update(status="paid")
    order.refresh_from_db()
    assert order.status == "pending"


def test_confirmation_wrong_tenant_and_unknown_order_hidden(order, platform_operator, outsider):
    from django.http import Http404

    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    with pytest.raises(Http404):
        confirm_manual_payment(
            actor=platform_operator,
            organization_id=other.pk,
            order_id=order.pk,
            amount_irr=order.amount_irr,
            currency="IRR",
            settlement_reference="verified",
        )


def test_plan_unauthorized_cli_refused(owner, feature):
    with pytest.raises(CommandError):
        call_command(
            "publish_billing_plan",
            "--operator",
            owner.username,
            "--product",
            str(feature.product_id),
            "--code",
            "plan",
            "--name",
            "Plan",
            "--amount-irr",
            "100",
            "--seat-limit",
            "1",
            "--feature",
            str(feature.pk),
        )
    assert not Offer.objects.exists()


def test_failed_renewal_rolls_back_dates_and_payment(order, owner, org, offer, platform_operator):
    first = pay(order, platform_operator)
    renewal = create_order(
        actor=owner, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
    )
    previous_end = Subscription.objects.get().ends_at
    with patch("apps.billing.services.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            pay(renewal, platform_operator, "renewal-fails")
    assert Subscription.objects.get().ends_at == previous_end == first.period_end
    assert FeatureGrant.objects.get().ends_at == previous_end
    assert ManualPayment.objects.count() == 1
    assert not OutboxEvent.objects.filter(event_type="entitlement.extended").exists()
    renewal.refresh_from_db()
    assert renewal.status == "pending"


def test_offer_history_failure_rolls_back_terms(platform_operator, offer_params):
    with patch("apps.billing.services.OfferPublication.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            publish_offer(actor=platform_operator, **offer_params)
    assert not Offer.objects.exists()


def test_cancel_event_failure_leaves_pending(order, owner):
    with patch("apps.billing.services.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            cancel_order(actor=owner, organization_id=order.organization_id, order_id=order.pk)
    order.refresh_from_db()
    assert order.status == "pending" and order.cancelled_at is None


@pytest.mark.parametrize(
    "role", ["admin", "member", "member_manager", "product_manager", "auditor"]
)
def test_only_owner_can_purchase_even_with_all_platform_overrides(
    client, owner, org, member, membership, offer, role
):
    from apps.organizations.models import MembershipPermission
    from apps.organizations.policy import ALL_PERMISSIONS

    membership.role = role
    membership.save()
    MembershipPermission.objects.bulk_create(
        [
            MembershipPermission(membership=membership, code=code, is_allowed=True)
            for code in ALL_PERMISSIONS
        ]
    )
    client.force_authenticate(member)
    url = reverse("billing-orders", args=[org.pk])
    assert (
        client.post(
            url, {"offer_id": str(offer.pk), "idempotency_key": str(uuid.uuid4())}, format="json"
        ).status_code
        == 403
    )
    assert not Order.objects.exists()
    with pytest.raises(PermissionDenied):
        create_order(
            actor=member, organization_id=org.pk, offer_id=offer.pk, idempotency_key=uuid.uuid4()
        )


@pytest.mark.parametrize("superuser", [False, True])
def test_staff_and_superuser_members_cannot_buy_without_owner_role(
    client, org, member, membership, offer, superuser
):
    member.is_staff, member.is_superuser = True, superuser
    member.save()
    membership.role = "admin"
    membership.save()
    client.force_authenticate(member)
    response = client.post(
        reverse("billing-orders", args=[org.pk]),
        {"offer_id": str(offer.pk), "idempotency_key": str(uuid.uuid4())},
        format="json",
    )
    assert response.status_code == 403 and not Order.objects.exists()
