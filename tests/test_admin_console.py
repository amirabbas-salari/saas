import io
import json
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from apps.billing.models import Order
from apps.catalog.models import Product
from apps.controlplane.models import DemoDataset
from apps.notifications.models import Delivery
from apps.organizations.models import Organization
from apps.usage.models import LedgerEntry, Wallet

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(platform_operator):
    client = Client()
    client.force_login(platform_operator)
    return client


@pytest.fixture
def demo(settings, platform_operator, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    output = io.StringIO()
    call_command("seed_demo_data", operator=platform_operator.username, stdout=output)
    return json.loads(output.getvalue())


def test_demo_workflows_and_idempotency(demo, platform_operator):
    assert len(demo["users"]) == 6
    assert Order.objects.filter(status="paid").count() == 1
    assert Order.objects.filter(status="pending").count() == 1
    assert Order.objects.filter(status="cancelled").count() == 1
    assert Delivery.objects.filter(status="suppressed").count() == 1
    assert Delivery.objects.filter(read_at__isnull=False).count() == 1
    assert Wallet.objects.get().balance == 9650
    assert LedgerEntry.objects.count() == 6
    assert not get_user_model().objects.filter(username__startswith="demo-", is_staff=True).exists()
    before = {
        m._meta.label: m.objects.count() for m in (Order, Organization, LedgerEntry, Delivery)
    }
    output = io.StringIO()
    with patch("apps.controlplane.management.commands.seed_demo_data.getpass") as prompt:
        call_command("seed_demo_data", operator=platform_operator.username, stdout=output)
    prompt.assert_not_called()
    assert json.loads(output.getvalue()) == demo
    assert before == {
        m._meta.label: m.objects.count() for m in (Order, Organization, LedgerEntry, Delivery)
    }
    assert "Test-only-Demo-912!sample" not in output.getvalue()


def test_all_record_lists_and_details_render(admin_client, demo):
    assert admin_client.get("/admin/").status_code == 200
    for model in admin.site._registry:
        opts = model._meta
        url = reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist")
        response = admin_client.get(url)
        assert response.status_code == 200, model._meta.label
        obj = model.objects.first()
        if obj and opts.model_name != "group":
            detail = reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk])
            response = admin_client.get(detail)
            assert response.status_code == 200, model._meta.label


def test_operations_forms_render(admin_client, demo):
    from apps.controlplane.admin_operations import OPERATIONS

    for operation in OPERATIONS:
        response = admin_client.get(reverse("admin:platform_operation", args=[operation]))
        assert response.status_code == 200, operation
        assert "csrfmiddlewaretoken" in response.content.decode()


def test_records_cannot_be_mutated_even_by_superuser(admin_client, demo):
    org = Organization.objects.first()
    url = reverse("admin:organizations_organization_change", args=[org.pk])
    assert admin_client.post(url, {"name": "Bypassed", "_save": "Save"}).status_code == 403
    assert admin_client.post(url + "delete/", {"post": "yes"}).status_code == 403
    assert admin_client.get(reverse("admin:organizations_organization_add")).status_code == 403
    org.refresh_from_db()
    assert org.name != "Bypassed"


def test_allocate_operation_is_idempotent_and_audited(admin_client, demo):
    product = Product.objects.get(code=demo["product_code"])
    data = {
        "organization_id": demo["organizations"]["active"],
        "product": product.pk,
        "amount": 100,
        "reference": "demo-admin-allocation",
        "confirm": "on",
    }
    url = reverse("admin:platform_operation", args=["allocate"])
    assert admin_client.post(url, data).status_code == 302
    assert admin_client.post(url, data).status_code == 302
    assert Wallet.objects.get().balance == 9750
    from django.contrib.admin.models import LogEntry

    assert LogEntry.objects.filter(change_message="Controlled operation: allocate").count() == 2
    assert not LogEntry.objects.filter(change_message__contains="demo-admin-allocation").exists()


def test_admin_operations_require_csrf(platform_operator):
    client = Client(enforce_csrf_checks=True)
    client.force_login(platform_operator)
    assert (
        client.post(
            reverse("admin:platform_operation", args=["organization"]),
            {
                "name": "csrf-bypass",
                "owner_id": platform_operator.pk,
                "confirm": "on",
            },
        ).status_code
        == 403
    )


def test_staff_does_not_gain_domain_or_superuser_authority(demo):
    user = get_user_model().objects.create_user(username="limited-staff", is_staff=True)
    user.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_user", "change_user", "view_organization"])
    )
    client = Client()
    client.force_login(user)
    response = client.get("/admin/")
    assert response.status_code == 200
    assert "منتظر پرداخت" not in response.content.decode()
    assert (
        client.post(reverse("admin:platform_operation", args=["allocate"]), {}).status_code == 403
    )
    # No impersonation of an org owner, even for a central superuser.
    response = client.post(
        reverse("admin:platform_operation", args=["membership"]),
        {
            "organization_id": demo["organizations"]["active"],
            "membership_id": "00000000-0000-0000-0000-000000000001",
            "role": "owner",
            "is_active": "yes",
            "confirm": "on",
        },
    )
    assert response.status_code == 200
    assert response.context["form"].non_field_errors()
    owner_id = demo["users"]["owner"]["id"]
    url = reverse("admin:accounts_user_change", args=[owner_id])
    assert client.get(url).status_code == 200
    assert client.post(url, {"is_superuser": "on", "_save": "Save"}).status_code == 403
    assert (
        client.get(reverse("admin:auth_user_password_change", args=[owner_id])).status_code == 403
    )


def test_demo_refuses_production_and_conflicts(settings, platform_operator, monkeypatch):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("seed_demo_data", operator=platform_operator.username)
    settings.DEBUG = True
    Product.objects.create(code="demo-conflict", name="Do not touch")
    with pytest.raises(CommandError, match="conflicts"):
        call_command("seed_demo_data", namespace="conflict", operator=platform_operator.username)
    assert not DemoDataset.objects.exists()


def test_demo_rolls_back_on_failure(settings, platform_operator, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    with patch(
        "apps.controlplane.management.commands.seed_demo_data.publish_offer",
        side_effect=RuntimeError("injected"),
    ):
        with pytest.raises(RuntimeError):
            call_command("seed_demo_data", operator=platform_operator.username)
    assert not Product.objects.exists()
    assert not DemoDataset.objects.exists()
    assert not get_user_model().objects.filter(username__startswith="demo-").exists()


def test_every_domain_record_blocks_direct_writes(admin_client, demo):
    from config.admin import OperationalRecordAdmin

    for model, model_admin in admin.site._registry.items():
        if not isinstance(model_admin, OperationalRecordAdmin):
            continue
        opts = model._meta
        assert (
            admin_client.post(
                reverse(f"admin:{opts.app_label}_{opts.model_name}_add"), {"_save": "Save"}
            ).status_code
            == 403
        )
        obj = model.objects.first()
        if obj:
            for action in ("change", "delete"):
                url = reverse(f"admin:{opts.app_label}_{opts.model_name}_{action}", args=[obj.pk])
                assert admin_client.post(url, {"post": "yes", "_save": "Save"}).status_code == 403


def test_catalog_offer_and_availability_operations(admin_client, demo):
    from apps.billing.models import Offer
    from apps.catalog.models import Feature

    manifest = {
        "products": [
            {
                "code": "admin-demo",
                "name": "Admin sample",
                "features": [
                    {"code": "sample", "name": "Sample", "service_feature_id": "demo.sample"}
                ],
            }
        ]
    }
    assert (
        admin_client.post(
            reverse("admin:platform_operation", args=["catalog"]),
            {
                "manifest": json.dumps(manifest),
                "confirm": "on",
            },
        ).status_code
        == 302
    )
    product = Product.objects.get(code="admin-demo")
    feature = Feature.objects.get(product=product)
    data = {
        "product": product.pk,
        "code": "admin-offer",
        "name": "Monthly",
        "amount_irr": 1200,
        "seat_limit": 5,
        "features": [feature.pk],
        "confirm": "on",
    }
    url = reverse("admin:platform_operation", args=["offer"])
    assert admin_client.post(url, data).status_code == 302
    offer = Offer.objects.get(code="admin-offer")
    assert offer.amount_irr == 1200
    assert (
        admin_client.post(
            reverse("admin:platform_operation", args=["availability"]),
            {
                "offer_id": offer.pk,
                "available": "no",
                "confirm": "on",
            },
        ).status_code
        == 302
    )
    offer.refresh_from_db()
    assert not offer.is_available
    # The form must reject cross-product features before a service write.
    other = Feature.objects.exclude(product=product).first()
    response = admin_client.post(url, {**data, "code": "bad-offer", "features": [other.pk]})
    assert response.status_code == 200
    assert response.context["form"].errors["features"]
    assert not Offer.objects.filter(code="bad-offer").exists()
    response = admin_client.get(reverse("admin:billing_offer_change", args=[offer.pk]))
    action = response.context["record_operations"][0]
    response = admin_client.get(action["url"])
    assert str(response.context["form"].initial["offer_id"]) == str(offer.pk)
    response = admin_client.get(
        reverse("admin:platform_operation", args=["availability"]),
        {
            "offer_id": "not-a-uuid",
            "confirm": "on",
        },
    )
    assert "offer_id" not in response.context["form"].initial
    assert "confirm" not in response.context["form"].initial


def test_credentials_secrets_are_not_visible_and_revocation_uses_service(
    admin_client, demo, platform_operator
):
    from apps.accounts.models import LoginBucket
    from apps.integrations.models import ServiceCredentialAudit
    from apps.integrations.service_credentials import issue_service_credential
    from apps.notifications.models import WebSocketTicket

    product = Product.objects.get(code=demo["product_code"])
    credential, token = issue_service_credential(
        actor=platform_operator,
        product_id=product.pk,
        organization_ids=[],
        scopes=["provisioning.write"],
    )
    for url in [
        reverse("admin:integrations_servicecredential_changelist"),
        reverse("admin:integrations_servicecredential_change", args=[credential.pk]),
    ]:
        response = admin_client.get(url)
        assert response.status_code == 200
        assert token not in response.content.decode()
        assert credential.token_digest not in response.content.decode()
    assert LoginBucket not in admin.site._registry
    assert WebSocketTicket not in admin.site._registry
    assert (
        admin_client.post(
            reverse("admin:platform_operation", args=["revoke-credential"]),
            {
                "credential_id": credential.pk,
                "confirm": "on",
            },
        ).status_code
        == 302
    )
    credential.refresh_from_db()
    assert credential.revoked_at
    assert (
        ServiceCredentialAudit.objects.filter(credential=credential, action="revoked").count() == 1
    )


@pytest.mark.django_db(transaction=True)
def test_payment_verification_and_separate_registration(admin_client, demo, settings, tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from apps.billing.models import PaymentAuthorization

    private_key = Ed25519PrivateKey.generate()
    path = tmp_path / "test-private.pem"
    path.write_bytes(
        private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    settings.BILLING_RECEIPT_PRIVATE_KEY_FILE = str(path)
    settings.BILLING_RECEIPT_KEY_ID = "admin-test"
    settings.BILLING_RECEIPT_ISSUER = "test-platform"
    data = {
        "organization_id": demo["organizations"]["pending"],
        "order_id": demo["orders"]["pending"],
        "amount_irr": 1500000,
        "settlement_reference": "DEMO-TEST:admin-proof",
        "bank_checked": "on",
        "confirm": "on",
    }
    url = reverse("admin:platform_operation", args=["verify-payment"])
    assert admin_client.post(url, {**data, "bank_checked": ""}).status_code == 200
    assert not PaymentAuthorization.objects.exists()
    assert admin_client.post(url, data).status_code == 302
    authorization = PaymentAuthorization.objects.get()
    assert authorization.applied_at is None
    detail = admin_client.get(
        reverse("admin:billing_paymentauthorization_change", args=[authorization.pk])
    )
    assert detail.status_code == 200
    assert authorization.proof["signature"] not in detail.content.decode()

    assert Order.objects.get(pk=data["order_id"]).status == "pending"
    # A mismatched amount must fail and never echo the reference back into HTML.
    response = admin_client.post(url, {**data, "amount_irr": 999})
    assert response.status_code == 200
    assert data["settlement_reference"] not in response.content.decode()
    url = reverse("admin:platform_operation", args=["register-payment"])
    assert admin_client.post(url, data).status_code == 302
    assert admin_client.post(url, data).status_code == 302
    authorization.refresh_from_db()
    assert authorization.applied_at
    assert Order.objects.get(pk=data["order_id"]).status == "paid"


def test_replay_operations_preserve_event_identity(admin_client, demo):
    from django.utils import timezone

    from apps.integrations.models import (
        OutboxEvent,
        OutboxReplay,
        ProductSignal,
        ProductSignalReplay,
    )

    for model, operation, replay_model in [
        (OutboxEvent, "replay-outbox", OutboxReplay),
        (ProductSignal, "replay-signal", ProductSignalReplay),
    ]:
        obj = model.objects.first()
        model.objects.filter(pk=obj.pk).update(failed_at=timezone.now(), attempts=10)
        response = admin_client.post(
            reverse("admin:platform_operation", args=[operation]),
            {
                "event_id": obj.pk,
                "confirm": "on",
            },
        )
        assert response.status_code == 302
        obj.refresh_from_db()
        assert obj.failed_at is None and obj.attempts == 0
        assert replay_model.objects.count() == 1
        assert (
            admin_client.post(
                reverse("admin:platform_operation", args=[operation]),
                {
                    "event_id": obj.pk,
                    "confirm": "on",
                },
            ).status_code
            == 200
        )
        assert replay_model.objects.count() == 1


def test_demo_missing_records_and_weak_password_are_refused(
    demo, platform_operator, settings, monkeypatch
):
    get_user_model().objects.filter(pk=demo["users"]["member"]["id"]).update(
        username="changed-demo"
    )
    output = io.StringIO()
    call_command("seed_demo_data", operator=platform_operator.username, stdout=output)
    assert json.loads(output.getvalue()) == demo  # Reruns preserve operator edits.
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "short")
    with pytest.raises(CommandError, match="12"):
        call_command("seed_demo_data", operator=platform_operator.username, namespace="weak")
    assert not Product.objects.filter(code="demo-weak").exists()
    manifest = DemoDataset.objects.get().manifest
    manifest["records"]["organizations.Organization"].append("00000000-0000-0000-0000-000000000001")
    DemoDataset.objects.update(manifest=manifest)
    with pytest.raises(CommandError, match="missing"):
        call_command("seed_demo_data", operator=platform_operator.username)


def test_admin_search_filters_and_confirmation(admin_client, demo):
    for model in admin.site._registry:
        opts = model._meta
        response = admin_client.get(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist"), {"q": "demo"}
        )
        assert response.status_code == 200, model._meta.label
    response = admin_client.get(
        reverse("admin:billing_subscription_changelist"), {"period_state": "active"}
    )
    assert response.status_code == 200
    response = admin_client.get(
        reverse("admin:integrations_productentitlementsync_changelist"), {"sync_state": "pending"}
    )
    assert response.status_code == 200
    before = Organization.objects.count()
    response = admin_client.post(
        reverse("admin:platform_operation", args=["organization"]),
        {
            "name": "Unconfirmed",
            "owner_id": demo["users"]["owner"]["id"],
        },
    )
    assert response.status_code == 200
    assert "confirm" in response.context["form"].errors
    assert Organization.objects.count() == before


def test_organization_membership_and_governance_keep_domain_authority(
    admin_client, demo, platform_operator
):
    from apps.controlplane.models import PlatformOwnership
    from apps.organizations.models import Membership

    org_id = demo["organizations"]["active"]
    member = Membership.objects.get(organization_id=org_id, user_id=demo["users"]["member"]["id"])
    response = admin_client.post(
        reverse("admin:platform_operation", args=["membership"]),
        {
            "organization_id": org_id,
            "membership_id": member.pk,
            "role": "owner",
            "is_active": "yes",
            "confirm": "on",
        },
    )
    assert response.status_code == 200
    member.refresh_from_db()
    assert member.role == "member"  # Superuser is not an owner of this organization.
    response = admin_client.post(
        reverse("admin:platform_operation", args=["service-manager"]),
        {
            "product_id": Product.objects.get(code=demo["product_code"]).pk,
            "user_id": member.user_id,
            "enabled": "yes",
            "confirm": "on",
        },
    )
    assert response.status_code == 200
    assert not PlatformOwnership.objects.exists()
    response = admin_client.post(
        reverse("admin:platform_operation", args=["transfer-platform"]),
        {
            "user_id": member.user_id,
            "current_password": "never-echo-this-password",
            "confirm": "on",
        },
    )
    assert response.status_code == 200
    assert "never-echo-this-password" not in response.content.decode()
    assert not PlatformOwnership.objects.exists()
    # Real organization authority works, but staff status is only a UI entry requirement.
    owner = get_user_model().objects.get(pk=demo["users"]["owner"]["id"])
    owner.is_staff = True
    owner.save(update_fields=["is_staff"])
    client = Client()
    client.force_login(owner)
    response = client.post(
        reverse("admin:platform_operation", args=["access"]),
        {
            "organization_id": org_id,
            "membership_id": member.pk,
            "role": "auditor",
            "overrides": json.dumps({"audit.view": True}),
            "confirm": "on",
        },
    )
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.role == "auditor"
    assert member.permission_overrides.get(code="audit.view").is_allowed


def test_demo_users_cannot_enter_admin(demo):
    client = Client()
    user = get_user_model().objects.get(pk=demo["users"]["owner"]["id"])
    client.force_login(user)
    assert client.get("/admin/").status_code == 302
    assert client.get(reverse("admin:platform_operations")).status_code == 302
    assert (
        client.post(reverse("admin:platform_operation", args=["organization"]), {}).status_code
        == 302
    )


def test_demo_bare_command_creates_local_admin_and_replays(settings, monkeypatch):
    from apps.controlplane.models import PlatformOwnership

    settings.DEBUG = True
    password = "Test-only-Demo-912!sample"
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", password)
    output = io.StringIO()
    # Exercise the actual no-argument parser contract, too.
    from apps.controlplane.management.commands.seed_demo_data import Command

    assert Command().create_parser("manage.py", "seed_demo_data").parse_args([]).operator is None
    call_command("seed_demo_data", stdout=output)
    manifest = json.loads(output.getvalue())
    operator = get_user_model().objects.get(username="demo-showcase-operator")
    assert operator.is_superuser and operator.is_staff and operator.is_active
    assert operator.check_password("DemoPass!123")
    assert manifest["operator"] == {
        "username": operator.username,
        "id": str(operator.pk),
        "created_by_seed": True,
    }
    assert get_user_model().objects.count() == 7
    assert get_user_model().objects.filter(is_staff=True).count() == 1
    assert not PlatformOwnership.objects.exists()
    assert password not in output.getvalue()
    monkeypatch.delenv("PLATFORM_DEMO_PASSWORD")
    again = io.StringIO()
    with patch("apps.controlplane.management.commands.seed_demo_data.getpass") as prompt:
        call_command("seed_demo_data", stdout=again)
    prompt.assert_not_called()
    assert json.loads(again.getvalue()) == manifest
    assert get_user_model().objects.count() == 7


def test_demo_bare_command_reuses_existing_admin(settings, platform_operator, monkeypatch):
    settings.DEBUG = True
    original_password = platform_operator.password
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    output = io.StringIO()
    call_command("seed_demo_data", stdout=output)
    manifest = json.loads(output.getvalue())
    assert manifest["operator"]["id"] == str(platform_operator.pk)
    assert manifest["operator"]["created_by_seed"] is False
    platform_operator.refresh_from_db()
    assert platform_operator.password == original_password
    assert not get_user_model().objects.filter(username="demo-showcase-operator").exists()


def test_demo_explicit_operator_never_falls_back_or_promotes(settings):
    settings.DEBUG = True
    user = get_user_model().objects.create_user(username="ordinary", password=None)
    with patch("apps.controlplane.management.commands.seed_demo_data.getpass") as prompt:
        with pytest.raises(CommandError, match="never promoted"):
            call_command("seed_demo_data", operator=user.username)
    prompt.assert_not_called()
    user.refresh_from_db()
    assert not user.is_superuser and not user.is_staff
    assert get_user_model().objects.count() == 1
    assert not DemoDataset.objects.exists()


def test_demo_reserved_admin_collision_never_promotes(settings):
    settings.DEBUG = True
    user = get_user_model().objects.create_user(username="demo-showcase-operator", password=None)
    with patch("apps.controlplane.management.commands.seed_demo_data.getpass") as prompt:
        with pytest.raises(CommandError, match="no privileges changed"):
            call_command("seed_demo_data")
    prompt.assert_not_called()
    user.refresh_from_db()
    assert not user.is_staff and not user.is_superuser
    assert get_user_model().objects.count() == 1
    assert not Product.objects.exists()


def test_demo_bare_command_remains_blocked_in_production(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("seed_demo_data")
    assert not get_user_model().objects.exists()


def test_new_demo_admin_is_rolled_back_with_dataset(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    with patch(
        "apps.controlplane.management.commands.seed_demo_data.publish_offer",
        side_effect=RuntimeError("injected"),
    ):
        with pytest.raises(RuntimeError):
            call_command("seed_demo_data")
    assert not get_user_model().objects.exists()
    assert not DemoDataset.objects.exists()
    assert not Product.objects.exists()


def test_demo_auto_selection_is_stable_and_does_not_reactivate_accounts(settings, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    settings.DEBUG = True
    User = get_user_model()
    first = User.objects.create_superuser(username="first-admin", password=None)
    second = User.objects.create_superuser(username="second-admin", password=None)
    disabled = User.objects.create_superuser(
        username="disabled-admin", password=None, is_active=False
    )
    User.objects.filter(pk=first.pk).update(date_joined=timezone.now() - timedelta(days=2))
    User.objects.filter(pk=second.pk).update(date_joined=timezone.now() - timedelta(days=1))
    User.objects.filter(pk=disabled.pk).update(date_joined=timezone.now() - timedelta(days=3))
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    output = io.StringIO()
    call_command("seed_demo_data", stdout=output)
    assert json.loads(output.getvalue())["operator"]["id"] == str(first.pk)
    disabled.refresh_from_db()
    assert not disabled.is_active
    assert User.objects.filter(is_superuser=True).count() == 3


def test_bare_demo_command_prompts_without_extra_setup(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.delenv("PLATFORM_DEMO_PASSWORD", raising=False)
    output = io.StringIO()
    password = "Test-only-Demo-912!sample"
    with patch(
        "apps.controlplane.management.commands.seed_demo_data.getpass",
        side_effect=[password, password],
    ) as prompt:
        call_command("seed_demo_data", stdout=output)
    assert prompt.call_count == 2
    assert (
        get_user_model()
        .objects.get(username="demo-showcase-operator")
        .check_password("DemoPass!123")
    )
    assert password not in output.getvalue()


def test_fixed_demo_admin_password_prints_only_after_creation(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    output, console = io.StringIO(), io.StringIO()
    call_command("seed_demo_data", stdout=output, stderr=console)
    operator = get_user_model().objects.get(username="demo-showcase-operator")
    assert operator.check_password("DemoPass!123")
    assert "Admin username: demo-showcase-operator" in console.getvalue()
    assert "Admin password: DemoPass!123" in console.getvalue()
    assert "LOCAL DEMO ONLY" in console.getvalue()
    assert "DemoPass!123" not in output.getvalue()
    assert "DemoPass!123" not in json.dumps(DemoDataset.objects.get().manifest)
    # A subsequent run must not advertise the old password or reset an operator edit.
    operator.set_password("Changed-demo-only-password!987")
    operator.save(update_fields=["password"])
    console = io.StringIO()
    call_command("seed_demo_data", stdout=io.StringIO(), stderr=console)
    assert "Admin password:" not in console.getvalue()
    operator.refresh_from_db()
    assert operator.check_password("Changed-demo-only-password!987")


def test_existing_admin_password_is_neither_changed_nor_advertised(
    settings, monkeypatch, platform_operator
):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    before = platform_operator.password
    console = io.StringIO()
    call_command("seed_demo_data", stdout=io.StringIO(), stderr=console)
    assert "Admin password:" not in console.getvalue()
    platform_operator.refresh_from_db()
    assert platform_operator.password == before


def test_failed_seed_does_not_print_fixed_admin_credentials(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("PLATFORM_DEMO_PASSWORD", "Test-only-Demo-912!sample")
    console = io.StringIO()
    with patch(
        "apps.controlplane.management.commands.seed_demo_data.publish_offer",
        side_effect=RuntimeError("injected"),
    ):
        with pytest.raises(RuntimeError):
            call_command("seed_demo_data", stdout=io.StringIO(), stderr=console)
    assert "Admin password:" not in console.getvalue()
    assert not get_user_model().objects.exists()
