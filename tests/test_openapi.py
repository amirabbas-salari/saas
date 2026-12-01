"""Contract guard: every API route/method must remain documented, including aliases."""

import json
import re
import shutil
import subprocess
from unittest.mock import patch

import pytest
from django.contrib.staticfiles import finders
from django.db import DatabaseError
from django.template.loader import render_to_string
from django.urls import URLResolver, get_resolver, reverse
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.validation import validate_schema
from rest_framework.test import APIClient
from rest_framework.views import APIView

pytestmark = pytest.mark.django_db

# Only infrastructure for serving documentation is excluded; no business API exceptions.
DOC_PATHS = {"/api/v1/schema/", "/api/v1/docs/"}
METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def schema():
    return SchemaGenerator().get_schema(request=None, public=True)


def api_operations(patterns=None, prefix=""):
    patterns = patterns if patterns is not None else get_resolver().url_patterns
    for pattern in patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from api_operations(pattern.url_patterns, route)
            continue
        if not route.startswith(("api/", "health/")):
            continue
        path = "/" + re.sub(r"<(?:(?:[^:>]+):)?([^>]+)>", r"{\1}", route)
        if path in DOC_PATHS:
            continue
        view = getattr(pattern.callback, "cls", None)
        assert view and issubclass(view, APIView), f"Document this non-DRF API explicitly: {path}"
        # drf-spectacular normalizes Django/DRF's pk parameter to id.
        path = path.replace("{pk}", "{id}")
        actions = getattr(pattern.callback, "actions", None)
        methods = actions.keys() if actions is not None else view.http_method_names
        for method in set(methods) & METHODS:
            if actions is not None or hasattr(view, method):
                yield path, method


def test_every_resolved_api_method_is_documented(schema):
    resolved = set(api_operations())
    documented = {(path, method) for path, ops in schema["paths"].items() for method in ops}
    assert resolved == documented
    assert (
        len(resolved) == 29
    )  # Explicit snapshot of the current surface, including both me aliases.
    ids = []
    tags = {tag["name"] for tag in schema["tags"]}
    for path, method in resolved:
        operation = schema["paths"][path][method]
        assert operation["summary"] and operation["description"], (path, method)
        assert set(operation["tags"]) <= tags
        assert any(status.startswith("2") for status in operation["responses"])
        ids.append(operation["operationId"])
    assert len(ids) == len(set(ids))


def test_schema_is_valid(schema):
    validate_schema(schema)


def test_session_and_csrf_security_matches_runtime(schema):
    paths = schema["paths"]
    components = schema["components"]["securitySchemes"]
    assert components["cookieAuth"]["in"] == "cookie"
    assert components["csrfAuth"]["name"] == "X-CSRFToken"
    for path, operations in paths.items():
        for method, operation in operations.items():
            security = operation.get("security", [])
            if method in {"post", "patch", "put", "delete"}:
                assert security and all("csrfAuth" in item for item in security)
                assert "403" in operation["responses"]
            if path.startswith("/health/") or path.endswith("/csrf/"):
                assert not security
            elif path.endswith("/login/"):
                assert security == [{"csrfAuth": []}]
            elif path.endswith("/logout/"):
                assert {"csrfAuth": []} in security
            else:
                assert all("cookieAuth" in item for item in security) and security
                assert "403" in operation["responses"]


def body_schema(schema, path, method):
    body = schema["paths"][path][method]["requestBody"]
    ref = body["content"]["application/json"]["schema"]["$ref"]
    return schema["components"]["schemas"][ref.split("/")[-1]]


def test_request_contracts_and_sensitive_fields(schema):
    login = body_schema(schema, "/api/v1/accounts/login/", "post")
    assert set(login["required"]) == {"username", "password"}
    assert login["properties"]["password"]["writeOnly"]
    membership = body_schema(
        schema, "/api/v1/organizations/{organization_id}/memberships/{membership_id}/", "patch"
    )
    assert set(membership["required"]) == {"role", "is_active"}
    profile = body_schema(schema, "/api/v1/accounts/me/", "patch")
    assert set(profile["properties"]) == {"first_name", "last_name"}
    assert not profile.get("required")
    access = body_schema(
        schema, "/api/v1/organizations/{organization_id}/memberships/{membership_id}/access/", "put"
    )
    assert set(access["required"]) == {"role", "overrides"}
    assert set(schema["components"]["schemas"]["User"]["properties"]) == {
        "id",
        "username",
        "first_name",
        "last_name",
    }


def test_pagination_aliases_and_no_body_operations(schema):
    paths = schema["paths"]
    for path, operations in paths.items():
        for method, operation in operations.items():
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "path":
                    assert parameter["required"]
                    assert parameter["schema"]["format"] == "uuid"
                if parameter["name"] == "page":
                    assert "404" in operation["responses"]
                    ref = operation["responses"]["200"]["content"]["application/json"]["schema"][
                        "$ref"
                    ]
                    paginated = schema["components"]["schemas"][ref.split("/")[-1]]
                    assert set(paginated["properties"]) == {"count", "next", "previous", "results"}
            if (
                method == "delete"
                or "/seats/{user_id}/" in path
                or path.endswith(("/logout/", "/sessions/revoke-all/"))
            ):
                assert "requestBody" not in operation
            if "204" in operation["responses"]:
                assert "content" not in operation["responses"]["204"]
    for method in ("get", "patch"):
        alias = dict(paths["/api/v1/me/"][method])
        canonical = dict(paths["/api/v1/accounts/me/"][method])
        alias.pop("operationId")
        canonical.pop("operationId")
        assert alias == canonical
    sections = paths["/api/v1/organizations/{organization_id}/sections/"]["get"]
    assert sections["responses"]["200"]["content"]["application/json"]["schema"]["type"] == "array"
    assert "parameters" not in sections or not any(
        p["name"] == "page" for p in sections["parameters"]
    )


def test_domain_errors_and_health_responses(schema):
    paths = schema["paths"]
    assert "Retry-After" in paths["/api/v1/accounts/login/"]["post"]["responses"]["429"]["headers"]
    assert "text/html" in paths["/api/v1/accounts/login/"]["post"]["responses"]["403"]["content"]
    assert "404" in paths["/api/v1/invitations/accept/"]["post"]["responses"]
    assert (
        "409"
        in paths["/api/v1/organizations/{organization_id}/grants/{grant_id}/seats/{user_id}/"][
            "put"
        ]["responses"]
    )
    assert "503" in paths["/health/ready/"]["get"]["responses"]


def test_swagger_redirects_anonymous_and_renders_for_real_session(owner):
    browser = APIClient(enforce_csrf_checks=True)
    response = browser.get(reverse("swagger-ui"))
    assert response.status_code == 302
    assert response.url == "/api-auth/login/?next=/api/v1/docs/"
    browser.force_login(owner)
    response = browser.get(reverse("swagger-ui"))
    assert response.status_code == 200
    html = response.content.decode()
    assert "/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js" in html
    assert 'url: "/api/v1/schema/"' in html
    assert 'readCookie("csrftoken")' in html
    assert "cdn.jsdelivr.net" not in html and "unpkg.com" not in html
    assert "no-store" in response["Cache-Control"]
    assert "csrftoken" in response.cookies
    schema_response = browser.get(reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json")
    assert schema_response.status_code == 200
    assert "no-store" in schema_response["Cache-Control"]
    for asset in ("swagger-ui-bundle.js", "swagger-ui.css", "swagger-ui-standalone-preset.js"):
        assert finders.find("drf_spectacular_sidecar/swagger-ui-dist/" + asset)


def test_swagger_session_csrf_rotation_and_logout(owner):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    assert browser.get(reverse("swagger-ui")).status_code == 200
    old_token = browser.cookies["csrftoken"].value
    response = browser.post(
        "/api/v1/accounts/login/",
        {"username": owner.username, "password": "test-password-123"},
        format="json",
        HTTP_X_CSRFTOKEN=old_token,
    )
    assert response.status_code == 200
    new_token = browser.cookies["csrftoken"].value
    assert new_token != old_token
    assert (
        browser.patch(
            "/api/v1/accounts/me/", {"first_name": "A"}, format="json", HTTP_X_CSRFTOKEN=old_token
        ).status_code
        == 403
    )
    assert (
        browser.patch(
            "/api/v1/accounts/me/", {"first_name": "A"}, format="json", HTTP_X_CSRFTOKEN=new_token
        ).status_code
        == 200
    )
    assert browser.post("/api/v1/accounts/logout/", HTTP_X_CSRFTOKEN=new_token).status_code == 204
    assert browser.get(reverse("schema")).status_code == 403
    assert browser.get(reverse("swagger-ui")).status_code == 302


def test_public_health_readiness_failure():
    browser = APIClient()
    assert browser.get("/health/live/").json() == {
        "status": "ok",
        "service": "saas-platform",
        "version": "0.1.0",
    }
    with patch("config.health.connection.cursor", side_effect=DatabaseError):
        response = browser.get("/health/ready/")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert browser.post("/health/live/").status_code == 405


def test_swagger_javascript_interceptor():
    node = shutil.which("node")
    if not node:
        pytest.skip(
            "Optional JS behavior test requires Node.js; Python session/CSRF tests still run"
        )
    script = render_to_string(
        "api/swagger_ui.js",
        {
            "settings": "{}",
            "schema_url": "/api/v1/schema/",
            "csrf_cookie_name": "csrftoken",
            "csrf_header_name": "X-CSRFTOKEN",
        },
    )
    harness = """
const vm = require('node:vm');
const assert = require('node:assert/strict');
let config;
const bundle = value => { config = value; };
bundle.presets = { apis: {} };
const context = {
  URL, SwaggerUIBundle: bundle,
  window: { location: {
    href: 'https://preview.example/api/v1/docs/', origin: 'https://preview.example'
  } },
  document: { cookie: 'other=one; csrftoken=before' },
};
vm.runInNewContext(SCRIPT, context);
function send(method, url = '/api/v1/accounts/me/') {
  return config.requestInterceptor({ method, url, headers: { 'X-CSRFToken': 'stale' } });
}
assert.equal(send('PATCH').headers['X-CSRFTOKEN'], 'before');
assert.equal(Object.keys(send('PATCH').headers).length, 1);
context.document.cookie = 'csrftoken=after';
assert.equal(send('POST').headers['X-CSRFTOKEN'], 'after');
assert.equal(send('GET').headers['X-CSRFTOKEN'], undefined);
assert.equal(send('PUT').credentials, 'same-origin');
const external = send('POST', 'https://untrusted.example/api');
assert.equal(external.credentials, 'omit');
assert.equal(Object.keys(external.headers).length, 0);
context.document.cookie = '';
assert.equal(Object.keys(send('DELETE').headers).length, 0);
assert.equal(config.persistAuthorization, false);
assert.equal(config.validatorUrl, null);
"""
    result = subprocess.run(
        [node, "-e", harness.replace("SCRIPT", json.dumps(script))],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
