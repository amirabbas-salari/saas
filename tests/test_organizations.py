import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Membership, Organization
from apps.organizations.services import change_membership, create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def test_create_org_and_owner_and_events(owner, platform_operator):
    org = create_organization(actor=platform_operator, owner=owner, name="Acme")
    assert Membership.objects.get(organization=org, user=owner).role == "owner"
    assert not Membership.objects.filter(organization=org, user=platform_operator).exists()
    assert AuditEntry.objects.filter(organization=org, action="organization.created").count() == 1
    assert OutboxEvent.objects.get(organization=org).aggregate_version == 1


def test_organization_creation_requires_idempotency_key(client):
    assert client.post(reverse("organizations"), {"name": "Acme"}).status_code == 400
    assert not Organization.objects.exists()


def test_business_and_events_rollback_together(owner, monkeypatch, platform_operator):
    def fail(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(OutboxEvent.objects, "create", fail)
    with pytest.raises(RuntimeError):
        create_organization(actor=platform_operator, owner=owner, name="Rollback")
    assert not Organization.objects.exists()
    assert not Membership.objects.exists()
    assert not AuditEntry.objects.exists()


def test_list_only_active_memberships(client, owner, org, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    response = client.get(reverse("organizations"))
    assert [row["id"] for row in response.data["results"]] == [str(org.id)]
    assert client.get(reverse("organization", args=[other.id])).status_code == 404
    Membership.objects.filter(organization=org, user=owner).update(is_active=False)
    assert client.get(reverse("organization", args=[org.id])).status_code == 404


def test_multi_organization_identity(client, owner, org, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    Membership.objects.create(organization=other, user=owner)
    assert client.get(reverse("organizations")).data["count"] == 2


def test_unauthenticated_denied():
    assert APIClient().get(reverse("organizations")).status_code == 403


def test_regular_member_cannot_manage_members(client, org, membership, member):
    client.force_authenticate(member)
    assert client.get(reverse("memberships", args=[org.id])).status_code == 403
    response = client.patch(
        reverse("membership", args=[org.id, membership.id]),
        {"role": "owner", "is_active": True},
        format="json",
    )
    assert response.status_code == 403


def test_superuser_has_no_implicit_tenant_access(client, org):
    staff = get_user_model().objects.create_superuser(username="staff", password="password")
    client.force_authenticate(staff)
    assert client.get(reverse("organization", args=[org.id])).status_code == 404
    assert client.get(reverse("memberships", args=[org.id])).status_code == 404


def test_cannot_edit_membership_of_other_org(client, org, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    target = Membership.objects.get(organization=other, user=outsider)
    response = client.patch(
        reverse("membership", args=[org.id, target.id]),
        {"role": "member", "is_active": False},
        format="json",
    )
    assert response.status_code == 404
    target.refresh_from_db()
    assert target.is_active


@pytest.mark.parametrize("role,active", [("member", True), ("owner", False)])
def test_last_owner_protected(owner, org, role, active):
    target = Membership.objects.get(organization=org, user=owner)
    with pytest.raises(DomainError, match="retain an active owner"):
        change_membership(
            actor=owner,
            organization_id=org.id,
            membership_id=target.id,
            role=role,
            is_active=active,
        )
    target.refresh_from_db()
    assert target.role == "owner" and target.is_active


def test_owner_can_promote_member(owner, org, membership):
    change_membership(
        actor=owner,
        organization_id=org.id,
        membership_id=membership.id,
        role="admin",
        is_active=True,
    )
    membership.refresh_from_db()
    assert membership.role == "admin"


def test_admin_cannot_promote_self_or_edit_owner(owner, org, membership, member):
    membership.role = "admin"
    membership.save()
    target = Membership.objects.get(organization=org, user=owner)
    for membership_id in [membership.id, target.id]:
        with pytest.raises(PermissionDenied):
            change_membership(
                actor=member,
                organization_id=org.id,
                membership_id=membership_id,
                role="owner",
                is_active=True,
            )


def test_inactive_user_cannot_create_org(owner):
    owner.is_active = False
    owner.save()
    with pytest.raises(PermissionDenied):
        create_organization(actor=owner, owner=owner, name="Blocked")


def test_blank_org_name_rejected(owner, platform_operator):
    with pytest.raises(DomainError):
        create_organization(actor=platform_operator, owner=owner, name="  ")


def test_session_csrf_protection(owner, org, outsider):
    client = APIClient(enforce_csrf_checks=True)
    client.login(username="owner", password="test-password-123")
    client.get("/api-auth/login/")
    url = reverse("invitations", args=[org.id])
    assert client.post(url, {"user_id": str(outsider.id)}).status_code == 403
    response = client.post(
        url, {"user_id": str(outsider.id)}, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value
    )
    assert response.status_code == 201


def test_audit_is_tenant_scoped(client, org, outsider, platform_operator):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    response = client.get(reverse("audit", args=[org.id]))
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert client.get(reverse("audit", args=[other.id])).status_code == 404
