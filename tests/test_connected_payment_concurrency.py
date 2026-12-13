from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection, connections

from apps.billing.models import ManualPayment, PaymentAuthorization, Subscription
from apps.billing.payment_services import apply_authorized_payment
from apps.integrations.models import UserServiceIdentity
from config.exceptions import DomainError
from tests.test_hiflow_connection import make_order, post, verify
from tests.test_hiflow_connection import ready as connection_fixture

ready = connection_fixture

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("connected payment/federation races require PostgreSQL")


def race(functions):
    barrier = Barrier(2)

    def execute(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return fn()
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return [f.result(timeout=25) for f in [pool.submit(execute, fn) for fn in functions]]


def test_two_manual_verifications_create_one_evidence(ready):
    order = make_order(ready)
    results = race([lambda: verify(ready, order)] * 2)
    assert results[0].pk == results[1].pk and PaymentAuthorization.objects.count() == 1
    assert not Subscription.objects.exists()


def test_repeated_registration_creates_one_subscription_period(ready):
    order = make_order(ready)
    authorization = verify(ready, order)
    results = race(
        [lambda: apply_authorized_payment(organization_id=ready["org"], order_id=order.pk)] * 2
    )
    assert results[0].pk == results[1].pk
    assert Subscription.objects.get().ends_at == authorization.period_end
    assert ManualPayment.objects.count() == 1


def test_different_order_verifications_reserve_one_commercial_period(ready):
    first, second = make_order(ready), make_order(ready)
    results = race(
        [lambda: verify(ready, first, "first-ref"), lambda: verify(ready, second, "second-ref")]
    )
    assert results.count("payment_registration_pending") == 1
    assert PaymentAuthorization.objects.count() == 1


def test_parallel_federated_user_provisioning_has_one_identity(ready):
    from tests.test_hiflow_connection import remote

    def provision():
        response = post(
            remote(ready["token"]),
            "/api/v1/service/provision/users/",
            {"service_user_id": "concurrent-user"},
        )
        assert response.status_code == 201
        return str(response.data["platform_user_id"])

    results = race([provision] * 2)
    assert results[0] == results[1]
    assert UserServiceIdentity.objects.filter(external_id="concurrent-user").count() == 1
