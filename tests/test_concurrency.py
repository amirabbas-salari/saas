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


def test_concurrent_legacy_assignments_are_both_rejected(owner, org, grant, member, membership):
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
    assert results == ["product_authorization_owned_by_service"] * 2
    assert SeatAssignment.objects.filter(grant=grant).count() == 0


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


def test_permission_revocation_cannot_enable_retired_assignments(
    owner, org, grant, member, membership
):
    if connection.vendor != "postgresql":
        pytest.skip("row-lock correctness requires PostgreSQL")
    from apps.integrations.models import OutboxEvent
    from apps.organizations.services import set_membership_access
    from config.exceptions import DomainError

    set_membership_access(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="product_manager",
        overrides={},
    )
    barrier = Barrier(2)

    def run(action):
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=owner.id if action == "revoke" else member.id)
            barrier.wait(timeout=10)
            if action == "revoke":
                set_membership_access(
                    actor=actor,
                    organization_id=org.id,
                    membership_id=membership.id,
                    role="product_manager",
                    overrides={"entitlements.view": False},
                )
                return "revoked"
            try:
                assign_seat(
                    actor=actor, organization_id=org.id, grant_id=grant.id, user_id=owner.id
                )
                return "assigned"
            except DomainError:
                return "denied"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, ["assign", "revoke"]))
    assert outcomes[1] == "revoked"
    events = OutboxEvent.objects.filter(organization=org)
    assert outcomes[0] == "denied"
    assert not events.filter(event_type="seat.assigned").exists()
    assert not SeatAssignment.objects.filter(grant=grant).exists()
