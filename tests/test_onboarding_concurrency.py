from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection, connections

from apps.accounts.services import register_user
from apps.integrations.identities import bind_user_identity
from apps.integrations.models import UserServiceIdentity
from apps.organizations.models import OrganizationCreation
from apps.organizations.services import create_own_organization
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("onboarding races require PostgreSQL")


def parallel(functions):
    barrier = Barrier(2)

    def run(fn):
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
        futures = [pool.submit(run, fn) for fn in functions]
        return [f.result(timeout=25) for f in futures]


def test_registration_unique_username_race():
    def create():
        return register_user(
            username="concurrent",
            password="Random-strong-password-421!",
            password_confirm="Random-strong-password-421!",
        )

    results = parallel([create, create])
    assert results.count("username_unavailable") == 1


def test_self_service_org_creation_is_idempotent_under_race(owner):
    key = uuid4()

    def create():
        return create_own_organization(actor=owner, name="Same", idempotency_key=key)

    results = parallel([create, create])
    assert results[0].pk == results[1].pk
    assert OrganizationCreation.objects.count() == 1


def test_concurrent_user_bind_one_remote_owner(owner, outsider, feature, platform_operator):
    def bind(user):
        return bind_user_identity(
            actor=platform_operator,
            user_id=user.pk,
            product_id=feature.product_id,
            external_id="same-remote",
        )

    results = parallel([lambda: bind(owner), lambda: bind(outsider)])
    assert results.count("service_identity_conflict") == 1
    assert UserServiceIdentity.objects.count() == 1


def test_same_user_concurrent_binding_idempotent(owner, feature, platform_operator):
    def bind():
        return bind_user_identity(
            actor=platform_operator,
            user_id=owner.pk,
            product_id=feature.product_id,
            external_id="same-remote",
        )

    results = parallel([bind, bind])
    assert results[0].pk == results[1].pk
