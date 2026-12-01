from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db import close_old_connections, connection, connections
from django.test import RequestFactory, override_settings

from apps.accounts.models import LoginBucket, SecurityEvent
from apps.accounts.services import revoke_all_sessions

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def test_parallel_failures_cannot_bypass_budget(owner, monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")
    barrier = Barrier(2)
    calls = []

    def reject(*args, **kwargs):
        calls.append(1)
        return None

    monkeypatch.setattr(ModelBackend, "authenticate", reject)

    def fail(_):
        close_old_connections()
        try:
            request = RequestFactory().post("/", REMOTE_ADDR="203.0.113.1")
            barrier.wait(timeout=10)
            assert authenticate(request=request, username="owner", password="wrong") is None
            return getattr(request, "account_login_retry_after", None)
        finally:
            connections.close_all()

    with override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=1, ACCOUNTS_LOGIN_IP_LIMIT=10):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(fail, range(2)))
    assert len(calls) == 1
    assert sum(result is None for result in results) == 1
    assert sorted(LoginBucket.objects.values_list("failures", flat=True)) == [1, 1]


def test_parallel_session_revocations_are_not_lost(owner):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks")
    barrier = Barrier(2)

    def revoke(_):
        close_old_connections()
        try:
            user = get_user_model().objects.get(pk=owner.id)
            barrier.wait(timeout=10)
            revoke_all_sessions(actor=user)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(revoke, range(2)))
    owner.refresh_from_db()
    assert owner.session_version == 2
    assert SecurityEvent.objects.filter(user=owner, kind="sessions_revoked").count() == 2
