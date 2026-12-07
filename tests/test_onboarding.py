from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import Http404
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.accounts.models import LoginBucket, SecurityEvent
from apps.accounts.services import register_user
from apps.billing.models import Order
from apps.billing.services import confirm_manual_payment, publish_offer
from apps.entitlements.models import FeatureGrant
from apps.integrations.identities import bind_organization_identity, bind_user_identity
from apps.integrations.models import OrganizationServiceIdentity, OutboxEvent, UserServiceIdentity
from apps.organizations.models import Membership, Organization, OrganizationCreation
from apps.organizations.services import create_own_organization
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db
PASSWORD = "Strong-random-onboarding-732!"


def register(browser, **changes):
    return browser.post(
        reverse("accounts:register"),
        {"username": "new-user", "password": PASSWORD, "password_confirm": PASSWORD} | changes,
        format="json",
    )


def test_real_csrf_registration_login_create_buy():
    # Full CSRF/browser setup is exercised separately with a populated plan below.
    browser = APIClient(enforce_csrf_checks=True)
    assert register(browser).status_code == 403
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    response = browser.post(
        reverse("accounts:register"),
        {"username": "new-user", "password": PASSWORD, "password_confirm": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 201
    user = get_user_model().objects.get(username="new-user")
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert user.check_password(PASSWORD) and user.password != PASSWORD
    assert "password" not in response.data and "email" not in response.data
    assert browser.get(reverse("me")).status_code == 403  # no implicit session
    assert SecurityEvent.objects.get(user=user).kind == "registered"


@pytest.mark.parametrize(
    "changes",
    [
        {"password_confirm": "different"},
        {"password": "short", "password_confirm": "short"},
        {"username": "bad/name"},
        {"username": ""},
        {"is_staff": True},
        {"is_superuser": True},
        {"is_active": False},
        {"email": "someone@example.test"},
        {"id": str(uuid4())},
    ],
)
def test_registration_invalid_or_privileged_fields_rejected(changes):
    response = register(APIClient(), **changes)
    assert response.status_code == 400
    assert not get_user_model().objects.filter(username="new-user").exists()
    assert not SecurityEvent.objects.exists()


def test_duplicate_normalized_username_does_not_overwrite():
    register_user(username="Ａlice", password=PASSWORD, password_confirm=PASSWORD)
    with pytest.raises(DomainError) as exc:
        register_user(username="Alice", password=PASSWORD, password_confirm=PASSWORD)
    assert exc.value.code == "username_unavailable"
    assert get_user_model().objects.count() == 1


def test_registration_audit_failure_rolls_back_account():
    with patch("apps.accounts.services.SecurityEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            register_user(username="fresh", password=PASSWORD, password_confirm=PASSWORD)
    assert not get_user_model().objects.exists()


def test_registration_bad_input_budget_persists(settings):
    settings.ACCOUNTS_REGISTRATION_IP_LIMIT = 2
    browser = APIClient()
    for _ in range(2):
        assert browser.post(reverse("accounts:register"), {}, format="json").status_code == 400
    response = register(browser)
    assert response.status_code == 429 and "Retry-After" in response
    assert LoginBucket.objects.get().failures == 2


def test_self_service_full_flow_to_pending_order_and_manual_activation(feature, platform_operator):
    offer = publish_offer(
        actor=platform_operator,
        product_id=feature.product_id,
        code="monthly",
        name="Monthly",
        amount_irr=100000,
        seat_limit=3,
        feature_ids=[feature.pk],
    )
    browser = APIClient(enforce_csrf_checks=True)
    token = browser.get(reverse("accounts:csrf")).data["csrf_token"]
    headers = {"HTTP_X_CSRFTOKEN": token}
    assert (
        browser.post(
            reverse("accounts:register"),
            {"username": "new-user", "password": PASSWORD, "password_confirm": PASSWORD},
            format="json",
            **headers,
        ).status_code
        == 201
    )
    response = browser.post(
        reverse("accounts:login"),
        {"username": "new-user", "password": PASSWORD},
        format="json",
        **headers,
    )
    assert response.status_code == 200
    headers = {"HTTP_X_CSRFTOKEN": response.data["csrf_token"]}
    body = {"name": "My company", "idempotency_key": str(uuid4())}
    assert browser.post(reverse("organizations"), body, format="json").status_code == 403
    created = browser.post(reverse("organizations"), body, format="json", **headers)
    assert created.status_code == 201
    org_id = created.data["id"]
    assert (
        browser.post(reverse("organizations"), body, format="json", **headers).data["id"] == org_id
    )
    assert Membership.objects.get(organization_id=org_id).role == "owner"
    assert browser.get(reverse("billing-plans", args=[org_id])).data["count"] == 1
    response = browser.post(
        reverse("billing-orders", args=[org_id]),
        {"offer_id": str(offer.pk), "idempotency_key": str(uuid4())},
        format="json",
        **headers,
    )
    assert response.status_code == 201 and response.data["status"] == "pending"
    assert not FeatureGrant.objects.exists()
    order = Order.objects.get(pk=response.data["id"])
    confirm_manual_payment(
        actor=platform_operator,
        organization_id=org_id,
        order_id=order.pk,
        settlement_reference="verified-onboarding",
        amount_irr=100000,
        currency="IRR",
    )
    assert FeatureGrant.objects.filter(organization_id=org_id).count() == 1
    assert not UserServiceIdentity.objects.exists()  # never fabricate HiFlow identities


def test_creation_keys_scoped_and_replay_not_privilege_restore(owner, outsider):
    key = uuid4()
    first = create_own_organization(actor=owner, name="My org", idempotency_key=key)
    assert create_own_organization(actor=owner, name=" My org ", idempotency_key=key).pk == first.pk
    assert (
        create_own_organization(actor=outsider, name="My org", idempotency_key=key).pk != first.pk
    )
    with pytest.raises(DomainError):
        create_own_organization(actor=owner, name="Other", idempotency_key=key)
    Membership.objects.filter(organization=first, user=owner).update(is_active=False)
    with pytest.raises(Http404):
        create_own_organization(actor=owner, name="My org", idempotency_key=key)
    assert Organization.objects.count() == 2


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x"},
        {"name": "x", "idempotency_key": "bad"},
        {"name": "x", "idempotency_key": str(uuid4()), "owner_id": str(uuid4())},
        {"name": " ", "idempotency_key": str(uuid4())},
        {"name": "bad\nname", "idempotency_key": str(uuid4())},
    ],
)
def test_strict_org_input(client, body):
    assert client.post(reverse("organizations"), body, format="json").status_code == 400
    assert not Organization.objects.exists()


def test_org_budget_and_rollback(client, owner, settings):
    settings.ACCOUNTS_ORGANIZATION_USER_LIMIT = 1
    assert client.post(reverse("organizations"), {}, format="json").status_code == 400
    assert client.post(reverse("organizations"), {}, format="json").status_code == 429
    with patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            create_own_organization(actor=owner, name="Atomic", idempotency_key=uuid4())
    assert not Organization.objects.exists() and not OrganizationCreation.objects.exists()


def test_anonymous_org_create_forbidden():
    assert (
        APIClient()
        .post(reverse("organizations"), {"name": "x", "idempotency_key": str(uuid4())})
        .status_code
        == 403
    )
    with pytest.raises(PermissionDenied):
        create_own_organization(actor=AnonymousUser(), name="x", idempotency_key=uuid4())


def test_mapping_user_org_idempotency_conflicts(owner, outsider, org, feature, platform_operator):
    params = dict(
        actor=platform_operator,
        user_id=owner.pk,
        product_id=feature.product_id,
        external_id="hf-user-1",
    )
    link = bind_user_identity(**params)
    assert bind_user_identity(**params).pk == link.pk
    assert SecurityEvent.objects.filter(user=owner, kind="service_linked").count() == 1
    for changes in ({"external_id": "hf-user-2"}, {"user_id": outsider.pk}):
        with pytest.raises(DomainError) as exc:
            bind_user_identity(**(params | changes))
        assert exc.value.code == "service_identity_conflict"
    org_params = dict(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="hf-org-1",
    )
    org_link = bind_organization_identity(**org_params)
    assert bind_organization_identity(**org_params).pk == org_link.pk
    with pytest.raises(DomainError):
        bind_organization_identity(**(org_params | {"external_id": "hf-org-2"}))
    assert OutboxEvent.objects.filter(event_type="service_identity.organization_bound").count() == 1
    assert OutboxEvent.objects.get(event_type="service_identity.organization_bound").payload == {
        "target_id": str(org_link.pk)
    }


@pytest.mark.parametrize(
    "external_id", ["", " spaces ", "http://x", "x@y", "a" * 161, "a\n", "نام", None]
)
def test_invalid_external_identity(owner, feature, platform_operator, external_id):
    with pytest.raises(DomainError):
        bind_user_identity(
            actor=platform_operator,
            user_id=owner.pk,
            product_id=feature.product_id,
            external_id=external_id,
        )
    assert not UserServiceIdentity.objects.exists()


def test_binding_operator_permissions_not_tenant_role(owner, org, feature):
    params = dict(actor=owner, product_id=feature.product_id, external_id="hf-1")
    with pytest.raises(PermissionDenied):
        bind_user_identity(user_id=owner.pk, **params)
    owner.is_staff = True
    owner.save()
    with pytest.raises(PermissionDenied):
        bind_organization_identity(organization_id=org.pk, **params)
    owner.user_permissions.add(Permission.objects.get(codename="manage_service_identities"))
    params["actor"] = get_user_model().objects.get(pk=owner.pk)
    assert bind_user_identity(user_id=owner.pk, **params).user_id == owner.pk


def test_mapping_api_read_only_private(client, owner, outsider, org, feature, platform_operator):
    bind_user_identity(
        actor=platform_operator,
        user_id=owner.pk,
        product_id=feature.product_id,
        external_id="hf-user",
    )
    bind_user_identity(
        actor=platform_operator,
        user_id=outsider.pk,
        product_id=feature.product_id,
        external_id="hf-outsider",
    )
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="hf-org",
    )
    url = reverse("user-service-identities")
    response = client.get(url)
    assert response.status_code == 200 and response.data["count"] == 1
    assert str(response.data["results"][0]["platform_user_id"]) == str(owner.pk)
    assert "bound_by" not in response.content.decode() and "no-store" in response["Cache-Control"]
    assert client.post(url, {}).status_code == 405
    org_url = reverse("organization-service-identities", args=[org.pk])
    assert client.get(org_url).data["count"] == 1
    client.force_authenticate(platform_operator)
    assert client.get(org_url).status_code == 404
    assert client.get(url).data["count"] == 0


def test_member_cannot_read_org_links(client, member, membership, org):
    client.force_authenticate(member)
    assert client.get(reverse("organization-service-identities", args=[org.pk])).status_code == 403


def test_mapping_rollbacks(owner, org, feature, platform_operator):
    with patch(
        "apps.integrations.identities.SecurityEvent.objects.create", side_effect=RuntimeError
    ):
        with pytest.raises(RuntimeError):
            bind_user_identity(
                actor=platform_operator,
                user_id=owner.pk,
                product_id=feature.product_id,
                external_id="hf-u",
            )
    assert not UserServiceIdentity.objects.exists()
    with patch("apps.integrations.services.OutboxEvent.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            bind_organization_identity(
                actor=platform_operator,
                organization_id=org.pk,
                product_id=feature.product_id,
                external_id="hf-o",
            )
    assert not OrganizationServiceIdentity.objects.exists()


def test_mapping_cli_and_no_remote_creation(owner, feature, platform_operator):
    output = StringIO()
    args = [
        "--kind",
        "user",
        "--central-id",
        str(owner.pk),
        "--product",
        str(feature.product_id),
        "--external-id",
        "hf-real-id",
    ]
    with pytest.raises(CommandError):
        call_command("bind_service_identity", "--operator", owner.username, *args, stdout=output)
    call_command(
        "bind_service_identity", "--operator", platform_operator.username, *args, stdout=output
    )
    assert UserServiceIdentity.objects.get().external_id == "hf-real-id"
    assert "hf-real-id" not in output.getvalue()


def test_external_ids_independent_per_product_and_org_uniqueness(
    owner, org, feature, platform_operator
):
    from apps.catalog.models import Product
    from apps.organizations.services import create_organization

    other_product = Product.objects.create(code="another", name="Another")
    for product_id in (feature.product_id, other_product.pk):
        bind_user_identity(
            actor=platform_operator, user_id=owner.pk, product_id=product_id, external_id="opaque-1"
        )
    assert UserServiceIdentity.objects.count() == 2
    other_org = create_organization(actor=platform_operator, owner=owner, name="Other")
    bind_organization_identity(
        actor=platform_operator,
        organization_id=org.pk,
        product_id=feature.product_id,
        external_id="tenant-1",
    )
    with pytest.raises(DomainError) as exc:
        bind_organization_identity(
            actor=platform_operator,
            organization_id=other_org.pk,
            product_id=feature.product_id,
            external_id="tenant-1",
        )
    assert exc.value.code == "service_identity_conflict"
    assert OrganizationServiceIdentity.objects.count() == 1


def test_suspended_user_cannot_be_bound(owner, feature, platform_operator):
    owner.is_active = False
    owner.save()
    with pytest.raises(Http404):
        bind_user_identity(
            actor=platform_operator,
            user_id=owner.pk,
            product_id=feature.product_id,
            external_id="hf",
        )
    assert not UserServiceIdentity.objects.exists()


def test_unrelated_integrity_error_not_hidden_by_binding(owner, feature, platform_operator):
    from django.db import IntegrityError

    with patch(
        "apps.integrations.identities.UserServiceIdentity.objects.create",
        side_effect=IntegrityError("unrelated"),
    ):
        with pytest.raises(IntegrityError):
            bind_user_identity(
                actor=platform_operator,
                user_id=owner.pk,
                product_id=feature.product_id,
                external_id="hf",
            )


def test_anonymous_identity_read_forbidden():
    assert APIClient().get(reverse("user-service-identities")).status_code == 403
