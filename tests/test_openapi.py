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
DOC_PATHS = {"/api/v1/schema/", "/api/docs", "/api/docs/"}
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
        len(resolved) == 97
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
            if path.startswith("/api/v1/service/"):
                assert security == [{"serviceBearer": []}]
                assert "401" in operation["responses"] and "403" in operation["responses"]
                assert "csrfAuth" not in str(security) and "cookieAuth" not in str(security)
                continue
            if path in {"/api/v1/accounts/login/", "/api/v1/accounts/register/"}:
                assert method == "post" and not security
                assert "403" not in operation["responses"]
                continue
            if method in {"post", "patch", "put", "delete"}:
                assert security and all("csrfAuth" in item for item in security)
                assert "403" in operation["responses"]
            if path.startswith("/health/") or path.endswith(("/csrf/", "/payment-keys/")):
                assert not security
            elif path.endswith(("/login/", "/register/", "/invitations/inspect/")):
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
    assert "text/html" in paths["/api/v1/accounts/logout/"]["post"]["responses"]["403"]["content"]
    assert "404" in paths["/api/v1/invitations/accept/"]["post"]["responses"]
    assert not any("/seats/" in path for path in paths)
    assert "503" in paths["/health/ready/"]["get"]["responses"]


@pytest.mark.parametrize("authenticated", [False, True])
@pytest.mark.parametrize("docs_path", ["/api/docs", "/api/docs/"])
def test_swagger_and_schema_are_public(owner, authenticated, docs_path):
    browser = APIClient(enforce_csrf_checks=True)
    if authenticated:
        browser.force_login(owner)
    assert reverse("swagger-ui") == "/api/docs"
    assert browser.get("/api/v1/docs/").status_code == 404
    response = browser.get(docs_path)
    assert response.status_code == 200
    assert "Location" not in response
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
    assert browser.get(reverse("swagger-ui")).status_code == 200
    assert browser.get("/api/v1/accounts/me/").status_code == 403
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
    assert browser.get(reverse("schema")).status_code == 200
    assert browser.get(reverse("swagger-ui")).status_code == 200
    assert browser.get("/api/v1/accounts/me/").status_code == 403
    assert browser.get("/api/v1/organizations/").status_code == 403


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
    href: 'https://preview.example/api/docs/', origin: 'https://preview.example'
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


def test_audit_query_and_detail_contract_is_documented(schema):
    path = "/api/v1/organizations/{organization_id}/audit/"
    listing = schema["paths"][path]["get"]
    query = {item["name"]: item for item in listing["parameters"] if item["in"] == "query"}
    assert set(query) == {
        "page",
        "action",
        "actor_id",
        "target_id",
        "system_only",
        "created_after",
        "created_before",
    }
    assert query["system_only"]["schema"]["type"] == "boolean"
    for name in ("created_after", "created_before"):
        assert query[name]["schema"]["format"] == "date-time"
    for name in ("actor_id", "target_id"):
        assert query[name]["schema"]["format"] == "uuid"
    assert {"400", "403", "404"} <= listing["responses"].keys()
    detail = schema["paths"][path + "{entry_id}/"]["get"]
    assert {"403", "404"} <= detail["responses"].keys()
    assert not any(item["in"] == "query" for item in detail.get("parameters", []))
    assert schema["components"]["schemas"]["Audit"]["properties"]["metadata"]["readOnly"]


def test_billing_contract_does_not_offer_payment_success_input(schema):
    prefix = "/api/v1/organizations/{organization_id}/billing/"
    request = body_schema(schema, prefix + "orders/", "post")
    assert set(request["properties"]) == {"offer_id", "idempotency_key"}
    assert set(request["required"]) == {"offer_id", "idempotency_key"}
    for path in schema["paths"]:
        assert "confirm-payment" not in path and "webhook" not in path
    cancel = schema["paths"][prefix + "orders/{order_id}/cancel/"]["post"]
    assert "requestBody" not in cancel
    assert {"403", "404", "409"} <= cancel["responses"].keys()
    payment_schemas = schema["components"]["schemas"]
    for name in ("Order", "Offer", "Subscription"):
        assert "settlement_reference" not in payment_schemas[name]["properties"]


def test_usage_apis_are_owner_read_only_and_hide_internal_identifiers(schema):
    prefix = "/api/v1/organizations/{organization_id}/usage/products/{product_id}/"
    for suffix in ("wallet/", "ledger/", "reservations/"):
        assert set(schema["paths"][prefix + suffix]) == {"get"}
        assert {"403", "404"} <= schema["paths"][prefix + suffix]["get"]["responses"].keys()
    components = schema["components"]["schemas"]
    assert "allocation_reference" not in components["Ledger"]["properties"]
    assert "idempotency_key" not in components["Reservation"]["properties"]
    assert "available" in components["Wallet"]["properties"]


def test_notifications_swagger_has_no_public_creation_and_strict_preferences(schema):
    prefix = "/api/v1/organizations/{organization_id}/notifications/"
    assert set(schema["paths"][prefix]) == {"get"}
    assert set(schema["paths"][prefix + "preferences/"]) == {"get", "put"}
    request = body_schema(schema, prefix + "preferences/", "put")
    assert set(request["properties"]) == {"activity_enabled"}
    assert request["required"] == ["activity_enabled"]
    assert "requestBody" not in schema["paths"][prefix + "{delivery_id}/read/"]["post"]
    props = schema["components"]["schemas"]["Inbox"]["properties"]
    assert not {"recipient_id", "idempotency_key", "organization_id"} & props.keys()
    assert "Plain text" in props["title"]["description"]


def test_self_service_and_identity_schema(schema):
    register = body_schema(schema, "/api/v1/accounts/register/", "post")
    assert set(register["properties"]) == {"username", "password", "password_confirm"}
    assert register["properties"]["password"]["writeOnly"]
    assert register["properties"]["password_confirm"]["writeOnly"]
    org = body_schema(schema, "/api/v1/organizations/", "post")
    assert set(org["required"]) == {"name", "idempotency_key"}
    assert "owner_id" not in org["properties"]
    assert set(schema["paths"]["/api/v1/accounts/service-identities/"]) == {"get"}


def test_invitation_onboarding_schema_is_strict_and_secrets_are_not_listed(schema):
    paths = schema["paths"]
    base = "/api/v1/organizations/{organization_id}/invitations/"
    assert set(paths[base]) == {"get", "post"}
    create = body_schema(schema, base, "post")
    assert set(create["properties"]) == {"user_id", "email", "delivery"}
    register = body_schema(schema, "/api/v1/invitations/register/", "post")
    assert set(register["required"]) == {"token", "username", "password", "password_confirm"}
    assert register["properties"]["token"]["writeOnly"]
    status = schema["components"]["schemas"]["InvitationStatus"]["properties"]
    assert "token" not in status and "invitation_url" not in status
    assert set(paths["/api/v1/invitations/inspect/"]) == {"post"}
    assert paths["/api/v1/invitations/register/"]["post"]["security"] == [{"csrfAuth": []}]
    assert paths[base + "{invitation_id}/revoke/"]["post"]["responses"]["204"]


def test_official_notice_schema_preserves_private_inbox_and_explicit_reporting(schema):
    base = "/api/v1/organizations/{organization_id}/notices/"
    assert set(schema["paths"][base]) == {"get", "post"}
    assert set(schema["paths"][base + "{notice_id}/"]) == {"get"}
    assert set(schema["paths"][base + "{notice_id}/receipts/"]) == {"get"}
    request = body_schema(schema, base, "post")
    assert set(request["properties"]) == {"title", "body", "idempotency_key", "recipient_ids"}
    assert "priority" not in request["properties"] and "category" not in request["properties"]
    assert {"is_pinned", "priority", "notice_id"} <= schema["components"]["schemas"]["Inbox"][
        "properties"
    ].keys()
    assert schema["paths"][base]["post"]["security"] == [{"cookieAuth": [], "csrfAuth": []}]


def test_governance_dispatch_and_me_are_documented_with_scoped_access(schema):
    assert "access" in schema["components"]["schemas"]["Me"]["properties"]
    assert "access" not in body_schema(schema, "/api/v1/me/", "patch")["properties"]
    for path in [
        "/api/v1/platform/ownership/transfer/",
        "/api/v1/organizations/{organization_id}/ownership/transfer/",
    ]:
        body = body_schema(schema, path, "post")
        assert body["properties"]["current_password"]["writeOnly"] is True
        assert schema["paths"][path]["post"]["security"] == [{"cookieAuth": [], "csrfAuth": []}]
    for path in [
        "/api/v1/platform/products/{product_id}/managers/",
        "/api/v1/organizations/{organization_id}/products/{product_id}/managers/",
    ]:
        assert set(schema["paths"][path]) == {"get", "put"}
    path = "/api/v1/organizations/{organization_id}/notification-dispatches/"
    props = body_schema(schema, path, "post")["properties"]
    assert "category" in props and "is_official" not in props


def test_notification_categories_and_ws_ticket_contracts(schema):
    base = "/api/v1/organizations/{organization_id}/notifications/"
    categories = schema["paths"][base + "categories/"]
    ticket = schema["paths"][base + "ws-ticket/"]
    assert set(categories) == {"get"} and set(ticket) == {"post"}
    assert categories["get"]["security"] == [{"cookieAuth": []}]
    assert ticket["post"]["security"] == [{"cookieAuth": [], "csrfAuth": []}]
    assert "429" in ticket["post"]["responses"] and "201" in ticket["post"]["responses"]
    props = schema["components"]["schemas"]["TicketResponse"]["properties"]
    assert set(props) == {"ticket", "expires_in", "expires_at", "subprotocol", "websocket_path"}
    assert "secret" in props["ticket"]["description"].lower()
