"""Explicit product exception: ONLY public password login and public signup omit CSRF."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
PASSWORD = "Strong-random-signup-password-732!"


@pytest.mark.parametrize("existing_session", [False, True])
def test_login_ignores_stale_csrf_even_with_an_existing_session(owner, member, existing_session):
    browser = APIClient(enforce_csrf_checks=True)
    if existing_session:
        browser.force_login(member)
    browser.cookies["csrftoken"] = "invalid-stale-cookie"
    response = browser.post(
        reverse("accounts:login"),
        {"username": owner.username, "password": "test-password-123"},
        format="json",
        HTTP_X_CSRFTOKEN="invalid-stale-header",
    )
    assert response.status_code == 200
    assert browser.get(reverse("accounts:me")).data["id"] == str(owner.pk)
    assert "no-store" in response["Cache-Control"]
    assert response.data["csrf_token"]  # Still available for protected writes after login.
    assert browser.post(reverse("accounts:logout")).status_code == 403
    assert (
        browser.post(
            reverse("accounts:logout"), HTTP_X_CSRFTOKEN=response.data["csrf_token"]
        ).status_code
        == 204
    )


@pytest.mark.parametrize("existing_session", [False, True])
def test_signup_ignores_csrf_but_never_logs_in_or_replaces_the_session(owner, existing_session):
    browser = APIClient(enforce_csrf_checks=True)
    if existing_session:
        browser.force_login(owner)
    response = browser.post(
        reverse("accounts:register"),
        {"username": "new-account", "password": PASSWORD, "password_confirm": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN="invalid",
        HTTP_ORIGIN="https://other.example",
    )
    assert response.status_code == 201
    user = get_user_model().objects.get(username="new-account")
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert "no-store" in response["Cache-Control"]
    me = browser.get(reverse("accounts:me"))
    if existing_session:
        assert me.data["id"] == str(owner.pk)
    else:
        assert me.status_code == 403


def test_invalid_signup_without_csrf_still_costs_ip_budget(settings):
    settings.ACCOUNTS_REGISTRATION_IP_LIMIT = 1
    browser = APIClient(enforce_csrf_checks=True)
    assert browser.post(reverse("accounts:register"), {}, format="json").status_code == 400
    assert (
        browser.post(
            reverse("accounts:register"),
            {"username": "blocked", "password": PASSWORD, "password_confirm": PASSWORD},
            format="json",
        ).status_code
        == 429
    )
    assert not get_user_model().objects.filter(username="blocked").exists()


def test_invitation_signup_and_inspection_keep_csrf_protection():
    browser = APIClient(enforce_csrf_checks=True)
    for name in ["invitation-register", "invitation-inspect", "invitation-accept"]:
        assert browser.post(reverse(name), {}, format="json").status_code == 403
