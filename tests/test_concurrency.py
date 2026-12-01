from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections

from apps.entitlements.models import SeatAssignment
from apps.entitlements.services import assign_seat
from apps.organizations.models import Membership
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def test_last_seat_is_not_oversold(owner, org, grant, member, membership):
    if connection.vendor != "postgresql":
        pytest.skip("row-lock correctness requires PostgreSQL")
    barrier = Barrier(2)

    def attempt(user_id):
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=owner.id)
            barrier.wait(timeout=10)
            try:
                assign_seat(actor=actor, organization_id=org.id, grant_id=grant.id, user_id=user_id)
                return "assigned"
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [owner.id, member.id]))
    assert sorted(results) == ["assigned", "seat_capacity_exceeded"]
    assert SeatAssignment.objects.filter(grant=grant).count() == 1


def test_two_owners_cannot_both_remove_themselves(owner, org, member, membership):
    if connection.vendor != "postgresql":
        pytest.skip("row-lock correctness requires PostgreSQL")
    from apps.organizations.services import change_membership

    membership.role = "owner"
    membership.save()
    owner_membership = Membership.objects.get(organization=org, user=owner)
    barrier = Barrier(2)

    def demote(pair):
        user_id, membership_id = pair
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=user_id)
            barrier.wait(timeout=10)
            try:
                change_membership(
                    actor=actor,
                    organization_id=org.id,
                    membership_id=membership_id,
                    role="member",
                    is_active=True,
                )
                return "changed"
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(demote, [(owner.id, owner_membership.id), (member.id, membership.id)])
        )
    assert sorted(results) == ["changed", "last_owner"]
    assert Membership.objects.filter(organization=org, role="owner", is_active=True).count() == 1
