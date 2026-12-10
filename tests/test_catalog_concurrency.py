from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections

from apps.catalog.models import CatalogChange, Feature, Product
from apps.catalog.services import synchronize_catalog

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def parallel_sync(actor_id, manifests):
    barrier = Barrier(2)

    def run(manifest):
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            return synchronize_catalog(actor=actor, manifest=manifest)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, manifest) for manifest in manifests]
        return [future.result(timeout=20) for future in futures]


def test_concurrent_initial_sync_is_idempotent(platform_operator):
    if connection.vendor != "postgresql":
        pytest.skip("catalog writer serialization requires PostgreSQL")
    product_a = {
        "code": "a",
        "name": "A",
        "features": [{"code": "f", "name": "F", "service_feature_id": "hf.f"}],
    }
    product_b = {
        "code": "b",
        "name": "B",
        "features": [{"code": "f", "name": "F", "service_feature_id": "hf.f"}],
    }
    results = parallel_sync(
        platform_operator.pk,
        [
            {"products": [product_a, product_b]},
            {"products": [product_b, product_a]},
        ],
    )
    assert sorted(result.products_created for result in results) == [0, 2]
    assert sorted(result.features_created for result in results) == [0, 2]
    assert Product.objects.count() == Feature.objects.count() == 2
    assert CatalogChange.objects.count() == 1


def test_concurrent_renames_keep_a_consistent_audit_chain(platform_operator):
    if connection.vendor != "postgresql":
        pytest.skip("catalog writer serialization requires PostgreSQL")
    synchronize_catalog(
        actor=platform_operator,
        manifest={
            "products": [
                {
                    "code": "a",
                    "name": "Original",
                    "features": [{"code": "f", "name": "Original", "service_feature_id": "hf.f"}],
                }
            ]
        },
    )
    original = CatalogChange.objects.get()
    results = parallel_sync(
        platform_operator.pk,
        [
            {
                "products": [
                    {
                        "code": "a",
                        "name": name,
                        "features": [{"code": "f", "name": name, "service_feature_id": "hf.f"}],
                    }
                ]
            }
            for name in ["First", "Second"]
        ],
    )
    assert all(result.names_updated == 2 for result in results)
    changes = list(CatalogChange.objects.exclude(pk=original.pk).order_by("created_at"))
    assert len(changes) == 2
    assert changes[0].changes[0]["before"]["name"] == "Original"
    for previous, current in zip(changes[0].changes, changes[1].changes, strict=True):
        assert previous["after"] == current["before"]
    assert Product.objects.get().name == Feature.objects.get().name
    assert Product.objects.get().name == changes[1].changes[0]["after"]["name"]
