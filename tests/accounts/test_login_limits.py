from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth import authenticate
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import LoginBucket

from .conftest import csrf

pytestmark = pytest.mark.django_db


def attempt(browser, token, username="owner", password="wrong", **headers):
    return browser.post(
        reverse("accounts:login"),
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=token,
        **headers,
    )


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=2, ACCOUNTS_LOGIN_IP_LIMIT=10)
def test_pair_limit_blocks_even_correct_password_and_counters_survive_api_error(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token).status_code == 400
    assert attempt(browser, token).status_code == 400
    response = attempt(browser, token, password="test-password-123")
    assert response.status_code == 429
    assert 1 <= int(response["Retry-After"]) <= 900
    assert sorted(LoginBucket.objects.values_list("failures", flat=True)) == [2, 2]
    assert browser.get(reverse("accounts:me")).status_code == 403


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=5, ACCOUNTS_LOGIN_IP_LIMIT=2)
def test_ip_limit_handles_username_spraying(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token, username="unknown1").status_code == 400
    assert attempt(browser, token, username="unknown2").status_code == 400
    assert attempt(browser, token, password="test-password-123").status_code == 429
    # Once the IP is blocked, new usernames do not allocate additional pair buckets.
    count = LoginBucket.objects.count()
    assert attempt(browser, token, username="unknown3").status_code == 429
    assert LoginBucket.objects.count() == count


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=1)
def test_forwarded_for_spoof_does_not_bypass_limit(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token, HTTP_X_FORWARDED_FOR="203.0.113.1").status_code == 400
    assert (
        attempt(
            browser, token, password="test-password-123", HTTP_X_FORWARDED_FOR="203.0.113.2"
        ).status_code
        == 429
    )


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=1)
def test_username_case_variants_share_failure_budget(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token, username="OWNER").status_code == 400
    assert attempt(browser, token, password="test-password-123").status_code == 429


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=1)
def test_expired_window_allows_login_without_purge(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token).status_code == 400
    LoginBucket.objects.update(window_started_at=timezone.now() - timedelta(seconds=901))
    response = attempt(browser, token, password="test-password-123")
    assert response.status_code == 200
    assert set(LoginBucket.objects.values_list("failures", flat=True)) == {0}


def test_success_resets_pair_not_ip_budget(browser, owner):
    token = csrf(browser)
    assert attempt(browser, token).status_code == 400
    assert attempt(browser, token, password="test-password-123").status_code == 200
    assert sorted(LoginBucket.objects.values_list("failures", flat=True)) == [0, 1]


@override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=1)
@pytest.mark.parametrize("path", ["/api-auth/login/", "/admin/login/"])
def test_existing_form_login_paths_cannot_bypass_shared_backend(browser, owner, path):
    owner.is_staff = True
    owner.save()
    token = csrf(browser)
    response = browser.post(
        path, {"username": "owner", "password": "wrong", "csrfmiddlewaretoken": token}
    )
    assert response.status_code == 200  # Form re-render with invalid credentials.
    response = browser.post(
        path, {"username": "owner", "password": "test-password-123", "csrfmiddlewaretoken": token}
    )
    assert response.status_code == 200  # No redirect, no authenticated session.
    assert browser.get(reverse("accounts:me")).status_code == 403
    assert attempt(browser, token, password="test-password-123").status_code == 429


def test_bucket_keys_do_not_contain_raw_identifiers(owner):
    request = RequestFactory().post("/", REMOTE_ADDR="203.0.113.88")
    authenticate(request=request, username="owner", password="wrong")
    keys = list(LoginBucket.objects.values_list("key", flat=True))
    assert len(keys) == 2
    assert all(len(key) == 64 and "owner" not in key and "203.0.113.88" not in key for key in keys)


def test_purge_preserves_active_windows_and_security_history():
    now = timezone.now()
    LoginBucket.objects.create(key="old", failures=3, window_started_at=now - timedelta(days=2))
    LoginBucket.objects.create(key="new", failures=2, window_started_at=now)
    out = StringIO()
    call_command("purge_login_buckets", stdout=out)
    assert list(LoginBucket.objects.values_list("key", flat=True)) == ["new"]
    assert "Deleted 1" in out.getvalue()
    with pytest.raises(CommandError):
        call_command("purge_login_buckets", older_than_hours=0)


@pytest.mark.parametrize("value", [0, -1, True, "5"])
def test_invalid_login_limit_settings_fail_system_check(value):
    from apps.accounts.checks import account_security_settings

    with override_settings(ACCOUNTS_LOGIN_PAIR_LIMIT=value):
        assert any(error.id == "accounts.E001" for error in account_security_settings(None))


def test_insecure_password_backend_fallback_fails_system_check():
    from apps.accounts.checks import account_security_settings

    with override_settings(
        AUTHENTICATION_BACKENDS=[
            "apps.accounts.backends.RateLimitedModelBackend",
            "django.contrib.auth.backends.ModelBackend",
        ]
    ):
        assert any(error.id == "accounts.E002" for error in account_security_settings(None))
