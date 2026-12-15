import io
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.billing.models import (
    ManualPayment,
    PaymentAuthorization,
    PaymentVerificationSubmission,
    PaymentVerifierGrant,
    PaymentVerifierGrantEvent,
    SettlementClaim,
    Subscription,
)
from apps.billing.payment_delegation import set_payment_verifier
from apps.billing.payment_services import apply_authorized_payment
from apps.billing.services import confirm_manual_payment
from apps.integrations.service_credentials import issue_service_credential
from config.exceptions import DomainError
from tests.test_hiflow_connection import make_order, post, remote, verify
from tests.test_hiflow_connection import ready as connection_fixture

ready = connection_fixture
pytestmark = pytest.mark.django_db


@pytest.fixture
def finance(ready):
    grant = set_payment_verifier(
        actor=ready["operator"],
        organization_id=ready["org"],
        product_id=ready["offer"].product_id,
        service_user_id="local-owner",
        enabled=True,
    )
    credential, token = issue_service_credential(
        actor=ready["operator"],
        product_id=ready["offer"].product_id,
        organization_ids=[ready["org"]],
        scopes=["billing.verify_payment"],
    )
    ready.update(financial_client=remote(token), financial_credential=credential, verifier=grant)
    return ready


def payload(order, **overrides):
    return {
        "service_user_id": "local-owner",
        "verification_id": str(uuid4()),
        "amount_irr": order.amount_irr,
        "currency": "IRR",
        "settlement_reference": "test-bank:account-alias:transaction-1",
        "bank_verified": True,
        **overrides,
    }


def url(ready, order):
    return ready["base"] + f"/billing/orders/{order.pk}/payment-verification/"


def test_product_approval_is_durable_audited_and_replayed_centrally(finance):
    order = make_order(finance)
    data = payload(order)
    response = post(finance["financial_client"], url(finance, order), data)
    assert response.status_code == 200, response.data
    assert response.data["payment"]["state"] == "verified_pending_registration"
    assert response.data["verification"]["source"] == "service"
    assert response.data["verification"]["source_service_user_id"] == "local-owner"
    auth = PaymentAuthorization.objects.get()
    assert auth.confirmed_by_id == finance["user"]
    assert auth.source_credential_id == finance["financial_credential"].pk
    assert PaymentVerificationSubmission.objects.count() == 1
    assert not Subscription.objects.exists()
    repeated = post(finance["financial_client"], url(finance, order), data)
    assert repeated.status_code == 200
    assert repeated.data == response.data
    central = verify(finance, order, data["settlement_reference"])
    assert central.pk == auth.pk and central.proof == auth.proof
    assert PaymentAuthorization.objects.count() == SettlementClaim.objects.count() == 1
    apply_authorized_payment(organization_id=finance["org"], order_id=order.pk)
    apply_authorized_payment(organization_id=finance["org"], order_id=order.pk)
    assert Subscription.objects.get().ends_at == auth.period_end
    assert ManualPayment.objects.count() == 1
    from apps.audit.models import AuditEntry
    from apps.integrations.models import ProductSignal

    assert (
        AuditEntry.objects.filter(
            action="billing.payment_verified", actor_id=finance["user"]
        ).count()
        == 1
    )
    assert ProductSignal.objects.filter(mapping__organization_id=finance["org"]).exists()


def test_central_first_product_records_same_payment_without_changing_origin(finance):
    order = make_order(finance)
    data = payload(order)
    central = verify(finance, order, data["settlement_reference"])
    response = post(finance["financial_client"], url(finance, order), data)
    assert response.status_code == 200
    assert response.data["verification"]["source"] == "central"
    assert response.data["verification"]["payment_id"] == str(central.pk)
    assert response.data["payment"]["proof"] == central.proof
    central.refresh_from_db()
    assert central.source_credential_id is None
    assert central.confirmed_by == finance["operator"]


def test_legacy_paid_can_be_reconciled_without_fabricating_a_proof(finance):
    order = make_order(finance)
    data = payload(order)
    confirm_manual_payment(
        actor=finance["operator"],
        organization_id=finance["org"],
        order_id=order.pk,
        settlement_reference=data["settlement_reference"],
        amount_irr=order.amount_irr,
        currency="IRR",
    )
    response = post(finance["financial_client"], url(finance, order), data)
    assert response.status_code == 200
    assert response.data["verification"]["source"] == "legacy"
    assert response.data["payment"]["state"] == "registered"
    assert response.data["payment"]["proof"] is None
    assert not PaymentAuthorization.objects.exists()
    assert ManualPayment.objects.count() == PaymentVerificationSubmission.objects.count() == 1


@pytest.mark.parametrize(
    "override,expected",
    [
        ({"bank_verified": False}, 400),
        ({"bank_verified": "true"}, 400),
        ({"amount_irr": "100000"}, 400),
        ({"amount_irr": True}, 400),
        ({"currency": "USD"}, 400),
        ({"role": "owner"}, 400),
        ({"settlement_reference": " ref "}, 400),
        ({"settlement_reference": "bad\nref"}, 400),
        ({"amount_irr": 1}, 409),
        ({"service_user_id": "unknown-finance-user"}, 403),
    ],
)
def test_delegated_input_fails_closed(finance, override, expected):
    order = make_order(finance)
    response = post(finance["financial_client"], url(finance, order), payload(order, **override))
    assert response.status_code == expected, response.data
    assert not PaymentAuthorization.objects.exists()
    assert not PaymentVerificationSubmission.objects.exists()
    assert not SettlementClaim.objects.exists()


def test_financial_scope_and_explicit_active_grant_both_required(finance):
    order = make_order(finance)
    data = payload(order)
    assert post(finance["client"], url(finance, order), data).status_code == 403
    set_payment_verifier(
        actor=finance["operator"],
        organization_id=finance["org"],
        product_id=finance["offer"].product_id,
        service_user_id="local-owner",
        enabled=False,
    )
    assert post(finance["financial_client"], url(finance, order), data).status_code == 403
    assert not PaymentAuthorization.objects.exists()
    assert PaymentVerifierGrantEvent.objects.count() == 2


def test_inactive_member_or_account_cannot_approve(finance):
    from apps.organizations.models import Membership

    order = make_order(finance)
    Membership.objects.filter(organization_id=finance["org"], user_id=finance["user"]).update(
        is_active=False
    )
    assert post(finance["financial_client"], url(finance, order), payload(order)).status_code == 403
    Membership.objects.filter(organization_id=finance["org"], user_id=finance["user"]).update(
        is_active=True
    )
    get_user_model().objects.filter(pk=finance["user"]).update(is_active=False)
    assert post(finance["financial_client"], url(finance, order), payload(order)).status_code == 403


def test_conflicting_reference_and_operation_do_not_duplicate(finance):
    order = make_order(finance)
    data = payload(order)
    assert post(finance["financial_client"], url(finance, order), data).status_code == 200
    changed = post(
        finance["financial_client"],
        url(finance, order),
        {
            **data,
            "settlement_reference": "another-transaction",
        },
    )
    assert changed.status_code == 409 and changed.data["code"] == "payment_conflict"
    other = make_order(finance)
    response = post(finance["financial_client"], url(finance, other), data)
    assert response.status_code == 409 and response.data["code"] == "verification_key_conflict"
    assert (
        PaymentAuthorization.objects.count() == PaymentVerificationSubmission.objects.count() == 1
    )


def test_global_reference_is_not_reusable_after_registration(finance):
    first = make_order(finance)
    data = payload(first)
    assert post(finance["financial_client"], url(finance, first), data).status_code == 200
    apply_authorized_payment(organization_id=finance["org"], order_id=first.pk)
    other = make_order(finance)
    response = post(finance["financial_client"], url(finance, other), payload(other))
    assert response.status_code == 409 and response.data["code"] == "payment_reference_used"
    assert PaymentAuthorization.objects.count() == 1


def test_reconciliation_discovers_central_orders_and_preserves_ordinary_api(finance):
    order = make_order(finance)
    verify(finance, order, "central-test-reference")
    response = finance["financial_client"].get(
        finance["base"] + "/billing/payment-verifications/",
        secure=True,
    )
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["verification"]["source"] == "central"
    assert response.data["results"][0]["order"]["id"] == str(order.pk)
    assert (
        finance["client"]
        .get(finance["base"] + "/billing/payment-verifications/", secure=True)
        .status_code
        == 403
    )
    regular = finance["client"].get(finance["base"] + f"/billing/orders/{order.pk}/", secure=True)
    assert "central-test-reference" not in str(regular.data)
    assert set(regular.data) == {"order", "payment"}
    set_payment_verifier(
        actor=finance["operator"],
        organization_id=finance["org"],
        product_id=finance["offer"].product_id,
        service_user_id="local-owner",
        enabled=False,
    )
    assert finance["financial_client"].get(url(finance, order), secure=True).status_code == 200


def test_order_and_organization_scoping(finance, org, owner):
    from apps.billing.services import create_order

    other = create_order(
        actor=owner, organization_id=org.pk, offer_id=finance["offer"].pk, idempotency_key=uuid4()
    )
    assert post(finance["financial_client"], url(finance, other), payload(other)).status_code == 404
    unknown_org = (
        f"/api/v1/service/organizations/{org.pk}/billing/orders/{other.pk}/payment-verification/"
    )
    assert post(finance["financial_client"], unknown_org, payload(other)).status_code == 404
    assert not PaymentAuthorization.objects.exists()


def test_financial_credential_issuance_requires_finance_permission_and_explicit_org(ready):
    with pytest.raises(DomainError, match="explicitly"):
        issue_service_credential(
            actor=ready["operator"],
            product_id=ready["offer"].product_id,
            organization_ids=[],
            scopes=["provisioning.write", "billing.verify_payment"],
        )
    staff = get_user_model().objects.create_user(username="credential-admin-only", is_staff=True)
    staff.user_permissions.add(Permission.objects.get(codename="manage_service_credentials"))
    with pytest.raises(PermissionDenied):
        issue_service_credential(
            actor=staff,
            product_id=ready["offer"].product_id,
            organization_ids=[ready["org"]],
            scopes=["billing.verify_payment"],
        )
    with pytest.raises(PermissionDenied):
        set_payment_verifier(
            actor=staff,
            product_id=ready["offer"].product_id,
            organization_id=ready["org"],
            service_user_id="local-owner",
            enabled=True,
        )


def test_grant_cli_is_idempotent_and_immutable_history(ready):
    options = dict(
        operator=ready["operator"].username,
        organization=ready["org"],
        product=ready["offer"].product_id,
        service_user="local-owner",
        enabled="true",
    )
    call_command("set_payment_verifier", **options, stdout=io.StringIO())
    call_command("set_payment_verifier", **options, stdout=io.StringIO())
    assert PaymentVerifierGrant.objects.count() == PaymentVerifierGrantEvent.objects.count() == 1
    call_command("set_payment_verifier", **{**options, "enabled": "false"}, stdout=io.StringIO())
    assert not PaymentVerifierGrant.objects.get().is_active
    assert PaymentVerifierGrantEvent.objects.count() == 2


def test_key_unavailable_rolls_back_all_delegated_financial_writes(finance, settings):
    settings.BILLING_RECEIPT_PRIVATE_KEY_FILE = ""
    order = make_order(finance)
    response = post(finance["financial_client"], url(finance, order), payload(order))
    assert response.status_code == 503
    assert not PaymentVerificationSubmission.objects.exists()
    assert not PaymentAuthorization.objects.exists()
    assert not SettlementClaim.objects.exists()


def test_credential_rotation_preserves_product_scoped_operation_identity(finance):
    order = make_order(finance)
    data = payload(order)
    response = post(finance["financial_client"], url(finance, order), data)
    old_id = finance["financial_credential"].pk
    _, token = issue_service_credential(
        actor=finance["operator"],
        product_id=finance["offer"].product_id,
        organization_ids=[finance["org"]],
        scopes=["billing.verify_payment"],
    )
    repeated = post(remote(token), url(finance, order), data)
    assert repeated.data == response.data
    assert PaymentVerificationSubmission.objects.get().credential_id == old_id
    assert PaymentAuthorization.objects.get().source_credential_id == old_id


def test_financial_get_and_post_require_https_and_no_cookie_fallback(finance):
    from rest_framework.test import APIClient

    order = make_order(finance)
    assert finance["financial_client"].get(url(finance, order)).status_code == 401
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_authenticate(finance["operator"])
    assert browser.get(url(finance, order), secure=True).status_code == 403
    finance["financial_credential"].expires_at = timezone.now()
    finance["financial_credential"].save(update_fields=["expires_at"])
    assert post(finance["financial_client"], url(finance, order), payload(order)).status_code == 401


def test_financial_member_need_not_be_owner_or_platform_staff(finance):
    from apps.organizations.models import Membership

    person = post(
        finance["client"],
        "/api/v1/service/provision/users/",
        {
            "service_user_id": "local-finance-member",
        },
    )
    member = post(
        finance["client"],
        finance["base"] + "/memberships/",
        {
            "service_user_id": "local-finance-member",
        },
    )
    assert person.status_code == member.status_code == 201
    user_id = person.data["platform_user_id"]
    assert Membership.objects.get(organization_id=finance["org"], user_id=user_id).role != "owner"
    assert not get_user_model().objects.get(pk=user_id).is_staff
    order = make_order(finance)
    data = payload(order, service_user_id="local-finance-member")
    assert post(finance["financial_client"], url(finance, order), data).status_code == 403
    set_payment_verifier(
        actor=finance["operator"],
        organization_id=finance["org"],
        product_id=finance["offer"].product_id,
        service_user_id="local-finance-member",
        enabled=True,
    )
    assert post(finance["financial_client"], url(finance, order), data).status_code == 200
    assert PaymentAuthorization.objects.get().confirmed_by_id == user_id
    assert Membership.objects.get(organization_id=finance["org"], user_id=user_id).role != "owner"


def test_registration_failure_does_not_erase_delegated_approval(finance):
    from unittest.mock import patch

    order = make_order(finance)
    data = payload(order)
    assert post(finance["financial_client"], url(finance, order), data).status_code == 200
    proof = PaymentAuthorization.objects.get().proof
    with patch("apps.billing.services.provision_grant", side_effect=RuntimeError("simulated")):
        with pytest.raises(RuntimeError):
            apply_authorized_payment(organization_id=finance["org"], order_id=order.pk)
    auth = PaymentAuthorization.objects.get()
    assert auth.proof == proof and auth.applied_at is None
    assert PaymentVerificationSubmission.objects.count() == SettlementClaim.objects.count() == 1
    assert not Subscription.objects.exists() and not ManualPayment.objects.exists()
    assert post(finance["financial_client"], url(finance, order), data).status_code == 200
    apply_authorized_payment(organization_id=finance["org"], order_id=order.pk)
    assert ManualPayment.objects.count() == Subscription.objects.count() == 1


def test_financial_reads_are_no_store_and_unknown_queries_rejected(finance):
    order = make_order(finance)
    for path in (url(finance, order), finance["base"] + "/billing/payment-verifications/"):
        response = finance["financial_client"].get(path, secure=True)
        assert response.status_code == 200
        assert "no-store" in response["Cache-Control"]
        assert (
            finance["financial_client"].get(path + "?unexpected=1", secure=True).status_code == 400
        )
    assert (
        finance["financial_client"]
        .get(
            finance["base"] + "/billing/payment-verifications/?page=1&page=2",
            secure=True,
        )
        .status_code
        == 400
    )


def test_finance_permission_alone_cannot_delegate(ready):
    staff = get_user_model().objects.create_user(username="finance-not-delegator", is_staff=True)
    staff.user_permissions.add(Permission.objects.get(codename="manage_billing"))
    with pytest.raises(PermissionDenied):
        set_payment_verifier(
            actor=staff,
            organization_id=ready["org"],
            product_id=ready["offer"].product_id,
            service_user_id="local-owner",
            enabled=True,
        )
