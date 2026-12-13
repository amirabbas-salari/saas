"""Real DRF authentication/CSRF boundaries, not force-authenticated service requests."""

import hashlib
import io
import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.test import APIClient

from apps.catalog.models import Product
from apps.integrations.identities import bind_organization_identity, bind_user_identity
from apps.integrations.models import (
    ProductEntitlementSync,
    ServiceCredential,
    ServiceCredentialAudit,
)
from apps.integrations.service_credentials import (
    SCOPES,
    authenticate_service_token,
    authorized_service_organization,
    issue_service_credential,
    revoke_service_credential,
)
from config.exceptions import DomainError, PlatformExceptionReporterFilter

pytestmark = pytest.mark.django_db


@pytest.fixture
def linked(org, owner, feature, platform_operator, grant):
    feature.service_feature_id = "hiflow.projects"
    feature.save(update_fields=["service_feature_id"])
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="real-fixture-org",
    )
    bind_user_identity(
        actor=platform_operator,
        user_id=owner.pk,
        product_id=feature.product_id,
        external_id="real-fixture-user",
    )
    return {
        "actor": platform_operator,
        "product_id": feature.product_id,
        "organization_ids": [org.pk],
    }


@pytest.fixture
def issued(linked):
    return issue_service_credential(**linked, scopes=sorted(SCOPES))


def base(org):
    return f"/api/v1/service/organizations/{org.pk}"


def backend(token):
    client = APIClient(enforce_csrf_checks=True)
    client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    return client


def test_issue_stores_only_digest_with_minimal_scope_and_audit(linked):
    credential, token = issue_service_credential(**linked, scopes=["identities.read"])
    assert credential.token_digest == hashlib.sha256(token.encode()).hexdigest()
    assert token not in str(ServiceCredential.objects.values().first())
    assert token not in str(ServiceCredentialAudit.objects.values().first())
    assert credential.organization_mappings.count() == 1
    assert credential.scopes == ["identities.read"]
    assert authenticate_service_token(token).pk == credential.pk


@pytest.mark.parametrize(
    "changes",
    [
        {"scopes": []},
        {"scopes": ["billing.allocate"]},
        {"scopes": ["identities.read", "identities.read"]},
        {"ttl_hours": 0},
        {"ttl_hours": 721},
        {"ttl_hours": True},
        {"organization_ids": []},
        {"organization_ids": [uuid4()]},
        {"organization_ids": ["not-a-uuid"]},
    ],
)
def test_issue_invalid_or_unmapped_configuration_is_atomic(linked, changes):
    params = {**linked, "scopes": ["identities.read"], **changes}
    with pytest.raises(DomainError):
        issue_service_credential(**params)
    assert not ServiceCredential.objects.exists()
    assert not ServiceCredentialAudit.objects.exists()


def test_credential_operators_have_separate_permission(linked, owner):
    with pytest.raises(PermissionDenied):
        issue_service_credential(**{**linked, "actor": owner}, scopes=["identities.read"])
    owner.is_staff = True
    owner.save(update_fields=["is_staff"])
    owner.user_permissions.add(Permission.objects.get(codename="manage_service_identities"))
    with pytest.raises(PermissionDenied):
        issue_service_credential(**{**linked, "actor": owner}, scopes=["identities.read"])


def test_issuance_and_revocation_history_failures_roll_back(linked, issued):
    credential, token = issued
    with patch(
        "apps.integrations.service_credentials.ServiceCredentialAudit.objects.create",
        side_effect=RuntimeError,
    ):
        with pytest.raises(RuntimeError):
            issue_service_credential(**linked, scopes=["identities.read"])
        assert ServiceCredential.objects.count() == 1
        with pytest.raises(RuntimeError):
            revoke_service_credential(actor=linked["actor"], credential_id=credential.pk)
    assert authenticate_service_token(token)


def test_revoke_is_idempotent_and_independent_of_browser_sessions(issued, linked, owner):
    credential, token = issued
    browser = APIClient()
    browser.force_login(owner)
    for _ in range(2):
        revoke_service_credential(actor=linked["actor"], credential_id=credential.pk)
    assert ServiceCredentialAudit.objects.filter(action="revoked").count() == 1
    with pytest.raises(AuthenticationFailed):
        authenticate_service_token(token)
    assert browser.get("/api/v1/accounts/me/").status_code == 200


def test_missing_bad_and_cookie_credentials_never_fall_back(issued, org, owner):
    credential, token = issued
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(owner)
    url = base(org) + "/identity/"
    for header in [None, "Basic abc", "Bearer bad", "Bearer " + token[:-1], "Bearer " + "x" * 300]:
        kwargs = {"HTTP_AUTHORIZATION": header} if header else {}
        response = browser.get(url, secure=True, **kwargs)
        assert response.status_code == 401
        assert response["WWW-Authenticate"].startswith("Bearer")
        assert "no-store" in response["Cache-Control"]
    # Header-only credential is NOT a user session credential on browser endpoints.
    assert backend(token).get("/api/v1/accounts/me/", secure=True).status_code == 403
    ServiceCredential.objects.filter(pk=credential.pk).update(expires_at=timezone.now())
    assert backend(token).get(url, secure=True).status_code == 401


def test_https_required_and_forwarded_proto_not_trusted(issued, org):
    _, token = issued
    client = backend(token)
    assert client.get(base(org) + "/identity/").status_code == 401
    assert client.get(base(org) + "/identity/", HTTP_X_FORWARDED_PROTO="https").status_code == 401
    assert client.get(base(org) + "/identity/", secure=True).status_code == 200


def test_identity_lookup_is_scoped_read_only_and_minimal(issued, org, owner, outsider):
    _, token = issued
    client = backend(token)
    response = client.get(base(org) + "/identity/", secure=True)
    assert response.status_code == 200
    assert set(response.data) == {
        "product_id",
        "platform_organization_id",
        "service_organization_id",
    }
    assert (
        client.get(base(org) + f"/users/{owner.pk}/identity/", secure=True).data["service_user_id"]
        == "real-fixture-user"
    )
    assert client.get(base(org) + f"/users/{outsider.pk}/identity/", secure=True).status_code == 404
    assert (
        client.get(f"/api/v1/service/organizations/{uuid4()}/identity/", secure=True).status_code
        == 404
    )
    assert (
        client.get(base(org) + "/identity/?product_id=" + str(uuid4()), secure=True).status_code
        == 400
    )
    assert client.post(base(org) + "/identity/", {}, format="json", secure=True).status_code == 403


@pytest.mark.parametrize("inactive", ["membership", "account"])
def test_inactive_users_or_memberships_cannot_resolve(issued, org, owner, inactive):
    from apps.organizations.models import Membership

    _, token = issued
    if inactive == "membership":
        Membership.objects.filter(organization=org, user=owner).update(is_active=False)
    else:
        type(owner).objects.filter(pk=owner.pk).update(is_active=False)
    response = backend(token).get(base(org) + f"/users/{owner.pk}/identity/", secure=True)
    assert response.status_code == 404


def test_product_is_derived_from_credential_and_cross_product_mapping_fails(linked, org, owner):
    other = Product.objects.create(code="other-product", name="Other")
    with pytest.raises(DomainError):
        issue_service_credential(**{**linked, "product_id": other.pk}, scopes=["identities.read"])
    bind_organization_identity(
        actor=linked["actor"], organization_id=org.pk, product_id=other.pk, external_id="other-org"
    )
    credential, token = issue_service_credential(
        **{**linked, "product_id": other.pk}, scopes=["identities.read"]
    )
    client = backend(token)
    assert client.get(base(org) + "/identity/", secure=True).data["product_id"] == str(other.pk)
    assert client.get(base(org) + f"/users/{owner.pk}/identity/", secure=True).status_code == 404
    # Even a corrupt/direct-ORM cross-product allowlist entry must not grant access.
    credential.organization_mappings.set(
        linked["actor"].bound_service_organizations.filter(product_id=linked["product_id"])
    )
    assert client.get(base(org) + "/identity/", secure=True).status_code == 404


def test_each_scope_is_enforced_without_partial_export(linked, org):
    _, token = issue_service_credential(**linked, scopes=["identities.read"])
    response = backend(token).get(base(org) + "/entitlements/", secure=True)
    assert response.status_code == 403
    assert ProductEntitlementSync.objects.get().exported_revision == 0
    response = backend(token).post(base(org) + "/entitlements/ack/", {}, format="json", secure=True)
    assert response.status_code == 403
    _, token = issue_service_credential(**linked, scopes=["entitlements.read"])
    assert backend(token).get(base(org) + "/identity/", secure=True).status_code == 403


def test_snapshot_wire_digest_exact_and_ack_is_header_only_no_csrf(issued, org, grant):
    _, token = issued
    client = backend(token)
    url = base(org) + "/entitlements/"
    response = client.get(url, secure=True)
    assert response.status_code == 200
    export = response.json()
    assert (
        export["digest"]
        == hashlib.sha256(
            json.dumps(
                export["snapshot"], sort_keys=True, separators=(",", ":"), ensure_ascii=True
            ).encode()
        ).hexdigest()
    )
    assert client.get(url, secure=True).json() == export
    state = ProductEntitlementSync.objects.get()
    assert state.applied_revision == 0 and state.exported_revision == state.revision
    body = {"revision": export["snapshot"]["revision"], "digest": export["digest"]}
    for _ in range(2):
        response = client.post(url + "ack/", body, format="json", secure=True)
        assert response.status_code == 204 and response.content == b""
        assert "no-store" in response["Cache-Control"]
    state.refresh_from_db()
    assert state.applied_revision == state.revision
    grant.refresh_from_db()
    assert grant.revoked_at is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"revision": True, "digest": "a" * 64},
        {"revision": "1", "digest": "a" * 64},
        {"revision": 1.0, "digest": "a" * 64},
        {"revision": 1, "digest": "a" * 64, "product_id": str(uuid4())},
        {"revision": 1, "digest": "bad"},
        {"revision": 1, "digest": int("1" * 64)},
        {"revision": 0, "digest": "a" * 64},
    ],
)
def test_strict_ack_input(issued, org, body):
    _, token = issued
    response = backend(token).post(
        base(org) + "/entitlements/ack/", body, format="json", secure=True
    )
    assert response.status_code == 400
    assert ProductEntitlementSync.objects.get().applied_revision == 0


def test_ack_stale_unexported_and_revoked_revision_conflicts(issued, org, linked, grant):
    from apps.entitlements.services import revoke_grant

    _, token = issued
    client = backend(token)
    url = base(org) + "/entitlements/"
    body = {"revision": 1, "digest": "a" * 64}
    assert client.post(url + "ack/", body, format="json", secure=True).status_code == 409
    export = client.get(url, secure=True).data
    body = {"revision": export["snapshot"]["revision"], "digest": export["digest"]}
    revoke_grant(organization_id=org.pk, grant_id=grant.pk, actor=linked["actor"])
    response = client.post(url + "ack/", body, format="json", secure=True)
    assert response.status_code == 409 and response.data["code"] == "stale_sync_ack"
    assert ProductEntitlementSync.objects.get().applied_revision == 0


def test_missing_feature_mapping_or_sync_state_not_faked(issued, org, feature):
    _, token = issued
    feature.service_feature_id = None
    feature.save(update_fields=["service_feature_id"])
    response = backend(token).get(base(org) + "/entitlements/", secure=True)
    assert response.status_code == 409 and response.data["code"] == "service_mapping_required"
    assert ProductEntitlementSync.objects.get().exported_revision == 0
    ProductEntitlementSync.objects.all().delete()
    assert backend(token).get(base(org) + "/entitlements/", secure=True).status_code == 404
    assert not ProductEntitlementSync.objects.exists()


def test_revocation_is_rechecked_at_operation_boundary(issued, linked, org):
    credential, _ = issued
    revoke_service_credential(actor=linked["actor"], credential_id=credential.pk)
    with pytest.raises(AuthenticationFailed):
        with authorized_service_organization(
            credential_id=credential.pk, organization_id=org.pk, scope="identities.read"
        ):
            pytest.fail("Revoked credential authorized")


def test_cli_issue_and_revoke_without_secret_arguments(linked):
    out, err = io.StringIO(), io.StringIO()
    call_command(
        "issue_service_credential",
        operator=linked["actor"].username,
        product=linked["product_id"],
        organization=linked["organization_ids"],
        scope=["identities.read"],
        stdout=out,
        stderr=err,
    )
    token = out.getvalue().strip()
    credential = authenticate_service_token(token)
    assert token not in err.getvalue()
    call_command(
        "revoke_service_credential",
        operator=linked["actor"].username,
        credential=credential.pk,
        stdout=io.StringIO(),
    )
    with pytest.raises(AuthenticationFailed):
        authenticate_service_token(token)
    with pytest.raises(CommandError):
        call_command(
            "issue_service_credential",
            operator="unknown-operator",
            product=linked["product_id"],
            organization=linked["organization_ids"],
            scope=["identities.read"],
            stdout=io.StringIO(),
            stderr=io.StringIO(),
        )


def test_authorization_header_redacted_from_debug_metadata():
    assert (
        PlatformExceptionReporterFilter().cleanse_setting("HTTP_AUTHORIZATION", "sensitive")
        != "sensitive"
    )


def test_service_models_are_readonly_in_admin():
    from django.contrib import admin

    from config.admin import OperationalRecordAdmin

    assert all(
        isinstance(admin.site._registry[model], OperationalRecordAdmin)
        for model in (ServiceCredential, ServiceCredentialAudit)
    )
