from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connection, connections

from apps.entitlements.services import revoke_grant
from apps.integrations.entitlement_sync import (
    acknowledge_product_entitlements,
    export_product_entitlements,
)
from apps.integrations.identities import bind_organization_identity
from apps.integrations.models import ProductEntitlementSync
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def race(functions):
    if connection.vendor != "postgresql":
        pytest.skip("product entitlement sync requires PostgreSQL row locks")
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
        return [f.result(timeout=25) for f in [pool.submit(run, fn) for fn in functions]]


def test_revocation_and_ack_cannot_mark_new_revision_applied(
    org, grant, feature, platform_operator
):
    feature.service_feature_id = "tasks"
    feature.save(update_fields=["service_feature_id"])
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="hf-org",
    )
    scope = dict(organization_id=org.pk, product_id=feature.product_id)
    exported = export_product_entitlements(**scope)
    results = race(
        [
            lambda: acknowledge_product_entitlements(
                **scope, revision=1, digest=exported["digest"]
            ),
            lambda: revoke_grant(organization_id=org.pk, grant_id=grant.pk),
        ]
    )
    state = ProductEntitlementSync.objects.get()
    assert state.revision == 2 and state.applied_revision in {0, 1}
    if results[0] == "stale_sync_ack":
        assert state.applied_revision == 0


def test_concurrent_revoke_creates_one_new_sync_revision(org, grant):
    race([lambda: revoke_grant(organization_id=org.pk, grant_id=grant.pk)] * 2)
    assert ProductEntitlementSync.objects.get().revision == 2
