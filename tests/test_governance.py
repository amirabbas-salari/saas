from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.http import Http404
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.accounts.access import access_for
from apps.billing.models import Order
from apps.controlplane.models import (
    GovernanceEvent,
    OrganizationServiceManager,
    PlatformOwnership,
    ServiceManager,
)
from apps.controlplane.services import set_service_manager, transfer_organization, transfer_platform
from apps.organizations.models import Membership, MembershipPermission
from apps.organizations.services import change_membership, set_membership_access

pytestmark = pytest.mark.django_db
PASSWORD = "test-password-123"


def test_bootstrap_is_explicit_single_use_and_not_superuser(owner, member):
    call_command("bootstrap_platform_owner", username=owner.username, stdout=StringIO())
    assert PlatformOwnership.objects.get().owner_id == owner.pk
    assert GovernanceEvent.objects.get().action == "platform.initialized"
    with pytest.raises(CommandError):
        call_command("bootstrap_platform_owner", username=member.username)
    owner.refresh_from_db()
    assert not owner.is_staff and not owner.is_superuser


def test_platform_transfer_password_fresh_authority_and_role_cleanup(
    owner, member, feature, client
):
    PlatformOwnership.objects.create(owner=owner)
    ServiceManager.objects.create(product=feature.product, user=owner)
    url = reverse("platform-transfer")
    assert (
        client.post(
            url, {"user_id": str(member.pk), "current_password": "wrong"}, format="json"
        ).status_code
        == 403
    )
    assert PlatformOwnership.objects.get().owner_id == owner.pk
    response = client.post(
        url, {"user_id": str(member.pk), "current_password": PASSWORD}, format="json"
    )
    assert response.status_code == 204
    assert PlatformOwnership.objects.get().owner_id == member.pk
    assert not ServiceManager.objects.filter(user=owner).exists()
    assert (
        client.post(
            url, {"user_id": str(owner.pk), "current_password": PASSWORD}, format="json"
        ).status_code
        == 403
    )
    member.refresh_from_db()
    assert not member.is_staff and not member.is_superuser
    assert not access_for(owner)["platform"]["is_owner"]


def test_organization_transfer_promotes_target_demotes_caller_without_stale_grants(
    owner, org, member, membership, feature, client
):
    current = Membership.objects.get(organization=org, user=owner)
    OrganizationServiceManager.objects.create(product=feature.product, membership=current)
    MembershipPermission.objects.create(
        membership=membership, code="notifications.send", is_allowed=False
    )
    response = client.post(
        reverse("organization-transfer", args=[org.pk]),
        {"membership_id": str(membership.pk), "current_password": PASSWORD},
        format="json",
    )
    assert response.status_code == 204
    current.refresh_from_db()
    membership.refresh_from_db()
    assert current.role == "member" and membership.role == "owner"
    assert (
        not current.permission_overrides.exists() and not membership.permission_overrides.exists()
    )
    assert not OrganizationServiceManager.objects.filter(membership=current).exists()
    assert not Order.objects.exists()
    assert (
        client.post(
            reverse("organization-transfer", args=[org.pk]),
            {"membership_id": str(current.pk), "current_password": PASSWORD},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "kind", ["wrong_password", "inactive_member", "inactive_user", "foreign_member"]
)
def test_transfer_invalid_target_or_password_is_atomic(owner, org, member, membership, kind):
    password = PASSWORD
    if kind == "wrong_password":
        password = "wrong"
    if kind == "inactive_member":
        membership.is_active = False
        membership.save()
    if kind == "inactive_user":
        member.is_active = False
        member.save()
    if kind == "foreign_member":
        from apps.organizations.models import Organization

        membership.organization = Organization.objects.create(name="Other")
        membership.save()
    with pytest.raises((PermissionDenied, Http404)):
        transfer_organization(
            actor=owner,
            organization_id=org.pk,
            membership_id=membership.pk,
            current_password=password,
        )
    assert Membership.objects.get(organization=org, user=owner).role == "owner"
    assert not GovernanceEvent.objects.exists()


def test_organization_transfer_event_failure_rolls_back_roles(owner, org, member, membership):
    with patch("apps.controlplane.services.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            transfer_organization(
                actor=owner,
                organization_id=org.pk,
                membership_id=membership.pk,
                current_password=PASSWORD,
            )
    membership.refresh_from_db()
    assert membership.role == "member"
    assert Membership.objects.get(organization=org, user=owner).role == "owner"


def test_platform_transfer_event_failure_rolls_back_owner(owner, member):
    PlatformOwnership.objects.create(owner=owner)
    with patch(
        "apps.controlplane.services.GovernanceEvent.objects.create", side_effect=RuntimeError
    ):
        with pytest.raises(RuntimeError):
            transfer_platform(actor=owner, user_id=member.pk, current_password=PASSWORD)
    assert PlatformOwnership.objects.get().owner_id == owner.pk


def test_no_staff_or_admin_bypass_for_ownership_or_service_management(
    owner, org, member, membership, feature, platform_operator, client
):
    PlatformOwnership.objects.create(owner=owner)
    membership.role = "admin"
    membership.save()
    for actor in [member, platform_operator]:
        client.force_authenticate(actor)
        assert (
            client.post(
                reverse("platform-transfer"),
                {"user_id": str(actor.pk), "current_password": PASSWORD},
                format="json",
            ).status_code
            == 403
        )
        assert (
            client.put(
                reverse("platform-service-managers", args=[feature.product_id]),
                {"user_id": str(actor.pk), "enabled": True},
                format="json",
            ).status_code
            == 403
        )
        assert client.post(
            reverse("organization-transfer", args=[org.pk]),
            {"membership_id": str(membership.pk), "current_password": PASSWORD},
            format="json",
        ).status_code in {403, 404}


def test_manager_assignment_is_scoped_idempotent_and_revocable(
    owner, org, member, membership, feature, client
):
    PlatformOwnership.objects.create(owner=owner)
    global_url = reverse("platform-service-managers", args=[feature.product_id])
    local_url = reverse("organization-service-managers", args=[org.pk, feature.product_id])
    body = {"user_id": str(member.pk), "enabled": True}
    for url in [global_url, local_url]:
        assert client.put(url, body, format="json").status_code == 204
        assert client.put(url, body, format="json").status_code == 204
    assert ServiceManager.objects.count() == OrganizationServiceManager.objects.count() == 1
    assert GovernanceEvent.objects.filter(action="service.manager_assigned").count() == 1
    client.force_authenticate(member)
    assert (
        client.put(
            global_url, {"user_id": str(member.pk), "enabled": False}, format="json"
        ).status_code
        == 403
    )
    assert client.put(local_url, body, format="json").status_code == 403
    member.is_active = False
    member.save()
    client.force_authenticate(owner)
    for url in [global_url, local_url]:
        assert client.put(url, body | {"enabled": False}, format="json").status_code == 204
    assert not ServiceManager.objects.exists() and not OrganizationServiceManager.objects.exists()


def test_suspension_clears_local_manager_authority(owner, org, member, membership, feature):
    set_service_manager(
        actor=owner,
        product_id=feature.product_id,
        organization_id=org.pk,
        user_id=member.pk,
        enabled=True,
    )
    change_membership(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        is_active=False,
    )
    assert not OrganizationServiceManager.objects.exists()


def test_me_has_effective_scoped_permissions_on_both_aliases(
    client, owner, org, member, membership, feature
):
    PlatformOwnership.objects.create(owner=member)
    ServiceManager.objects.create(user=member, product=feature.product)
    OrganizationServiceManager.objects.create(membership=membership, product=feature.product)
    set_membership_access(
        actor=owner,
        organization_id=org.pk,
        membership_id=membership.pk,
        role="member",
        overrides={"notifications.send": True, "sections.view": False},
    )
    client.force_authenticate(member)
    for url in [reverse("me"), reverse("accounts:me")]:
        response = client.get(url)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        data = response.data["access"]
        assert data["platform"]["is_owner"] is True
        assert data["platform"]["managed_service_ids"] == [str(feature.product_id)]
        scope = data["organizations"][0]
        assert scope["organization_id"] == str(org.pk)
        assert scope["permissions"] == ["notifications.send"]
        assert not scope["can_transfer_ownership"]
        assert scope["managed_service_ids"] == [str(feature.product_id)]
    membership.is_active = False
    membership.save()
    assert client.get(reverse("me")).data["access"]["organizations"] == []


def test_transfer_csrf_and_committed_invalid_password_budget(owner, member, settings):
    PlatformOwnership.objects.create(owner=owner)
    settings.GOVERNANCE_USER_LIMIT = 1
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    body = {"user_id": str(member.pk), "current_password": "bad"}
    assert browser.post(reverse("platform-transfer"), body, format="json").status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    assert (
        browser.post(
            reverse("platform-transfer"), body, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 403
    )
    assert (
        browser.post(
            reverse("platform-transfer"),
            body | {"current_password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        ).status_code
        == 429
    )
    assert PlatformOwnership.objects.get().owner_id == owner.pk


def test_self_transfer_is_noop_and_unknown_fields_rejected(client, owner, org):
    PlatformOwnership.objects.create(owner=owner)
    body = {"user_id": str(owner.pk), "current_password": PASSWORD}
    assert client.post(reverse("platform-transfer"), body, format="json").status_code == 204
    assert not GovernanceEvent.objects.exists()
    assert (
        client.post(
            reverse("platform-transfer"), body | {"is_superuser": True}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.put(
            reverse("platform-service-managers", args=[uuid4()]),
            {"user_id": str(owner.pk), "enabled": 1},
            format="json",
        ).status_code
        == 400
    )


def test_owner_can_list_managers_but_managers_cannot_inspect_other_assignments(
    client, owner, org, member, membership, feature
):
    PlatformOwnership.objects.create(owner=owner)
    ServiceManager.objects.create(user=member, product=feature.product)
    OrganizationServiceManager.objects.create(membership=membership, product=feature.product)
    urls = [
        reverse("platform-service-managers", args=[feature.product_id]),
        reverse("organization-service-managers", args=[org.pk, feature.product_id]),
    ]
    for url in urls:
        response = client.get(url)
        assert response.data["count"] == 1
        assert response.data["results"][0] == {
            "product_id": str(feature.product_id),
            "user_id": str(member.pk),
        }
    client.force_authenticate(member)
    for url in urls:
        assert client.get(url).status_code == 403
