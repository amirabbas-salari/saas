from uuid import UUID, uuid4

import pytest
from django.contrib.auth import get_user_model

from apps.billing.models import PaymentAuthorization, PaymentVerificationSubmission, SettlementClaim
from apps.billing.payment_delegation import set_payment_verifier, verify_delegated_payment
from apps.billing.services import create_order
from apps.integrations.identities import bind_organization_identity
from apps.integrations.service_credentials import issue_service_credential
from apps.organizations.services import create_organization
from tests.test_connected_payment_concurrency import race
from tests.test_delegated_payments import finance as financial_fixture
from tests.test_delegated_payments import ready as connection_fixture
from tests.test_hiflow_connection import make_order, verify

finance = financial_fixture
ready = connection_fixture
pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("delegated financial races require PostgreSQL locks")


def delegated(finance, order, reference, verification_id=None, credential=None):
    verify_delegated_payment(
        credential_id=(credential or finance["financial_credential"]).pk,
        organization_id=order.organization_id,
        order_id=order.pk,
        service_user_id="local-owner",
        verification_id=verification_id or uuid4(),
        settlement_reference=reference,
        amount_irr=order.amount_irr,
        currency="IRR",
        bank_verified=True,
    )
    return str(PaymentAuthorization.objects.get(order=order).pk)


def test_central_and_hiflow_confirmation_race_has_one_receipt(finance):
    order = make_order(finance)
    results = race(
        [
            lambda: str(verify(finance, order, "shared-bank-reference").pk),
            lambda: delegated(finance, order, "shared-bank-reference"),
        ]
    )
    assert results[0] == results[1]
    assert PaymentAuthorization.objects.count() == SettlementClaim.objects.count() == 1
    assert PaymentVerificationSubmission.objects.count() == 1


def second_org(finance):
    owner = get_user_model().objects.get(pk=finance["user"])
    org = create_organization(actor=finance["operator"], owner=owner, name="Second finance tenant")
    product_id = finance["offer"].product_id
    bind_organization_identity(
        actor=finance["operator"],
        organization_id=org.pk,
        product_id=product_id,
        external_id="second-financial-org",
    )
    set_payment_verifier(
        actor=finance["operator"],
        organization_id=org.pk,
        product_id=product_id,
        service_user_id="local-owner",
        enabled=True,
    )
    order = create_order(
        actor=owner, organization_id=org.pk, offer_id=finance["offer"].pk, idempotency_key=uuid4()
    )
    credential, _ = issue_service_credential(
        actor=finance["operator"],
        product_id=product_id,
        organization_ids=[UUID(str(finance["org"])), org.pk],
        scopes=["billing.verify_payment"],
    )
    return order, credential


@pytest.mark.parametrize("same_request", [True, False])
def test_global_request_key_or_bank_reference_race_rolls_back_loser(finance, same_request):
    first = make_order(finance)
    second, credential = second_org(finance)
    key = uuid4()
    results = race(
        [
            lambda: delegated(finance, first, "bank-ref-a", key),
            lambda: delegated(
                finance,
                second,
                "bank-ref-b" if same_request else "bank-ref-a",
                key if same_request else uuid4(),
                credential,
            ),
        ]
    )
    assert (
        results.count("verification_key_conflict" if same_request else "payment_reference_used")
        == 1
    )
    assert PaymentAuthorization.objects.count() == SettlementClaim.objects.count() == 1
    assert PaymentVerificationSubmission.objects.count() == 1
