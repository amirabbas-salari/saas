from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.entitlements.services import (
    assign_seat,
    can_use_feature,
    provision_grant,
    release_seat,
)
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Membership
from apps.organizations.services import change_membership, create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def seat(owner, org, grant, user):
    return assign_seat(actor=owner, organization_id=org.id, grant_id=grant.id, user_id=user.id)


def allowed(user, org):
    return can_use_feature(
        user=user, organization_id=org.id, product_code="hiflow", feature_code="projects"
    )


def test_purchase_does_not_implicitly_assign_access(owner, org, grant):
    assert not allowed(owner, org)
    seat(owner, org, grant, owner)
    assert allowed(owner, org)


def test_seat_assignment_is_idempotent_and_capacity_enforced(owner, org, grant, membership, member):
    first = seat(owner, org, grant, owner)
    event_count = OutboxEvent.objects.count()
    assert seat(owner, org, grant, owner).id == first.id
    assert OutboxEvent.objects.count() == event_count
    with pytest.raises(DomainError) as error:
        seat(owner, org, grant, member)
    assert error.value.code == "seat_capacity_exceeded"
    assert SeatAssignment.objects.count() == 1


def test_cannot_assign_outsider(owner, org, grant, outsider):
    with pytest.raises(Http404):
        seat(owner, org, grant, outsider)
    assert not SeatAssignment.objects.exists()


def test_cannot_assign_inactive_member(owner, org, grant, membership, member):
    membership.is_active = False
    membership.save()
    with pytest.raises(Http404):
        seat(owner, org, grant, member)


def test_grant_cannot_be_used_under_other_org(
    client, owner, org, grant, outsider, platform_operator
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    Membership.objects.create(organization=other, user=owner, role="owner")
    url = reverse("seat", args=[other.id, grant.id, owner.id])
    assert client.put(url).status_code == 404
    assert client.get(reverse("seats", args=[other.id, grant.id])).status_code == 404
    assert not SeatAssignment.objects.exists()


@pytest.mark.parametrize("state", ["expired", "future", "revoked"])
def test_inactive_grant_denies_new_and_existing_access(owner, org, grant, state):
    seat(owner, org, grant, owner)
    now = timezone.now()
    if state == "expired":
        grant.starts_at, grant.ends_at = now - timedelta(days=2), now
    elif state == "future":
        grant.starts_at, grant.ends_at = now + timedelta(days=1), now + timedelta(days=2)
    else:
        grant.revoked_at = now
    grant.save()
    assert not allowed(owner, org)
    with pytest.raises(DomainError, match="inactive"):
        seat(owner, org, grant, owner)


def test_membership_deactivation_releases_seat(owner, org, grant, membership, member):
    seat(owner, org, grant, member)
    assert allowed(member, org)
    change_membership(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="member",
        is_active=False,
    )
    assert not allowed(member, org)
    assert not SeatAssignment.objects.exists()
    seat(owner, org, grant, owner)
    assert allowed(owner, org)


def test_inactive_user_loses_access_immediately(owner, org, grant):
    seat(owner, org, grant, owner)
    owner.is_active = False
    owner.save()
    assert not allowed(owner, org)


def test_release_idempotent_even_after_expiry(owner, org, grant):
    seat(owner, org, grant, owner)
    grant.revoked_at = timezone.now()
    grant.save()
    for _ in range(2):
        release_seat(actor=owner, organization_id=org.id, grant_id=grant.id, user_id=owner.id)
    assert not SeatAssignment.objects.exists()
    assert OutboxEvent.objects.filter(event_type="seat.released").count() == 1


def test_provision_reference_replay_and_parameter_conflict(org, grant, feature):
    params = dict(
        organization_id=org.id,
        feature=feature,
        reference=grant.provision_reference,
        starts_at=grant.starts_at,
        ends_at=grant.ends_at,
        seat_limit=grant.seat_limit,
    )
    assert provision_grant(**params).id == grant.id
    with pytest.raises(DomainError) as error:
        provision_grant(**{**params, "seat_limit": 2})
    assert error.value.code == "reference_conflict"
    assert FeatureGrant.objects.count() == 1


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


def test_seat_and_membership_unique_constraints(owner, org, grant):
    seat(owner, org, grant, owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        SeatAssignment.objects.create(grant=grant, user=owner)
    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.create(organization=org, user=owner)


def test_seat_api_put_delete(client, owner, org, grant):
    url = reverse("seat", args=[org.id, grant.id, owner.id])
    assert client.put(url).status_code == 200
    assert client.put(url).status_code == 200
    assert client.get(reverse("seats", args=[org.id, grant.id])).data["count"] == 1
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 204


def test_internal_revoke_is_idempotent_and_denies_access(owner, org, grant):
    from apps.entitlements.services import revoke_grant

    seat(owner, org, grant, owner)
    assert allowed(owner, org)
    for _ in range(2):
        revoke_grant(organization_id=org.id, grant_id=grant.id)
    assert not allowed(owner, org)
    assert OutboxEvent.objects.filter(event_type="entitlement.revoked").count() == 1
