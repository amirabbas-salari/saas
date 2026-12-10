"""Organization licenses, NOT individual product authorization."""

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.services import (
    assign_seat,
    can_use_feature,
    organization_has_feature,
    provision_grant,
    release_seat,
    revoke_grant,
)
from apps.integrations.models import OutboxEvent, ProductEntitlementSync
from apps.organizations.services import change_membership
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def licensed(org):
    return organization_has_feature(
        organization_id=org.pk, product_code="hiflow", feature_code="projects"
    )


def test_org_license_independent_of_any_user_assignment(org, grant, member, owner, client):
    assert licensed(org) and not SeatAssignment.objects.exists()
    response = client.get(reverse("feature-access", args=[org.pk, grant.feature_id]))
    assert response.data["licensed"] is True
    assert response.data["product_authorization_required"] is True
    assert not {"assigned", "can_access"} & response.data.keys()


@pytest.mark.parametrize("function", [assign_seat, release_seat, can_use_feature])
def test_retired_individual_access_helpers_fail_closed(org, grant, owner, function):
    with pytest.raises(DomainError) as exc:
        function(actor=owner, organization_id=org.pk, grant_id=grant.pk, user_id=owner.pk)
    assert exc.value.status == 410
    assert not SeatAssignment.objects.exists()


@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_seat_http_endpoints_removed(client, org, grant, owner, method):
    url = f"/api/v1/organizations/{org.pk}/grants/{grant.pk}/seats/{owner.pk}/"
    assert getattr(client, method)(url).status_code == 404
    assert client.get(f"/api/v1/organizations/{org.pk}/grants/{grant.pk}/seats/").status_code == 404


@pytest.mark.parametrize("state", ["expired", "future", "revoked"])
def test_inactive_organization_license(org, grant, state):
    now = timezone.now()
    if state == "expired":
        grant.starts_at, grant.ends_at = now - timedelta(days=2), now
    elif state == "future":
        grant.starts_at, grant.ends_at = now + timedelta(days=1), now + timedelta(days=2)
    else:
        grant.revoked_at = now
    grant.save()
    assert not licensed(org)


def test_legacy_assignments_preserved_but_not_authoritative(owner, org, grant, membership, member):
    old = SeatAssignment.objects.create(grant=grant, user=member)
    change_membership(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        is_active=False,
    )
    assert SeatAssignment.objects.filter(pk=old.pk).exists()
    assert licensed(org)  # Organization purchase is independent of suspended member.


def test_provision_reference_replay_and_parameter_conflict(org, grant, feature):
    params = dict(
        organization_id=org.pk,
        feature=feature,
        reference=grant.provision_reference,
        starts_at=grant.starts_at,
        ends_at=grant.ends_at,
        seat_limit=grant.seat_limit,
    )
    before = OutboxEvent.objects.count()
    assert provision_grant(**params).pk == grant.pk
    assert OutboxEvent.objects.count() == before
    with pytest.raises(DomainError) as exc:
        provision_grant(**(params | {"seat_limit": 2}))
    assert exc.value.code == "reference_conflict"


@pytest.mark.parametrize("invalid", ["period", "capacity"])
def test_database_grant_constraints(org, feature, invalid):
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        FeatureGrant.objects.create(
            organization=org,
            feature=feature,
            provision_reference="bad",
            starts_at=now,
            ends_at=now if invalid == "period" else now + timedelta(days=1),
            seat_limit=0 if invalid == "capacity" else 1,
        )


def test_revoke_is_idempotent_and_marks_sync_pending(org, grant):
    before = ProductEntitlementSync.objects.get().revision
    for _ in range(2):
        revoke_grant(organization_id=org.pk, grant_id=grant.pk)
    assert not licensed(org)
    assert ProductEntitlementSync.objects.get().revision == before + 1
    assert OutboxEvent.objects.filter(event_type="entitlement.revoked").count() == 1
