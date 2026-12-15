import copy
import hashlib
import io
import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import (
    ManualPayment,
    Order,
    PaymentAuthorization,
    SettlementClaim,
    Subscription,
)
from apps.billing.payment_proofs import public_keys, verify_payment_proof
from apps.billing.payment_services import apply_authorized_payment, verify_manual_payment
from apps.billing.services import cancel_order, confirm_manual_payment, create_order, publish_offer
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.integrations.models import (
    MemberSnapshot,
    OrganizationServiceIdentity,
    UserServiceIdentity,
)
from apps.integrations.service_credentials import SCOPES, issue_service_credential
from apps.organizations.models import Membership
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


def remote(token):
    client = APIClient(enforce_csrf_checks=True)
    client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
    return client


def post(client, url, body):
    return client.post(url, body, format="json", secure=True)


@pytest.fixture
def ready(feature, platform_operator, settings, tmp_path):
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "temporary-test-signing-key.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    settings.BILLING_RECEIPT_PRIVATE_KEY_FILE = str(path)
    settings.BILLING_RECEIPT_KEY_ID = "test-key-1"
    settings.BILLING_RECEIPT_ISSUER = "test-platform"
    settings.BILLING_RECEIPT_PUBLIC_KEYS = {}
    feature.service_feature_id = "hiflow.tasks"
    feature.save(update_fields=["service_feature_id"])
    credential, token = issue_service_credential(
        actor=platform_operator,
        product_id=feature.product_id,
        organization_ids=[],
        scopes=sorted(SCOPES - {"billing.verify_payment"}),
    )
    client = remote(token)
    user = post(client, "/api/v1/service/provision/users/", {"service_user_id": "local-owner"})
    assert user.status_code == 201
    organization = post(
        client,
        "/api/v1/service/provision/organizations/",
        {
            "service_organization_id": "local-org",
            "owner_service_user_id": "local-owner",
            "name": "Tenant",
        },
    )
    assert organization.status_code == 201
    org_id = organization.data["platform_organization_id"]
    offer = publish_offer(
        actor=platform_operator,
        product_id=feature.product_id,
        code="connected-monthly",
        name="Monthly",
        amount_irr=100000,
        seat_limit=3,
        feature_ids=[feature.pk],
    )
    return {
        "client": client,
        "credential": credential,
        "token": token,
        "org": org_id,
        "user": user.data["platform_user_id"],
        "offer": offer,
        "operator": platform_operator,
        "feature": feature,
        "base": f"/api/v1/service/organizations/{org_id}",
    }


def make_order(ready):
    response = post(
        ready["client"],
        ready["base"] + "/billing/orders/",
        {
            "service_user_id": "local-owner",
            "offer_id": str(ready["offer"].pk),
            "idempotency_key": str(uuid4()),
        },
    )
    assert response.status_code == 201
    return Order.objects.get(pk=response.data["order"]["id"])


def verify(ready, order, reference="test-settlement"):
    return verify_manual_payment(
        actor=ready["operator"],
        organization_id=ready["org"],
        order_id=order.pk,
        settlement_reference=reference,
        amount_irr=order.amount_irr,
        currency="IRR",
    )


def test_full_independent_hiflow_purchase_and_detached_registration(ready):
    client, base = ready["client"], ready["base"]
    assert client.get(base + "/billing/plans/", secure=True).data[0]["currency"] == "IRR"
    order = make_order(ready)
    url = base + f"/billing/orders/{order.pk}/"
    assert client.get(url, secure=True).data["payment"]["state"] == "unverified"
    assert post(client, url + "register/", {}).status_code == 409
    authorization = verify(ready, order)
    assert not Subscription.objects.exists() and not FeatureGrant.objects.exists()
    status = client.get(url, secure=True).data["payment"]
    assert status["state"] == "verified_pending_registration"
    claims = verify_payment_proof(
        status["proof"],
        keys=public_keys(),
        issuer="test-platform",
        product_id=ready["offer"].product_id,
        organization_id=ready["org"],
        order_id=order.pk,
    )
    assert claims["amount_irr"] == order.amount_irr
    # Simulate commercial registration failure; durable verification and proof survive.
    with patch("apps.billing.services.provision_grant", side_effect=RuntimeError("simulated")):
        with pytest.raises(RuntimeError):
            apply_authorized_payment(organization_id=ready["org"], order_id=order.pk)
    assert PaymentAuthorization.objects.count() == 1 and not ManualPayment.objects.exists()
    assert not Subscription.objects.exists()
    assert client.get(url, secure=True).data["payment"]["proof"] == status["proof"]
    for _ in range(2):
        registered = post(client, url + "register/", {})
        assert registered.status_code == 200
        assert registered.data["payment"]["state"] == "registered"
    order.refresh_from_db()
    assert (
        order.period_start == authorization.period_start
        and order.period_end == authorization.period_end
    )
    assert (
        ManualPayment.objects.count()
        == Subscription.objects.count()
        == FeatureGrant.objects.count()
        == 1
    )
    assert not SeatAssignment.objects.exists()
    user = get_user_model().objects.get(pk=ready["user"])
    assert not user.has_usable_password() and not user.is_staff and not user.is_superuser
    assert user.user_permissions.count() == 0
    export = client.get(base + "/entitlements/", secure=True)
    assert export.status_code == 200
    assert (
        post(
            client,
            base + "/entitlements/ack/",
            {"revision": export.data["snapshot"]["revision"], "digest": export.data["digest"]},
        ).status_code
        == 204
    )


def test_provisioning_is_idempotent_never_claims_email_or_escalates(ready):
    client = ready["client"]
    for _ in range(2):
        result = post(
            client, "/api/v1/service/provision/users/", {"service_user_id": "local-owner"}
        )
        assert str(result.data["platform_user_id"]) == str(ready["user"])
    assert UserServiceIdentity.objects.count() == 1
    assert (
        post(
            client,
            "/api/v1/service/provision/users/",
            {"service_user_id": "new-user", "email": "unused@example.invalid"},
        ).status_code
        == 400
    )
    response = post(
        client,
        "/api/v1/service/provision/organizations/",
        {
            "service_organization_id": "local-org",
            "owner_service_user_id": "local-owner",
            "name": "Changed",
        },
    )
    assert response.status_code == 409
    assert OrganizationServiceIdentity.objects.count() == 1
    member = post(
        client, "/api/v1/service/provision/users/", {"service_user_id": "local-member"}
    ).data
    url = ready["base"] + "/memberships/"
    assert (
        post(client, url, {"service_user_id": "local-member", "role": "owner"}).status_code == 400
    )
    for _ in range(2):
        assert post(client, url, {"service_user_id": "local-member"}).status_code == 201
    row = Membership.objects.get(user_id=member["platform_user_id"])
    assert row.role == "member"
    row.is_active = False
    row.save(update_fields=["is_active"])
    assert post(client, url, {"service_user_id": "local-member"}).status_code == 409


def test_existing_central_subjects_are_not_automatically_linked(ready, owner, org):
    response = post(
        ready["client"],
        "/api/v1/service/provision/users/",
        {"service_user_id": str(owner.pk), "platform_user_id": str(owner.pk)},
    )
    assert response.status_code == 400
    assert not UserServiceIdentity.objects.filter(user=owner).exists()
    assert (
        ready["client"]
        .get(f"/api/v1/service/organizations/{org.pk}/identity/", secure=True)
        .status_code
        == 404
    )


def test_provisioning_rollback_and_inactive_account(ready):
    client = ready["client"]
    before = get_user_model().objects.count()
    with patch(
        "apps.integrations.federation.SecurityEvent.objects.create", side_effect=RuntimeError
    ):
        with pytest.raises(RuntimeError):
            post(client, "/api/v1/service/provision/users/", {"service_user_id": "rollback-user"})
    assert get_user_model().objects.count() == before
    get_user_model().objects.filter(pk=ready["user"]).update(is_active=False)
    assert (
        post(
            client, "/api/v1/service/provision/users/", {"service_user_id": "local-owner"}
        ).status_code
        == 409
    )


def test_delegated_buy_requires_mapped_owner_and_product(ready, platform_operator):
    client = ready["client"]
    post(client, "/api/v1/service/provision/users/", {"service_user_id": "local-member"})
    post(client, ready["base"] + "/memberships/", {"service_user_id": "local-member"})
    body = {
        "service_user_id": "local-member",
        "offer_id": str(ready["offer"].pk),
        "idempotency_key": str(uuid4()),
    }
    assert post(client, ready["base"] + "/billing/orders/", body).status_code == 403
    body["service_user_id"] = "missing-user"
    assert post(client, ready["base"] + "/billing/orders/", body).status_code == 404
    body["service_user_id"] = "local-owner"
    body["amount_irr"] = 1
    assert post(client, ready["base"] + "/billing/orders/", body).status_code == 400


def test_signed_evidence_rejects_tamper_and_wrong_bindings(ready):
    order = make_order(ready)
    proof = verify(ready, order).proof
    params = dict(
        keys=public_keys(),
        issuer="test-platform",
        product_id=ready["offer"].product_id,
        organization_id=ready["org"],
        order_id=order.pk,
    )
    for field, value in [
        ("amount_irr", 1),
        ("currency", "USD"),
        ("period_end", "2099-01-01T00:00:00+00:00"),
    ]:
        changed = copy.deepcopy(proof)
        changed["claims"][field] = value
        with pytest.raises(DomainError):
            verify_payment_proof(changed, **params)
    for field in ("product_id", "organization_id", "order_id"):
        with pytest.raises(DomainError):
            verify_payment_proof(proof, **{**params, field: uuid4()})
    with pytest.raises(DomainError):
        verify_payment_proof(proof, **{**params, "keys": {}})
    with pytest.raises(DomainError):
        verify_payment_proof(proof, **params, at=timezone.now() + timedelta(days=40))


def test_verification_pending_blocks_cancel_and_competing_payment(ready):
    first, second = make_order(ready), make_order(ready)
    authorization = verify(ready, first)
    assert verify(ready, first).pk == authorization.pk
    user = get_user_model().objects.get(pk=ready["user"])
    with pytest.raises(DomainError):
        cancel_order(actor=user, organization_id=ready["org"], order_id=first.pk)
    with pytest.raises(DomainError):
        verify(ready, second, "second-ref")
    with pytest.raises(DomainError):
        confirm_manual_payment(
            actor=ready["operator"],
            organization_id=ready["org"],
            order_id=first.pk,
            settlement_reference="test-settlement",
            amount_irr=first.amount_irr,
            currency="IRR",
        )
    apply_authorized_payment(organization_id=ready["org"], order_id=first.pk)
    next_auth = verify(ready, second, "second-ref")
    assert next_auth.period_start == authorization.period_end
    assert next_auth.period_end > authorization.period_end


def test_no_proof_without_correct_operator_amount_currency_and_keys(ready, settings):
    order = make_order(ready)
    params = dict(
        actor=ready["operator"],
        organization_id=ready["org"],
        order_id=order.pk,
        settlement_reference="test-ref",
        amount_irr=order.amount_irr,
        currency="IRR",
    )
    for changes in [{"amount_irr": 1}, {"currency": "USD"}]:
        with pytest.raises(DomainError):
            verify_manual_payment(**{**params, **changes})
    settings.BILLING_RECEIPT_PRIVATE_KEY_FILE = ""
    with pytest.raises(DomainError) as exc:
        verify_manual_payment(**params)
    assert exc.value.status == 503
    assert not PaymentAuthorization.objects.exists() and not SettlementClaim.objects.exists()


def test_public_keys_never_include_private_material(ready):
    response = APIClient().get("/api/v1/billing/payment-keys/", secure=True)
    assert response.status_code == 200
    assert set(response.data["keys"][0]) == {"kid", "kty", "crv", "alg", "use", "x"}
    assert "PRIVATE" not in json.dumps(response.data)


def test_snapshot_is_immutable_and_scope_bound(ready, org):
    client, base = ready["client"], ready["base"]
    snapshot = post(client, base + "/member-snapshots/", {})
    assert snapshot.status_code == 201
    saved = snapshot.data
    Membership.objects.filter(organization_id=ready["org"]).update(is_active=False)
    url = base + f"/member-snapshots/{saved['snapshot_id']}/"
    assert client.get(url, secure=True).data["members"] == saved["members"]
    fresh = post(client, base + "/member-snapshots/", {}).data
    assert fresh["digest"] != saved["digest"] and not fresh["members"][0]["is_active"]
    assert client.get(url + "?offset=1", secure=True).status_code == 400
    assert (
        client.get(
            f"/api/v1/service/organizations/{org.pk}/member-snapshots/{saved['snapshot_id']}/",
            secure=True,
        ).status_code
        == 404
    )
    MemberSnapshot.objects.filter(pk=saved["snapshot_id"]).update(expires_at=timezone.now())
    assert client.get(url, secure=True).status_code == 404


def test_credit_network_retries_do_not_double_consume(ready):
    from apps.usage.services import allocate_credits

    allocate_credits(
        actor=ready["operator"],
        organization_id=ready["org"],
        product_id=ready["offer"].product_id,
        amount=100,
        reference="test-credit",
    )
    client, base = ready["client"], ready["base"] + "/usage/reservations/"
    body = {
        "amount": 40,
        "idempotency_key": str(uuid4()),
        "expires_at": (timezone.now() + timedelta(minutes=5)).isoformat(),
    }
    result = post(client, base, body)
    assert result.status_code == 201
    assert post(client, base, body).data["id"] == result.data["id"]
    detail = base + str(result.data["id"]) + "/"
    assert client.get(detail, secure=True).status_code == 200
    for _ in range(2):
        assert post(client, detail + "consume/", {"amount": 30}).status_code == 200
    assert post(client, detail + "consume/", {"amount": 31}).status_code == 409
    assert post(client, detail + "release/", {}).status_code == 409
    from apps.usage.models import Wallet

    assert Wallet.objects.get().balance == 70


@pytest.mark.django_db(transaction=True)
def test_worker_records_failures_without_losing_verified_evidence(ready):
    from django.core.management.base import CommandError

    authorization = verify(ready, make_order(ready))
    with patch(
        "apps.billing.services.provision_grant", side_effect=RuntimeError("sensitive-error-text")
    ):
        with pytest.raises(CommandError):
            call_command("reconcile_verified_payments", stdout=io.StringIO())
    authorization.refresh_from_db()
    assert authorization.attempts == 1 and authorization.last_error == "RuntimeError"
    call_command("reconcile_verified_payments", stdout=io.StringIO())
    authorization.refresh_from_db()
    assert authorization.applied_at and not authorization.last_error


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/v1/service/provision/users/", {"service_user_id": "new"}),
        (
            "/api/v1/service/provision/organizations/",
            {
                "service_organization_id": "new",
                "owner_service_user_id": "local-owner",
                "name": "New",
            },
        ),
    ],
)
def test_no_cookie_fallback_on_new_provision_endpoints(ready, path, body):
    browser = APIClient(enforce_csrf_checks=True)
    browser.force_login(ready["operator"])
    assert post(browser, path, body).status_code == 401


def test_independent_credentials_cannot_claim_federated_org(ready):
    credential, token = issue_service_credential(
        actor=ready["operator"],
        product_id=ready["offer"].product_id,
        organization_ids=[],
        scopes=["provisioning.write"],
    )
    client = remote(token)
    assert (
        post(
            client,
            "/api/v1/service/provision/organizations/",
            {
                "service_organization_id": "local-org",
                "owner_service_user_id": "local-owner",
                "name": "Tenant",
            },
        ).status_code
        == 403
    )
    assert not credential.organization_mappings.exists()


def test_credential_without_provision_scope_cannot_provision(ready):
    _, token = issue_service_credential(
        actor=ready["operator"],
        product_id=ready["offer"].product_id,
        organization_ids=[ready["org"]],
        scopes=["identities.read"],
    )
    assert (
        post(
            remote(token), "/api/v1/service/provision/users/", {"service_user_id": "new"}
        ).status_code
        == 403
    )


def test_central_browser_buy_and_hiflow_retry_share_order_idempotency(ready):
    user = get_user_model().objects.get(pk=ready["user"])
    key = uuid4()
    original = create_order(
        actor=user, organization_id=ready["org"], offer_id=ready["offer"].pk, idempotency_key=key
    )
    result = post(
        ready["client"],
        ready["base"] + "/billing/orders/",
        {
            "service_user_id": "local-owner",
            "offer_id": str(ready["offer"].pk),
            "idempotency_key": str(key),
        },
    )
    assert result.status_code == 201 and str(result.data["order"]["id"]) == str(original.pk)
    assert Order.objects.count() == 1


def test_payment_proof_scope_and_browser_owner_boundary(ready, owner, org):
    order = make_order(ready)
    verify(ready, order)
    assert (
        ready["client"]
        .get(f"/api/v1/service/organizations/{org.pk}/billing/orders/{order.pk}/", secure=True)
        .status_code
        == 404
    )
    browser = APIClient()
    browser.force_login(owner)
    url = f"/api/v1/organizations/{ready['org']}/billing/orders/{order.pk}/payment/"
    assert browser.get(url, secure=True).status_code == 404
    browser.force_login(get_user_model().objects.get(pk=ready["user"]))
    assert browser.get(url, secure=True).data["state"] == "verified_pending_registration"
    assert "no-store" in browser.get(url, secure=True)["Cache-Control"]


def test_global_settlement_reference_cannot_cross_legacy_and_detached(ready, org, owner):
    # An existing legacy settlement occupies the SAME reference namespace.
    legacy = create_order(
        actor=owner, organization_id=org.pk, offer_id=ready["offer"].pk, idempotency_key=uuid4()
    )
    confirm_manual_payment(
        actor=ready["operator"],
        organization_id=org.pk,
        order_id=legacy.pk,
        settlement_reference="legacy-ref",
        amount_irr=legacy.amount_irr,
        currency="IRR",
    )
    order = make_order(ready)
    with pytest.raises(DomainError) as exc:
        verify(ready, order, "legacy-ref")
    assert exc.value.code == "payment_reference_used"
    assert not PaymentAuthorization.objects.exists()


def test_payment_period_does_not_shift_during_delayed_registration(ready):
    authorization = verify(ready, make_order(ready))
    fixed_start, fixed_end = authorization.period_start, authorization.period_end
    later = timezone.now() + timedelta(days=10)
    with patch("django.utils.timezone.now", return_value=later):
        apply_authorized_payment(organization_id=ready["org"], order_id=authorization.order_id)
    subscription = Subscription.objects.get()
    assert (subscription.starts_at, subscription.ends_at) == (fixed_start, fixed_end)
    authorization.refresh_from_db()
    assert authorization.applied_revision > authorization.proof["claims"]["base_revision"]


def test_snapshot_pagination_digest_and_purge(ready):

    users = [get_user_model()(username="snapshot-user-" + str(i)) for i in range(251)]
    get_user_model().objects.bulk_create(users)
    Membership.objects.bulk_create(
        [Membership(organization_id=ready["org"], user=user) for user in users]
    )
    first = post(ready["client"], ready["base"] + "/member-snapshots/", {}).data
    assert first["count"] == 252 and first["next_offset"] == 250 and len(first["members"]) == 250
    second = (
        ready["client"]
        .get(ready["base"] + f"/member-snapshots/{first['snapshot_id']}/?offset=250", secure=True)
        .data
    )
    assert second["digest"] == first["digest"] and len(second["members"]) == 2
    array = first["members"] + second["members"]
    assert (
        hashlib.sha256(
            json.dumps(array, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == first["digest"]
    )
    MemberSnapshot.objects.filter(pk=first["snapshot_id"]).update(expires_at=timezone.now())
    call_command("purge_member_snapshots", limit=1, stdout=io.StringIO())
    assert not MemberSnapshot.objects.filter(pk=first["snapshot_id"]).exists()


def test_credential_budget_is_shared_and_returns_retry_after(ready):
    from apps.accounts.models import LoginBucket

    response = ready["client"].get(ready["base"] + "/identity/", secure=True)
    assert response.status_code == 200
    LoginBucket.objects.filter(key__isnull=False).update(failures=600)
    response = ready["client"].get(ready["base"] + "/identity/", secure=True)
    assert response.status_code == 429 and int(response["Retry-After"]) > 0


def test_signing_key_rotation_and_deploy_check(ready, settings):
    from apps.billing.checks import payment_proof_configuration

    assert not payment_proof_configuration(None)
    old_keys = public_keys()
    proof = verify(ready, make_order(ready)).proof
    settings.BILLING_RECEIPT_PUBLIC_KEYS = old_keys
    settings.BILLING_RECEIPT_PRIVATE_KEY_FILE = ""
    assert public_keys() == old_keys
    assert payment_proof_configuration(None)[0].id == "billing.E001"
    # Public key remains sufficient for verification without the private key file.
    assert verify_payment_proof(
        proof,
        keys=public_keys(),
        issuer="test-platform",
        product_id=ready["offer"].product_id,
        organization_id=ready["org"],
        order_id=proof["claims"]["order_id"],
    )


def test_verification_audit_failure_leaves_no_authorization_or_claim(ready):
    order = make_order(ready)
    with patch("apps.integrations.services.record_change", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            verify(ready, order)
    assert not PaymentAuthorization.objects.exists()
    assert not SettlementClaim.objects.exists()
