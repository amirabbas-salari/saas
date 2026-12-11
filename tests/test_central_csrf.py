"""Exercise real middleware, not just SessionAuthentication or per-view decorators."""

import pytest
from django.http import JsonResponse
from django.urls import path
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.test import APIClient
from rest_framework.views import APIView

from apps.accounts.api import CSRFView
from apps.accounts.checks import centralized_csrf_settings

pytestmark = pytest.mark.django_db


class ProbeSerializer(serializers.Serializer):
    ok = serializers.BooleanField()


class AnonymousWriteView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses=ProbeSerializer)
    def post(self, request):
        return Response({"ok": True})


class SessionWriteView(AnonymousWriteView):
    authentication_classes = [SessionAuthentication]


def html_write(request):
    return JsonResponse({"ok": True})


urlpatterns = [
    path("anonymous/", AnonymousWriteView.as_view()),
    path("session/", SessionWriteView.as_view()),
    path("csrf/", CSRFView.as_view()),
    path("html/", html_write),
]


@pytest.fixture(autouse=True)
def urls(settings):
    settings.ROOT_URLCONF = __name__


@pytest.mark.parametrize("url", ["/anonymous/", "/session/", "/html/"])
def test_middleware_covers_new_undecorated_anonymous_and_html_views(url):
    browser = APIClient(enforce_csrf_checks=True)
    rejected = browser.post(url, {}, format="json")
    assert rejected.status_code == 403
    if url != "/html/":
        assert "no-store" in rejected["Cache-Control"]
    token = browser.get("/csrf/").data["csrf_token"]
    assert browser.post(url, {}, format="json", HTTP_X_CSRFTOKEN=token).status_code == 200
    assert (
        browser.post(
            url, {}, format="json", HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN="https://attacker.example"
        ).status_code
        == 403
    )


def test_setting_is_shared_by_middleware_and_schema_without_view_metadata(settings, owner):
    settings.API_CSRF_EXEMPT_VIEWS = {f"{__name__}.SessionWriteView": ("POST",)}
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    assert browser.post("/session/", {}, format="json").status_code == 200
    assert browser.post("/anonymous/", {}, format="json").status_code == 403
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert "csrfAuth" not in str(schema["paths"]["/session/"]["post"].get("security", []))
    assert schema["paths"]["/anonymous/"]["post"]["security"] == [{"csrfAuth": []}]
    assert not centralized_csrf_settings(None)


def test_empty_exemptions_protects_login_and_registration_too(settings):
    settings.ROOT_URLCONF = "config.urls"
    settings.API_CSRF_EXEMPT_VIEWS = {}
    browser = APIClient(enforce_csrf_checks=True)
    for url in ["/api/v1/accounts/login/", "/api/v1/accounts/register/"]:
        assert browser.post(url, {}, format="json").status_code == 403
    schema = SchemaGenerator().get_schema(request=None, public=True)
    for url in ["/api/v1/accounts/login/", "/api/v1/accounts/register/"]:
        assert schema["paths"][url]["post"]["security"] == [{"csrfAuth": []}]
        assert "403" in schema["paths"][url]["post"]["responses"]


@pytest.mark.parametrize("method", ["get", "head", "options"])
def test_safe_methods_do_not_require_csrf(method):
    browser = APIClient(enforce_csrf_checks=True)
    # Unsupported safe GET/HEAD returns 405, not CSRF 403.
    assert getattr(browser, method)("/anonymous/").status_code != 403


@pytest.mark.parametrize(
    "exemptions",
    [
        None,
        [],
        {"typo.View": ("POST",)},
        {f"{__name__}.AnonymousWriteView": "POST"},
        {f"{__name__}.AnonymousWriteView": ("GET",)},
        {f"{__name__}.AnonymousWriteView": ("PATCH",)},
    ],
)
def test_invalid_exemption_settings_fail_system_check(settings, exemptions):
    settings.API_CSRF_EXEMPT_VIEWS = exemptions
    assert any(e.id == "accounts.E004" for e in centralized_csrf_settings(None))


def test_missing_or_misordered_middleware_is_detected(settings):
    central = "config.csrf.PlatformCsrfViewMiddleware"
    original = list(settings.MIDDLEWARE)
    for middleware in [
        [m for m in original if m != central],
        [central] + [m for m in original if m != central],
    ]:
        settings.MIDDLEWARE = middleware
        assert any(e.id == "accounts.E003" for e in centralized_csrf_settings(None))
