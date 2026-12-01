import pytest
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.test import override_settings
from django.urls import reverse
from django.utils.crypto import get_random_string
from rest_framework.test import APIClient

from apps.accounts.models import SecurityEvent
from apps.accounts.services import change_password, revoke_all_sessions

from .conftest import sign_in

pytestmark = pytest.mark.django_db
NEW_PASSWORD = "ViOlet-sky_83921!trails"


def change(browser, token, **overrides):
    data = {
        "current_password": "test-password-123",
        "new_password": NEW_PASSWORD,
        "new_password_confirm": NEW_PASSWORD,
        **overrides,
    }
    return browser.post(
        reverse("accounts:password-change"), data, format="json", HTTP_X_CSRFTOKEN=token
    )


def test_password_change_keeps_current_session_invalidates_others(browser, owner):
    token = sign_in(browser)
    other = APIClient(enforce_csrf_checks=True)
    sign_in(other)
    old_key = browser.session.session_key
    old_hash = owner.password
    response = change(browser, token)
    assert response.status_code == 204
    owner.refresh_from_db()
    assert owner.check_password(NEW_PASSWORD) and owner.password != old_hash
    assert browser.session.session_key != old_key
    assert browser.get(reverse("accounts:me")).status_code == 200
    assert other.get(reverse("accounts:me")).status_code == 403
    assert SecurityEvent.objects.filter(user=owner, kind="password_changed").count() == 1
    sign_in(APIClient(enforce_csrf_checks=True), password=NEW_PASSWORD)


@pytest.mark.parametrize(
    "overrides",
    [
        {"current_password": "wrong"},
        {"new_password_confirm": "mismatch"},
        {"new_password": "short", "new_password_confirm": "short"},
        {"new_password": "password", "new_password_confirm": "password"},
        {"new_password": "123456789", "new_password_confirm": "123456789"},
        {"new_password": "test-password-123", "new_password_confirm": "test-password-123"},
        {"is_staff": True},
    ],
)
def test_invalid_password_change_leaves_credentials_unchanged(browser, owner, overrides):
    token = sign_in(browser)
    before = owner.password
    assert change(browser, token, **overrides).status_code == 400
    owner.refresh_from_db()
    assert owner.password == before
    assert not SecurityEvent.objects.filter(kind="password_changed").exists()


def test_password_change_requires_auth_and_csrf(browser, owner):
    assert browser.post(reverse("accounts:password-change"), {}).status_code == 403
    sign_in(browser)
    assert browser.post(reverse("accounts:password-change"), {}).status_code == 403


def test_revoke_all_invalidates_current_and_other_sessions_but_not_other_users(
    browser, owner, outsider
):
    token = sign_in(browser)
    other = APIClient(enforce_csrf_checks=True)
    third = APIClient(enforce_csrf_checks=True)
    sign_in(other)
    sign_in(third, username="outsider")
    cookie = browser.cookies[settings.SESSION_COOKIE_NAME].value
    response = browser.post(reverse("accounts:revoke-sessions"), HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 204
    owner.refresh_from_db()
    assert owner.session_version == 1
    assert browser.get(reverse("accounts:me")).status_code == 403
    assert other.get(reverse("accounts:me")).status_code == 403
    # A copied cookie is also invalid; no need to enumerate session rows.
    replay = APIClient()
    replay.cookies[settings.SESSION_COOKIE_NAME] = cookie
    assert replay.get(reverse("accounts:me")).status_code == 403
    assert third.get(reverse("accounts:me")).status_code == 200
    assert SecurityEvent.objects.filter(user=owner, kind="sessions_revoked").count() == 1
    # Account remains usable with credentials.
    sign_in(browser)


def test_session_revocation_requires_csrf(browser, owner):
    sign_in(browser)
    assert browser.post(reverse("accounts:revoke-sessions")).status_code == 403
    owner.refresh_from_db()
    assert owner.session_version == 0


def test_unusable_password_cannot_be_changed_by_password_flow(owner):
    from config.exceptions import DomainError

    owner.set_unusable_password()
    owner.save()
    with pytest.raises(DomainError):
        change_password(actor=owner, current_password="anything", new_password=NEW_PASSWORD)


def test_security_event_failure_rolls_back_password_and_revocation(owner, monkeypatch):
    old_password = owner.password

    def fail(*args, **kwargs):
        raise RuntimeError("security log unavailable")

    monkeypatch.setattr(SecurityEvent.objects, "create", fail)
    with pytest.raises(RuntimeError):
        change_password(
            actor=owner, current_password="test-password-123", new_password=NEW_PASSWORD
        )
    owner.refresh_from_db()
    assert owner.password == old_password
    with pytest.raises(RuntimeError):
        revoke_all_sessions(actor=owner)
    owner.refresh_from_db()
    assert owner.session_version == 0


def test_session_hash_supports_secret_key_rotation(owner):
    old_key = get_random_string(64)
    new_key = get_random_string(64)
    with override_settings(SECRET_KEY=old_key):
        old_hash = owner.get_session_auth_hash()
    with override_settings(SECRET_KEY=new_key, SECRET_KEY_FALLBACKS=[old_key]):
        assert owner.get_session_auth_hash() != old_hash
        assert old_hash in list(owner.get_session_auth_fallback_hash())


def test_password_auth_with_production_hasher(browser, owner):
    # Main suite uses a fast hasher; exercise actual PBKDF2 verification too.
    with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"]):
        owner.password = make_password("test-password-123", hasher="pbkdf2_sha256")
        owner.save()
        sign_in(browser)
        assert browser.get(reverse("accounts:me")).status_code == 200
