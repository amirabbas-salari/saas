import hashlib
import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import SecurityEvent
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.integrations.models import OutboxEvent
from apps.organizations.invitation_mail import send_one
from apps.organizations.invitations import (
    accept,
    create_invitation,
    email_token,
    inspect,
    register_and_join,
    revoke,
)
from apps.organizations.models import (
    Invitation,
    InvitationMail,
    Membership,
    MembershipPermission,
    VerifiedInvitationEmail,
)
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db
PASSWORD = "invitation-password-482!"


def signup(token, username="new-invitee"):
    return register_and_join(
        token=token, username=username, password=PASSWORD, password_confirm=PASSWORD
    )


@pytest.fixture
def email_settings(settings):
    settings.INVITATION_PUBLIC_BASE_URL = "https://platform.example"
    settings.INVITATION_EMAIL_ENABLED = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.DEFAULT_FROM_EMAIL = "invitations@platform.example"
    return settings


def test_open_invite_registers_and_joins_atomically_without_buying_authority(owner, org):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    assert invitation.kind == "link" and invitation.invited_user_id is None
    assert inspect(token=token)["registration_allowed"]
    user, membership = signup(token)
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert user.check_password(PASSWORD)
    assert membership.organization_id == org.pk and membership.role == "member"
    assert not MembershipPermission.objects.filter(membership=membership).exists()
    assert not FeatureGrant.objects.exists() and not SeatAssignment.objects.exists()
    invitation.refresh_from_db()
    assert invitation.accepted_at
    with pytest.raises(Http404):
        signup(token, "second-invitee")
    assert not get_user_model().objects.filter(username="second-invitee").exists()


def test_open_invite_can_be_claimed_by_existing_authenticated_user(owner, org, member):
    _, token = create_invitation(actor=owner, organization_id=org.pk)
    assert accept(actor=member, token=token).user_id == member.pk


def test_user_bound_invite_never_creates_a_second_account(owner, org, member, outsider):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk, user_id=member.pk)
    assert not inspect(token=token)["registration_allowed"]
    with pytest.raises(DomainError, match="Sign in"):
        signup(token)
    with pytest.raises(Http404):
        accept(actor=outsider, token=token)
    assert not get_user_model().objects.filter(username="new-invitee").exists()
    assert accept(actor=member, token=token).role == "member"


def test_email_invite_never_returns_secret_to_inviter(client, org, email_settings):
    response = client.post(
        reverse("invitations", args=[org.pk]),
        {"email": "New@Example.com", "delivery": "email"},
        format="json",
    )
    assert response.status_code == 201
    assert response.data["token"] is None and response.data["invitation_url"] is None
    assert response.data["delivery_status"] == "queued"
    invitation = Invitation.objects.get()
    assert invitation.invited_email == "new@example.com"
    token = email_token(invitation)
    assert invitation.token_digest == hashlib.sha256(token.encode()).hexdigest()
    assert token not in json.dumps(list(OutboxEvent.objects.values("payload")))
    assert not mail.outbox
    listing = client.get(reverse("invitations", args=[org.pk]))
    assert listing.status_code == 200 and token not in str(listing.data)
    assert listing.data["results"][0]["delivery_status"] == "queued"


def test_email_worker_sends_real_link_and_signup_proves_email(owner, org, email_settings):
    invitation, token = create_invitation(
        actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
    )
    assert token is None
    job = InvitationMail.objects.get()
    assert send_one(job.pk)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["new@example.com"]
    token = email_token(invitation)
    assert "https://platform.example/join/#token=" + token in mail.outbox[0].body
    user, membership = signup(token)
    assert membership.is_active
    assert VerifiedInvitationEmail.objects.get(email="new@example.com").user_id == user.pk
    assert not send_one(job.pk) and len(mail.outbox) == 1


def test_unverified_user_email_is_not_an_identity_match(owner, org, member, email_settings):
    member.email = "victim@example.com"
    member.save()
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="victim@example.com", delivery="email"
    )
    assert invitation.invited_user_id is None
    user, membership = signup(email_token(invitation))
    assert user.pk != member.pk and membership.user_id == user.pk
    assert not Membership.objects.filter(organization=org, user=member).exists()
    assert VerifiedInvitationEmail.objects.get().user_id == user.pk


def test_email_verified_target_must_log_in(owner, org, member, outsider, email_settings):
    VerifiedInvitationEmail.objects.create(email="known@example.com", user=member)
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="KNOWN@example.com", delivery="email"
    )
    assert invitation.invited_user_id == member.pk
    token = email_token(invitation)
    assert not inspect(token=token)["registration_allowed"]
    with pytest.raises(DomainError):
        signup(token)
    with pytest.raises(Http404):
        accept(actor=outsider, token=token)
    assert accept(actor=member, token=token).role == "member"


def test_email_token_can_bind_existing_account_if_mailbox_unclaimed(
    owner, org, member, email_settings
):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="another@example.com", delivery="email"
    )
    assert accept(actor=member, token=email_token(invitation)).user_id == member.pk
    assert VerifiedInvitationEmail.objects.get().user_id == member.pk


def test_outstanding_email_invite_cannot_claim_another_verified_identity(
    owner, org, member, outsider, email_settings
):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="later@example.com", delivery="email"
    )
    VerifiedInvitationEmail.objects.create(email="later@example.com", user=member)
    with pytest.raises(DomainError) as exc:
        accept(actor=outsider, token=email_token(invitation))
    assert exc.value.code == "invitation_login_required"
    assert not Membership.objects.filter(organization=org, user=outsider).exists()
    assert accept(actor=member, token=email_token(invitation)).role == "member"


@pytest.mark.parametrize("state", ["expired", "revoked", "used", "unknown"])
def test_invalid_invitation_never_creates_or_joins_account(owner, org, state):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    if state == "expired":
        Invitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now())
    elif state == "revoked":
        revoke(actor=owner, organization_id=org.pk, invitation_id=invitation.pk)
    elif state == "used":
        signup(token, "first")
    else:
        token = "x" * 43
    before = (get_user_model().objects.count(), Membership.objects.count())
    with pytest.raises(Http404):
        signup(token)
    assert (get_user_model().objects.count(), Membership.objects.count()) == before


@pytest.mark.parametrize("failure", ["password", "username", "audit"])
def test_signup_failure_rolls_back_account_membership_identity_and_invite(
    owner, org, member, email_settings, failure
):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
    )
    token = email_token(invitation)
    before = (
        get_user_model().objects.count(),
        Membership.objects.count(),
        SecurityEvent.objects.count(),
        OutboxEvent.objects.count(),
    )
    if failure == "audit":
        with patch("apps.organizations.invitations.record_change", side_effect=RuntimeError):
            with pytest.raises(RuntimeError):
                signup(token)
    else:
        with pytest.raises(DomainError):
            register_and_join(
                token=token,
                username=member.username if failure == "username" else "new-invitee",
                password=PASSWORD,
                password_confirm="wrong" if failure == "password" else PASSWORD,
            )
    assert (
        get_user_model().objects.count(),
        Membership.objects.count(),
        SecurityEvent.objects.count(),
        OutboxEvent.objects.count(),
    ) == before
    invitation.refresh_from_db()
    assert invitation.accepted_at is None and not VerifiedInvitationEmail.objects.exists()
    assert InvitationMail.objects.get().status == "queued"


def test_resend_email_invalidates_previous_link_and_cancels_queued_mail(owner, org, email_settings):
    old, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="same@example.com", delivery="email"
    )
    new, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="SAME@example.com", delivery="email"
    )
    assert InvitationMail.objects.get(invitation=old).status == "cancelled"
    with pytest.raises(Http404):
        signup(email_token(old))
    assert signup(email_token(new))[1].is_active


def test_pending_user_invite_then_email_reissue_has_no_unique_constraint_failure(
    owner, org, member, email_settings
):
    VerifiedInvitationEmail.objects.create(email="same@example.com", user=member)
    old, token = create_invitation(actor=owner, organization_id=org.pk, user_id=member.pk)
    new, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="same@example.com", delivery="email"
    )
    with pytest.raises(Http404):
        accept(actor=member, token=token)
    assert accept(actor=member, token=email_token(new)).is_active


def test_mail_failure_is_sanitized_retried_and_never_marks_membership(owner, org, email_settings):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
    )
    job = InvitationMail.objects.get()
    with patch(
        "apps.organizations.invitation_mail.EmailMessage.send",
        side_effect=RuntimeError("secret credentials and token"),
    ):
        assert not send_one(job.pk)
    job.refresh_from_db()
    assert job.status == "queued" and job.attempts == 1 and job.last_error == "RuntimeError"
    assert job.next_attempt_at > timezone.now()
    assert not send_one(job.pk)  # Backoff respected.
    assert not Membership.objects.exclude(user=owner).exists()
    assert not VerifiedInvitationEmail.objects.exists()
    InvitationMail.objects.filter(pk=job.pk).update(next_attempt_at=timezone.now(), attempts=4)
    with patch("apps.organizations.invitation_mail.EmailMessage.send", return_value=0):
        assert not send_one(job.pk)
    job.refresh_from_db()
    assert job.status == "failed" and job.attempts == 5
    assert not send_one(job.pk)


@pytest.mark.parametrize("state", ["expired", "revoked", "accepted"])
def test_worker_does_not_send_invalid_invitation(owner, org, member, email_settings, state):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
    )
    if state == "expired":
        Invitation.objects.filter(pk=invitation.pk).update(expires_at=timezone.now())
    elif state == "revoked":
        revoke(actor=owner, organization_id=org.pk, invitation_id=invitation.pk)
    else:
        accept(actor=member, token=email_token(invitation))
    assert not send_one(InvitationMail.objects.get().pk)
    assert not mail.outbox
    assert InvitationMail.objects.get().status == "cancelled"


def test_worker_command_and_key_rotation_fail_closed(owner, org, email_settings):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
    )
    output = StringIO()
    email_settings.SECRET_KEY = "rotated-new-key"
    call_command("send_invitation_emails", limit=2, stdout=output)
    assert "accepted by mail backend: 0" in output.getvalue()
    assert not mail.outbox and InvitationMail.objects.get().last_error == "ValueError"


@pytest.mark.parametrize(
    "origin",
    [
        "http://untrusted.example",
        "https://user:pass@example.com",
        "https://example.com/path",
        "https://example.com?next=bad",
        "//example.com",
        "https://example.com:bad",
        "https://[broken",
        "https://example.com:0",
    ],
)
def test_mail_origin_is_explicit_validated_and_never_request_host(
    owner, org, email_settings, origin
):
    email_settings.INVITATION_PUBLIC_BASE_URL = origin
    email_settings.DEBUG = False
    with pytest.raises(DomainError):
        create_invitation(
            actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
        )
    assert not Invitation.objects.exists() and not InvitationMail.objects.exists()


def test_unconfigured_email_is_503_and_no_false_success(client, org, settings):
    settings.INVITATION_EMAIL_ENABLED = False
    response = client.post(
        reverse("invitations", args=[org.pk]),
        {"delivery": "email", "email": "new@example.com"},
        format="json",
    )
    assert response.status_code == 503 and not Invitation.objects.exists()


def test_manual_open_link_and_no_secret_exposure_in_listing(client, org):
    response = client.post(
        reverse("invitations", args=[org.pk]), {"delivery": "link"}, format="json"
    )
    assert response.status_code == 201
    token = response.data["token"]
    assert response.data["invitation_url"] == "/join/#token=" + token
    listing = client.get(reverse("invitations", args=[org.pk]))
    assert token not in str(listing.data) and "invitation_url" not in str(listing.data)


def browser_with_csrf():
    browser = APIClient(enforce_csrf_checks=True)
    assert browser.get(reverse("invitation-landing")).status_code == 200
    return browser


def test_landing_get_is_public_safe_and_not_a_membership_action(owner, org):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    browser = browser_with_csrf()
    response = browser.get(reverse("invitation-landing"))
    assert "no-store" in response["Cache-Control"]
    assert response["Referrer-Policy"] == "no-referrer"
    assert response["X-Robots-Tag"] == "noindex, nofollow"
    assert "history.replaceState" in response.content.decode()
    assert token not in response.content.decode()
    invitation.refresh_from_db()
    assert invitation.accepted_at is None and Membership.objects.count() == 1


def test_real_csrf_signup_invite_flow_and_no_automatic_login(owner, org):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    browser = browser_with_csrf()
    url = reverse("invitation-register")
    data = {
        "token": token,
        "username": "new-invitee",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    }
    assert browser.post(url, data, format="json").status_code == 403
    csrf = browser.cookies["csrftoken"].value
    assert (
        browser.post(
            reverse("invitation-inspect"), {"token": token}, format="json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 200
    )
    response = browser.post(url, data, format="json", HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 201 and response.data["membership"]["role"] == "member"
    assert browser.get(reverse("me")).status_code == 403
    assert (
        browser.post(
            reverse("accounts:login"),
            {"username": "new-invitee", "password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
        ).status_code
        == 200
    )
    assert browser.get(reverse("accounts:organizations")).data["count"] == 1
    assert browser.get(reverse("billing-plans", args=[org.pk])).status_code == 403


@pytest.mark.parametrize("endpoint", ["invitation-inspect", "invitation-register"])
def test_public_invitation_csrf_origin_unknown_fields_and_committed_budget(
    owner, org, settings, endpoint
):
    _, token = create_invitation(actor=owner, organization_id=org.pk)
    settings.INVITATION_PUBLIC_IP_LIMIT = 1
    browser = browser_with_csrf()
    csrf = browser.cookies["csrftoken"].value
    url = reverse(endpoint)
    assert (
        browser.post(
            url,
            {"token": token},
            format="json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_ORIGIN="https://evil.example",
        ).status_code
        == 403
    )
    data = {"token": token, "organization_id": str(org.pk), "role": "owner"}
    assert browser.post(url, data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code == 400
    assert browser.post(url, data, format="json", HTTP_X_CSRFTOKEN=csrf).status_code == 429
    assert not get_user_model().objects.filter(username="new-invitee").exists()


def test_invitation_issue_budget_and_permission_checks(client, org, member, membership, settings):
    settings.INVITATION_ISSUE_USER_LIMIT = 1
    url = reverse("invitations", args=[org.pk])
    assert client.post(url, {"extra": True}, format="json").status_code == 400
    assert client.post(url, {}, format="json").status_code == 429
    client.force_authenticate(member)
    assert client.get(url).status_code == 403
    assert client.post(url, {}, format="json").status_code == 403


def test_revoke_is_tenant_safe_idempotent_and_not_membership_removal(
    client, owner, org, outsider, platform_operator
):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    assert (
        client.post(reverse("invitation-revoke", args=[other.pk, invitation.pk])).status_code == 404
    )
    url = reverse("invitation-revoke", args=[org.pk, invitation.pk])
    assert client.post(url).status_code == 204
    assert client.post(url).status_code == 204
    assert OutboxEvent.objects.filter(event_type="invitation.revoked").count() == 1
    with pytest.raises(Http404):
        signup(token)
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    signup(token)
    assert (
        client.post(reverse("invitation-revoke", args=[org.pk, invitation.pk])).status_code == 409
    )


def test_invite_creation_mail_and_audit_rollback_together(owner, org, email_settings):
    with patch("apps.organizations.invitations.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            create_invitation(
                actor=owner, organization_id=org.pk, email="new@example.com", delivery="email"
            )
    assert not Invitation.objects.exists() and not InvitationMail.objects.exists()


@pytest.mark.parametrize(
    "data",
    [
        {"user_id": str(uuid.uuid4()), "email": "new@example.com", "delivery": "email"},
        {"email": "new@example.com", "delivery": "link"},
        {"delivery": "email"},
        {"email": "bad", "delivery": "email"},
        {"role": "owner"},
        {"delivery": "sms"},
    ],
)
def test_invalid_invitation_input_cannot_change_target_or_privilege(client, org, data):
    assert (
        client.post(reverse("invitations", args=[org.pk]), data, format="json").status_code == 400
    )
    assert not Invitation.objects.exists()


def test_database_disallows_targetless_legacy_invite(org):
    with pytest.raises(IntegrityError), transaction.atomic():
        Invitation.objects.create(
            organization=org, token_digest="x" * 64, expires_at=timezone.now() + timedelta(days=1)
        )


def test_invitation_list_is_tenant_scoped_and_read_only_secrets(
    client, owner, org, outsider, platform_operator
):
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    first, first_token = create_invitation(actor=owner, organization_id=org.pk)
    _, second_token = create_invitation(actor=outsider, organization_id=other.pk)
    response = client.get(reverse("invitations", args=[org.pk]))
    assert response.data["count"] == 1
    assert response.data["results"][0]["id"] == str(first.pk)
    assert first_token not in str(response.data) and second_token not in str(response.data)
    assert client.get(reverse("invitations", args=[other.pk])).status_code == 404
    for endpoint in ["invitation-inspect", "invitation-register"]:
        assert client.get(reverse(endpoint), {"token": first_token}).status_code == 405


def test_inactive_account_cannot_accept_even_with_stale_actor_object(owner, org, member):
    _, token = create_invitation(actor=owner, organization_id=org.pk, user_id=member.pk)
    get_user_model().objects.filter(pk=member.pk).update(is_active=False)
    assert member.is_active
    with pytest.raises(Http404):
        accept(actor=member, token=token)
    assert not Membership.objects.filter(user=member, organization=org).exists()


def test_mail_dispatch_is_transactionally_persisted_before_network(owner, org, email_settings):
    invitation, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="test@example.com", delivery="email"
    )
    job = InvitationMail.objects.get()
    output = StringIO()
    call_command("send_invitation_emails", limit=1, stdout=output)
    assert "accepted by mail backend: 1" in output.getvalue()
    assert len(mail.outbox) == 1
    assert email_token(invitation) in mail.outbox[0].body
    output = StringIO()
    call_command("send_invitation_emails", limit=1, stdout=output)
    assert "Processed: 0" in output.getvalue() and len(mail.outbox) == 1
    job.refresh_from_db()
    assert job.sent_at and job.status == "sent"
