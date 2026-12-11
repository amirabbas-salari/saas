import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import LoginBucket, SecurityEvent

from .conftest import csrf, sign_in

pytestmark = pytest.mark.django_db


def test_csrf_bootstrap_is_public_sets_cookie_and_is_not_cacheable(browser):
    response = browser.get(reverse("accounts:csrf"))
    assert response.status_code == 200
    assert response.json()["csrf_token"]
    assert "csrftoken" in browser.cookies
    assert "no-store" in response["Cache-Control"]
    assert "sessionid" not in browser.cookies


def test_login_rotates_session_and_csrf_returns_only_public_fields(browser, owner):
    session = browser.session
    session["pre_login"] = True
    session.save()
    old_session_key = session.session_key
    old_csrf = csrf(browser)
    response = browser.post(
        reverse("accounts:login"),
        {"username": owner.username, "password": "test-password-123"},
        format="json",
        HTTP_X_CSRFTOKEN=old_csrf,
    )
    assert response.status_code == 200
    assert browser.session.session_key != old_session_key
    assert set(response.json()["user"]) == {"id", "username", "first_name", "last_name"}
    assert "no-store" in response["Cache-Control"]
    owner.refresh_from_db()
    assert owner.last_login is not None
    assert SecurityEvent.objects.get(user=owner).kind == "login"
    assert browser.get(reverse("accounts:me")).json()["id"] == str(owner.id)
    # Use the OLD CSRF token after login rotation: rejected.
    assert (
        browser.patch(
            reverse("accounts:me"),
            {"first_name": "Blocked"},
            format="json",
            HTTP_X_CSRFTOKEN=old_csrf,
        ).status_code
        == 403
    )
    assert (
        browser.patch(
            reverse("accounts:me"),
            {"first_name": "Allowed"},
            format="json",
            HTTP_X_CSRFTOKEN=response.json()["csrf_token"],
        ).status_code
        == 200
    )


def test_anonymous_login_without_csrf_succeeds_and_returns_token_for_later_writes(browser, owner):
    response = browser.post(
        reverse("accounts:login"),
        {"username": owner.username, "password": "test-password-123"},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["csrf_token"]
    assert SecurityEvent.objects.get().kind == "login"
    assert (
        browser.patch(reverse("accounts:me"), {"first_name": "No"}, format="json").status_code
        == 403
    )
    assert (
        browser.patch(
            reverse("accounts:me"),
            {"first_name": "Yes"},
            format="json",
            HTTP_X_CSRFTOKEN=response.json()["csrf_token"],
        ).status_code
        == 200
    )


def test_login_does_not_enforce_csrf_origin_or_supplied_token(browser, owner):
    response = browser.post(
        reverse("accounts:login"),
        {"username": owner.username, "password": "test-password-123"},
        format="json",
        HTTP_X_CSRFTOKEN="invalid",
        HTTP_ORIGIN="https://attacker.test",
    )
    # Explicit product trade-off: CSRF Origin checks no longer protect this endpoint.
    # This does not enable CORS or allow a foreign page to read the response.
    assert response.status_code == 200


@pytest.mark.parametrize("kind", ["unknown", "wrong", "inactive", "unusable"])
def test_invalid_credentials_have_same_public_response(browser, owner, kind):
    username, password = owner.username, "wrong-password"
    if kind == "unknown":
        username = "missing-user"
    elif kind == "inactive":
        owner.is_active = False
        owner.save()
        password = "test-password-123"
    elif kind == "unusable":
        owner.set_unusable_password()
        owner.save()
    response = browser.post(
        reverse("accounts:login"),
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(browser),
    )
    assert response.status_code == 400
    assert response.json() == {
        "code": "invalid_credentials",
        "detail": "Invalid username or password.",
    }
    assert not SecurityEvent.objects.exists()
    assert browser.get(reverse("accounts:me")).status_code == 403
    assert list(LoginBucket.objects.values_list("failures", flat=True)) == [1, 1]


def test_password_whitespace_is_not_trimmed(browser):
    get_user_model().objects.create_user(username="space", password="  password-with-spaces  ")
    sign_in(browser, "space", "  password-with-spaces  ")
    assert browser.get(reverse("accounts:me")).status_code == 200


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"username": "owner"},
        {"username": "owner", "password": "x", "is_staff": True},
        {"username": "owner", "password": "x" * 4097},
    ],
)
def test_login_input_validation(browser, data):
    response = browser.post(
        reverse("accounts:login"), data, format="json", HTTP_X_CSRFTOKEN=csrf(browser)
    )
    assert response.status_code == 400
    assert not LoginBucket.objects.exists()


def test_logout_is_post_only_csrf_protected_and_idempotent(browser, owner):
    token = sign_in(browser)
    assert browser.get(reverse("accounts:logout")).status_code == 405
    assert browser.post(reverse("accounts:logout")).status_code == 403
    for _ in range(2):
        assert browser.post(reverse("accounts:logout"), HTTP_X_CSRFTOKEN=token).status_code == 204
    assert browser.get(reverse("accounts:me")).status_code == 403
    assert SecurityEvent.objects.filter(user=owner, kind="logout").count() == 1


def test_anonymous_logout_also_requires_csrf(browser):
    assert browser.post(reverse("accounts:logout")).status_code == 403
    assert (
        browser.post(reverse("accounts:logout"), HTTP_X_CSRFTOKEN=csrf(browser)).status_code == 204
    )


@pytest.mark.parametrize("url", ["accounts:login", "accounts:logout"])
def test_auth_endpoints_reject_get(browser, url):
    assert browser.get(reverse(url)).status_code == 405


def test_login_view_is_not_wrapped_by_atomic_requests():
    from apps.accounts.api import LoginView

    assert "default" in LoginView.as_view()._non_atomic_requests
