from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.sessions.models import Session
from django.db import close_old_connections, connection, connections
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.notifications.models import WebSocketTicket
from apps.notifications.tickets import consume_ticket

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("ticket replay concurrency requires PostgreSQL")


def issue(owner, org):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    response = browser.post(
        reverse("notification-ws-ticket", args=[org.pk]), {}, format="json", HTTP_X_CSRFTOKEN=token
    )
    assert response.status_code == 201
    return response.data["ticket"], browser.session.session_key


def parallel(functions):
    barrier = Barrier(2)

    def run(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return fn()
            except PermissionDenied:
                return "denied"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return [f.result(timeout=25) for f in [pool.submit(run, fn) for fn in functions]]


def test_two_simultaneous_claims_only_allow_one_connection(owner, org):
    secret, key = issue(owner, org)
    results = parallel(
        [lambda: consume_ticket(secret=secret, organization_id=org.pk, origin="http://testserver")]
        * 2
    )
    assert results.count("denied") == 1
    assert (key, owner.pk) in results
    assert WebSocketTicket.objects.get().consumed_at is not None


def test_foreign_origin_attempt_cannot_race_to_burn_valid_ticket(owner, org):
    secret, key = issue(owner, org)
    results = parallel(
        [
            lambda: consume_ticket(
                secret=secret, organization_id=org.pk, origin="http://testserver"
            ),
            lambda: consume_ticket(
                secret=secret, organization_id=org.pk, origin="https://evil.example"
            ),
        ]
    )
    assert results == [(key, owner.pk), "denied"]


def test_logout_and_claim_never_deadlock_or_restore_session(owner, org):
    secret, key = issue(owner, org)
    parallel(
        [
            lambda: consume_ticket(
                secret=secret, organization_id=org.pk, origin="http://testserver"
            ),
            lambda: Session.objects.filter(session_key=key).delete(),
        ]
    )
    assert not Session.objects.filter(session_key=key).exists()
    assert not WebSocketTicket.objects.exists()
    with pytest.raises(PermissionDenied):
        consume_ticket(secret=secret, organization_id=org.pk, origin="http://testserver")
