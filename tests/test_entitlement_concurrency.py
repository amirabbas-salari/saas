from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.utils import timezone

from apps.entitlements.models import FeatureGrant
from apps.entitlements.services import (
    assign_seat,
    can_use_feature,
    provision_grant,
    revoke_grant,
)
from apps.integrations.models import OutboxEvent
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def require_postgres():
    if connection.vendor != "postgresql":
        pytest.skip("entitlement concurrency requires PostgreSQL row locks")


def parallel(functions):
    barrier = Barrier(2)

    def run(function):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return function()
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, function) for function in functions]
        return [future.result(timeout=20) for future in futures]


def provision_params(org, feature):
    now = timezone.now()
    return dict(
        organization_id=org.pk,
        feature=feature,
        reference="concurrent-ref",
        seat_limit=1,
        starts_at=now,
        ends_at=now + timedelta(days=1),
    )


def test_global_reference_race_across_tenants_returns_conflict_not_integrity_error(
    org, feature, platform_operator, outsider
):
    require_postgres()
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    params = provision_params(org, feature)
    # Force both independent org writers beyond their initial reference check.
    insert_barrier = Barrier(2)
    original_create = FeatureGrant.objects.create

    def competing_create(**kwargs):
        insert_barrier.wait(timeout=10)
        return original_create(**kwargs)

    with patch(
        "apps.entitlements.services.FeatureGrant.objects.create", side_effect=competing_create
    ):
        results = parallel(
            [
                lambda: provision_grant(**params),
                lambda: provision_grant(**{**params, "organization_id": other.pk}),
            ]
        )
    assert results.count("reference_conflict") == 1
    assert FeatureGrant.objects.count() == 1
    assert OutboxEvent.objects.filter(event_type="entitlement.provisioned").count() == 1
    winner = FeatureGrant.objects.get()
    loser_org = other if winner.organization_id == org.pk else org
    loser_org.refresh_from_db()
    assert loser_org.version == 1  # Only organization.created, no partial provisioning event.


@pytest.mark.parametrize("same_reference", [True, False])
def test_same_tenant_concurrent_provision_is_serialized(org, feature, same_reference):
    require_postgres()
    params = provision_params(org, feature)
    other = params if same_reference else {**params, "reference": "different-ref"}
    results = parallel([lambda: provision_grant(**params), lambda: provision_grant(**other)])
    assert FeatureGrant.objects.count() == 1
    if same_reference:
        assert results[0].pk == results[1].pk
    else:
        assert results.count("grant_exists") == 1
    assert OutboxEvent.objects.filter(event_type="entitlement.provisioned").count() == 1


def test_revocation_and_assignment_share_lock_and_final_access_is_denied(owner, org, grant):
    require_postgres()

    def assign():
        actor = get_user_model().objects.get(pk=owner.pk)
        return assign_seat(actor=actor, organization_id=org.pk, grant_id=grant.pk, user_id=owner.pk)

    results = parallel(
        [
            assign,
            lambda: revoke_grant(organization_id=org.pk, grant_id=grant.pk),
        ]
    )
    grant.refresh_from_db()
    assert grant.revoked_at is not None
    assert not can_use_feature(
        user=owner, organization_id=org.pk, product_code="hiflow", feature_code="projects"
    )
    if results[0] == "inactive_entitlement":
        assert not OutboxEvent.objects.filter(event_type="seat.assigned").exists()
    else:
        assert results[0].grant_id == grant.pk
        events = list(
            OutboxEvent.objects.filter(event_type__in=["seat.assigned", "entitlement.revoked"])
            .order_by("aggregate_version")
            .values_list("event_type", flat=True)
        )
        assert events == ["seat.assigned", "entitlement.revoked"]
