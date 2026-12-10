from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.http import Http404

from apps.organizations.invitation_mail import send_one
from apps.organizations.invitations import (
    accept,
    create_invitation,
    email_token,
    register_and_join,
    revoke,
)
from apps.organizations.models import (
    Invitation,
    InvitationMail,
    Membership,
    VerifiedInvitationEmail,
)
from apps.organizations.services import create_organization
from config.exceptions import DomainError

pytestmark = [pytest.mark.postgres, pytest.mark.django_db(transaction=True)]


def race(functions):
    if connection.vendor != "postgresql":
        pytest.skip("invitation onboarding correctness requires PostgreSQL row locks")
    barrier = Barrier(len(functions))

    def run(fn):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return fn()
            except Http404:
                return "not_found"
            except DomainError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        futures = [pool.submit(run, fn) for fn in functions]
        return [f.result(timeout=30) for f in futures]


def signup(token, username):
    return register_and_join(
        token=token,
        username=username,
        password="invite-password-982!",
        password_confirm="invite-password-982!",
    )


def test_same_link_concurrent_signups_create_exactly_one_account_and_membership(owner, org):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    results = race([lambda: signup(token, "first"), lambda: signup(token, "second")])
    assert results.count("not_found") == 1
    assert get_user_model().objects.filter(username__in=["first", "second"]).count() == 1
    assert Membership.objects.filter(organization=org).count() == 2
    invitation.refresh_from_db()
    assert invitation.accepted_at


def test_revoke_and_signup_are_serialized_without_partial_account(owner, org):
    invitation, token = create_invitation(actor=owner, organization_id=org.pk)
    results = race(
        [
            lambda: signup(token, "new"),
            lambda: revoke(actor=owner, organization_id=org.pk, invitation_id=invitation.pk),
        ]
    )
    invitation.refresh_from_db()
    if results[0] == "not_found":
        assert invitation.revoked_at and not invitation.accepted_at
        assert not get_user_model().objects.filter(username="new").exists()
    else:
        assert results[1] == "invitation_already_accepted"
        assert invitation.accepted_at and not invitation.revoked_at
        assert Membership.objects.filter(organization=org, user__username="new").count() == 1


def test_existing_account_accept_and_signup_share_same_single_use_lock(owner, org, member):
    _, token = create_invitation(actor=owner, organization_id=org.pk)
    results = race([lambda: signup(token, "new"), lambda: accept(actor=member, token=token)])
    assert results.count("not_found") == 1
    assert Membership.objects.filter(organization=org).count() == 2
    assert get_user_model().objects.filter(username="new").exists() == (results[0] != "not_found")


def test_same_email_two_organizations_never_binds_two_accounts(
    owner, org, outsider, platform_operator, settings
):
    settings.INVITATION_PUBLIC_BASE_URL = "https://platform.example"
    settings.INVITATION_EMAIL_ENABLED = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.DEFAULT_FROM_EMAIL = "invite@platform.example"
    other = create_organization(actor=platform_operator, owner=outsider, name="Other")
    first, _ = create_invitation(
        actor=owner, organization_id=org.pk, email="same@example.com", delivery="email"
    )
    second, _ = create_invitation(
        actor=outsider, organization_id=other.pk, email="SAME@example.com", delivery="email"
    )
    results = race(
        [lambda: signup(email_token(first), "first"), lambda: signup(email_token(second), "second")]
    )
    assert results.count("invitation_login_required") == 1
    assert VerifiedInvitationEmail.objects.count() == 1
    assert get_user_model().objects.filter(username__in=["first", "second"]).count() == 1
    assert Invitation.objects.filter(accepted_at__isnull=False).count() == 1


def test_two_mail_workers_do_not_send_same_job_concurrently(owner, org, settings):
    from unittest.mock import patch

    settings.INVITATION_PUBLIC_BASE_URL = "https://platform.example"
    settings.INVITATION_EMAIL_ENABLED = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.DEFAULT_FROM_EMAIL = "invite@platform.example"
    create_invitation(
        actor=owner, organization_id=org.pk, email="same@example.com", delivery="email"
    )
    job = InvitationMail.objects.get()
    with patch("apps.organizations.invitation_mail.EmailMessage.send", return_value=1) as send:
        results = race([lambda: send_one(job.pk), lambda: send_one(job.pk)])
    assert sorted(results) == [False, True] and send.call_count == 1
    assert InvitationMail.objects.get().attempts == 1
