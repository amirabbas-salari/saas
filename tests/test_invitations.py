import hashlib
from datetime import timedelta

import pytest
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from apps.entitlements.models import SeatAssignment
from apps.integrations.models import OutboxEvent
from apps.organizations.models import Invitation, Membership
from apps.organizations.services import accept_invitation, invite_existing_user
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def test_invitation_hashed_bound_to_user_and_single_use(owner, org, outsider, member):
    invitation, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    assert invitation.token_digest == hashlib.sha256(token.encode()).hexdigest()
    assert not Membership.objects.filter(organization=org, user=member).exists()
    assert token not in str(list(OutboxEvent.objects.values("payload")))
    with pytest.raises(Http404):
        accept_invitation(actor=outsider, token=token)
    membership = accept_invitation(actor=member, token=token)
    assert membership.organization_id == org.id and membership.role == "member"
    assert not SeatAssignment.objects.exists()  # An invitation never consumes a paid seat.
    with pytest.raises(Http404):
        accept_invitation(actor=member, token=token)


def test_expired_invite_rejected(owner, org, member):
    invitation, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    Invitation.objects.filter(pk=invitation.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    with pytest.raises(Http404):
        accept_invitation(actor=member, token=token)


def test_reissue_revokes_previous_token(owner, org, member):
    old, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    new, new_token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    old.refresh_from_db()
    assert old.revoked_at is not None
    assert old.id != new.id
    with pytest.raises(Http404):
        accept_invitation(actor=member, token=token)
    assert accept_invitation(actor=member, token=new_token).is_active


def test_reinvitation_does_not_restore_admin_role(owner, org, member, membership):
    membership.role, membership.is_active = "admin", False
    membership.save()
    _, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    accepted = accept_invitation(actor=member, token=token)
    assert accepted.role == "member" and accepted.is_active


def test_cannot_invite_active_member(owner, org, member, membership):
    with pytest.raises(DomainError) as error:
        invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
    assert error.value.code == "already_member"


def test_invitation_api_returns_secret_once_no_cache(client, org, member):
    response = client.post(reverse("invitations", args=[org.id]), {"user_id": str(member.id)})
    assert response.status_code == 201
    assert "no-store" in response["Cache-Control"]
    token = response.data["token"]
    listing = client.get(reverse("invitations", args=[org.id]))
    assert listing.status_code == 200 and token not in str(listing.data)
    assert listing.data["results"][0]["state"] == "pending"
    client.force_authenticate(member)
    response = client.post(reverse("invitation-accept"), {"token": token})
    assert response.status_code == 200
    assert response.data["user_id"] == member.id


def test_member_cannot_invite_and_outsider_cannot_issue(client, org, member, membership, outsider):
    client.force_authenticate(member)
    assert (
        client.post(
            reverse("invitations", args=[org.id]), {"user_id": str(outsider.id)}
        ).status_code
        == 403
    )
    client.force_authenticate(outsider)
    assert (
        client.post(reverse("invitations", args=[org.id]), {"user_id": str(member.id)}).status_code
        == 404
    )
