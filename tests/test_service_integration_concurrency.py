from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection, connections
from rest_framework.test import APIClient

from apps.integrations.identities import bind_organization_identity
from apps.integrations.models import ProductEntitlementSync, ServiceCredentialAudit
from apps.integrations.service_credentials import (
    issue_service_credential,
    revoke_service_credential,
)

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("service revocation/ack concurrency requires PostgreSQL")


@pytest.fixture
def prepared(org, feature, grant, platform_operator):
    feature.service_feature_id = "tasks"
    feature.save(update_fields=["service_feature_id"])
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="fixture-org",
    )
    credential, token = issue_service_credential(
        actor=platform_operator,
        organization_ids=[org.pk],
        product_id=feature.product_id,
        scopes=["entitlements.read", "entitlements.ack"],
    )
    client = APIClient(enforce_csrf_checks=True)
    client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    path = f"/api/v1/service/organizations/{org.pk}/entitlements/"
    export = client.get(path, secure=True).data
    return (
        credential.pk,
        token,
        path + "ack/",
        {
            "revision": export["snapshot"]["revision"],
            "digest": export["digest"],
        },
    )


def parallel(functions):
    barrier = Barrier(2)

    def run(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return fn()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return [future.result(timeout=25) for future in [pool.submit(run, fn) for fn in functions]]


def ack(token, path, body):
    client = APIClient(enforce_csrf_checks=True)
    client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    return client.post(path, body, format="json", secure=True).status_code


def test_duplicate_network_ack_is_idempotent(prepared):
    _, token, path, body = prepared
    assert parallel([lambda: ack(token, path, body)] * 2) == [204, 204]
    state = ProductEntitlementSync.objects.get()
    assert state.applied_revision == state.revision


def test_credential_revoke_and_network_ack_serialize(prepared, platform_operator):
    credential_id, token, path, body = prepared

    def revoke():
        from django.contrib.auth import get_user_model

        actor = get_user_model().objects.get(pk=platform_operator.pk)
        revoke_service_credential(actor=actor, credential_id=credential_id)
        return "revoked"

    results = parallel([lambda: ack(token, path, body), revoke])
    assert results[0] in {204, 401} and results[1] == "revoked"
    assert ack(token, path, body) == 401
    assert ServiceCredentialAudit.objects.filter(action="revoked").count() == 1
    state = ProductEntitlementSync.objects.get()
    assert state.applied_revision == (state.revision if results[0] == 204 else 0)
