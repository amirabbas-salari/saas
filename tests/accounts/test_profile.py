import pytest
from django.urls import reverse

from apps.accounts.models import SecurityEvent
from apps.accounts.services import update_profile
from config.exceptions import DomainError

from .conftest import sign_in

pytestmark = pytest.mark.django_db


def test_profile_patch_only_changes_caller(browser, owner, outsider):
    token = sign_in(browser)
    response = browser.patch(
        reverse("accounts:me"),
        {"first_name": "  Ali  ", "last_name": ""},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200
    assert response.json()["first_name"] == "Ali"
    owner.refresh_from_db()
    outsider.refresh_from_db()
    assert owner.first_name == "Ali" and outsider.first_name == ""
    assert SecurityEvent.objects.filter(user=owner, kind="profile_updated").count() == 1
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("is_staff", True),
        ("is_superuser", True),
        ("is_active", False),
        ("email", "attacker@example.test"),
        ("username", "rename"),
        ("id", "fake-id"),
        ("password", "unsafe-change"),
        ("session_version", 0),
        ("groups", []),
        ("user_permissions", []),
        ("unknown_field", "x"),
    ],
)
def test_profile_rejects_mass_assignment(browser, owner, field, value):
    token = sign_in(browser)
    response = browser.patch(
        reverse("accounts:me"),
        {"first_name": "No partial write", field: value},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 400
    owner.refresh_from_db()
    assert owner.first_name == "" and not owner.is_staff and not owner.is_superuser
    assert not SecurityEvent.objects.filter(kind="profile_updated").exists()


@pytest.mark.parametrize("data", [{}, {"first_name": "x" * 151}, {"last_name": None}])
def test_invalid_profile_rejected(browser, owner, data):
    token = sign_in(browser)
    response = browser.patch(reverse("accounts:me"), data, format="json", HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 400


def test_profile_requires_authentication_and_csrf(browser, owner):
    assert browser.get(reverse("accounts:me")).status_code == 403
    sign_in(browser)
    assert browser.patch(reverse("accounts:me"), {"first_name": "x"}).status_code == 403


def test_legacy_me_alias_is_preserved(browser, owner):
    sign_in(browser)
    assert browser.get(reverse("me")).json() == browser.get(reverse("accounts:me")).json()


def test_profile_noop_does_not_create_security_event(owner):
    update_profile(actor=owner, changes={"first_name": ""})
    assert not SecurityEvent.objects.exists()


def test_service_also_rejects_unsafe_fields(owner):
    with pytest.raises(DomainError):
        update_profile(actor=owner, changes={"is_superuser": True})


def test_security_events_visible_only_to_owner(browser, owner, outsider):
    token = sign_in(browser)
    SecurityEvent.objects.create(user=outsider, kind="password_changed")
    response = browser.get(reverse("accounts:security-events"))
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["results"][0]["kind"] == "login"
    assert set(response.json()["results"][0]) == {"id", "kind", "created_at"}
    assert "no-store" in response["Cache-Control"]
    assert (
        browser.post(reverse("accounts:security-events"), {}, HTTP_X_CSRFTOKEN=token).status_code
        == 405
    )
