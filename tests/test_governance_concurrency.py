from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection, connections
from rest_framework.exceptions import PermissionDenied

from apps.controlplane.models import PlatformOwnership, ServiceManager
from apps.controlplane.services import set_service_manager, transfer_organization, transfer_platform
from apps.integrations.models import OrganizationServiceIdentity, UserServiceIdentity
from apps.notifications.dispatches import send_dispatch
from apps.notifications.models import Delivery, Notification, NotificationDispatch
from apps.organizations.models import Membership
from apps.organizations.services import change_membership
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]
PASSWORD = "test-password-123"


@pytest.fixture(autouse=True)
def pg_only():
    if connection.vendor != "postgresql":
        pytest.skip("governance/publication concurrency requires PostgreSQL locks")


def race(functions):
    barrier = Barrier(len(functions))

    def run(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return fn()
            except PermissionDenied:
                return "forbidden"
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return [future.result(timeout=30) for future in [pool.submit(run, fn) for fn in functions]]


def test_two_platform_transfers_have_only_one_winner(owner, member, outsider):
    PlatformOwnership.objects.create(owner=owner)
    result = race(
        [
            lambda: transfer_platform(actor=owner, user_id=member.pk, current_password=PASSWORD),
            lambda: transfer_platform(actor=owner, user_id=outsider.pk, current_password=PASSWORD),
        ]
    )
    assert result.count("forbidden") == 1
    assert PlatformOwnership.objects.get().owner_id in {member.pk, outsider.pk}


def test_two_org_transfers_have_only_one_winner(owner, org, member, membership, outsider):
    other = Membership.objects.create(organization=org, user=outsider)
    result = race(
        [
            lambda: transfer_organization(
                actor=owner,
                organization_id=org.pk,
                membership_id=membership.pk,
                current_password=PASSWORD,
            ),
            lambda: transfer_organization(
                actor=owner,
                organization_id=org.pk,
                membership_id=other.pk,
                current_password=PASSWORD,
            ),
        ]
    )
    assert result.count("forbidden") == 1
    assert Membership.objects.filter(organization=org, role="owner").count() == 1


def test_duplicate_publications_have_exactly_one_snapshot(owner, org, member, membership):
    params = dict(
        actor=owner,
        organization_id=org.pk,
        idempotency_key=uuid4(),
        title="Title",
        body="Body",
        category="official_notice",
    )
    result = race([lambda: send_dispatch(**params)] * 2)
    assert result[0].pk == result[1].pk
    assert (
        NotificationDispatch.objects.count() == 1
        and Notification.objects.count() == Delivery.objects.count() == 2
    )


def test_conflicting_publications_never_overwrite(owner, org):
    params = dict(
        actor=owner, organization_id=org.pk, idempotency_key=uuid4(), title="Title", body="Body"
    )
    result = race(
        [
            lambda: send_dispatch(**params),
            lambda: send_dispatch(**(params | {"title": "Different"})),
        ]
    )
    assert result.count("dispatch_key_conflict") == 1
    assert NotificationDispatch.objects.count() == Notification.objects.count() == 1


def test_global_manager_revocation_and_send_serialize(owner, org, member, membership, feature):
    PlatformOwnership.objects.create(owner=owner)
    ServiceManager.objects.create(user=member, product=feature.product)
    OrganizationServiceIdentity.objects.create(
        product=feature.product, organization=org, external_id="org", bound_by=owner
    )
    UserServiceIdentity.objects.create(
        product=feature.product, user=member, external_id="user", bound_by=owner
    )
    result = race(
        [
            lambda: send_dispatch(
                actor=member,
                product_id=feature.product_id,
                idempotency_key=uuid4(),
                title="Title",
                body="Body",
            ),
            lambda: set_service_manager(
                actor=owner, product_id=feature.product_id, user_id=member.pk, enabled=False
            ),
        ]
    )
    assert not ServiceManager.objects.exists()
    assert NotificationDispatch.objects.count() == (0 if result[0] == "forbidden" else 1)
    with pytest.raises(PermissionDenied):
        send_dispatch(
            actor=member,
            product_id=feature.product_id,
            idempotency_key=uuid4(),
            title="Title",
            body="Body",
        )


def test_recipient_suspension_and_dispatch_serialize(owner, org, member, membership):
    result = race(
        [
            lambda: send_dispatch(
                actor=owner,
                organization_id=org.pk,
                idempotency_key=uuid4(),
                title="Title",
                body="Body",
                recipient_ids=[member.pk],
            ),
            lambda: change_membership(
                actor=owner,
                organization_id=org.pk,
                membership_id=membership.pk,
                role="member",
                is_active=False,
            ),
        ]
    )
    assert NotificationDispatch.objects.count() == (
        0 if result[0] == "invalid_dispatch_audience" else 1
    )
    membership.refresh_from_db()
    assert not membership.is_active
