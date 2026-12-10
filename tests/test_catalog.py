import copy
import json
import uuid
from io import StringIO
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import CatalogChange, Feature, Product
from apps.catalog.selectors import products
from apps.catalog.services import synchronize_catalog
from apps.entitlements.models import FeatureGrant, SeatAssignment
from apps.organizations.models import Membership
from config.exceptions import DomainError

pytestmark = pytest.mark.django_db


@pytest.fixture
def manifest():
    return {
        "products": [
            {
                "code": "hiflow",
                "name": "HiFlow",
                "features": [
                    {"code": "projects", "name": "Projects", "service_feature_id": "hf.projects"}
                ],
            }
        ]
    }


def catalog_urls(feature):
    return [
        reverse("products"),
        reverse("product", args=[feature.product_id]),
        reverse("features", args=[feature.product_id]),
        reverse("feature", args=[feature.product_id, feature.pk]),
    ]


def test_read_contracts(client, org, feature):
    listing, detail, features, feature_detail = [client.get(url) for url in catalog_urls(feature)]
    product = {
        "id": str(feature.product_id),
        "code": "hiflow",
        "name": "HiFlow",
        "features": [
            {
                "id": str(feature.pk),
                "code": "projects",
                "name": "Projects",
                "description": "",
                "service_feature_id": None,
            }
        ],
    }
    assert listing.data["results"] == [product]
    assert detail.data == product
    assert features.data["results"] == product["features"]
    assert feature_detail.data == product["features"][0]
    for response in (listing, detail, features, feature_detail):
        assert response.status_code == 200
        assert "no-store" in response["Cache-Control"]
    assert not FeatureGrant.objects.exists() and not SeatAssignment.objects.exists()


@pytest.mark.parametrize("identity", ["anonymous", "outsider", "inactive", "staff", "superuser"])
def test_catalog_requires_active_membership_without_staff_bypass(
    client, owner, outsider, platform_operator, feature, identity
):
    actor = {
        "anonymous": None,
        "outsider": outsider,
        "inactive": owner,
        "staff": owner,
        "superuser": platform_operator,
    }[identity]
    if identity == "staff":
        owner.is_staff = True
        owner.save()
    if identity == "inactive":
        owner.is_active = False
        owner.save()
    client.force_authenticate(actor)
    for url in catalog_urls(feature):
        assert client.get(url).status_code == 403


def test_membership_revocation_is_effective_on_next_read(client, org, feature):
    assert client.get(reverse("product", args=[feature.product_id])).status_code == 200
    Membership.objects.filter(organization=org).update(is_active=False)
    for url in catalog_urls(feature):
        assert client.get(url).status_code == 403


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_active_member_can_read_metadata(client, member, membership, feature, role):
    membership.role = role
    membership.save()
    client.force_authenticate(member)
    for url in catalog_urls(feature):
        assert client.get(url).status_code == 200


def test_feature_is_scoped_to_product(client, org, feature):
    other = Product.objects.create(code="other", name="Other")
    assert client.get(reverse("feature", args=[other.pk, feature.pk])).status_code == 404
    assert (
        client.get(reverse("feature", args=[feature.product_id, uuid.uuid4()])).status_code == 404
    )
    assert client.get(reverse("product", args=[uuid.uuid4()])).status_code == 404
    assert client.get(reverse("features", args=[uuid.uuid4()])).status_code == 404
    assert client.get(reverse("features", args=[other.pk])).data["results"] == []
    assert client.get("/api/v1/products/not-a-uuid/").status_code == 404


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_metadata_has_no_public_write_routes(client, org, feature, method):
    for url in catalog_urls(feature):
        assert (
            getattr(client, method)(url, {"name": "Overwritten"}, format="json").status_code == 405
        )
    feature.refresh_from_db()
    assert feature.name == "Projects"


def test_catalog_pagination_and_stable_order(client, org):
    Product.objects.bulk_create(
        [Product(code=f"p{i:02}", name=str(i)) for i in reversed(range(51))]
    )
    first = client.get(reverse("products"))
    assert first.data["count"] == 51 and len(first.data["results"]) == 50
    assert [p["code"] for p in first.data["results"]] == [f"p{i:02}" for i in range(50)]
    assert client.get(reverse("products"), {"page": 2}).data["results"][0]["code"] == "p50"
    assert client.get(reverse("products"), {"page": 3}).status_code == 404
    product = Product.objects.get(code="p00")
    Feature.objects.bulk_create(
        [Feature(product=product, code=f"f{i:02}", name=str(i)) for i in reversed(range(51))]
    )
    features = client.get(reverse("features", args=[product.pk]))
    assert features.data["count"] == 51 and len(features.data["results"]) == 50
    assert features.data["results"][0]["code"] == "f00"
    assert (
        client.get(reverse("features", args=[product.pk]), {"page": 2}).data["results"][0]["code"]
        == "f50"
    )
    assert client.get(reverse("features", args=[product.pk]), {"page": 3}).status_code == 404
    nested = client.get(reverse("product", args=[product.pk])).data["features"]
    assert [f["code"] for f in nested] == [f"f{i:02}" for i in range(51)]


def test_nested_product_read_has_no_n_plus_one(django_assert_num_queries):
    for index in range(15):
        product = Product.objects.create(code=f"p{index}", name="Product")
        Feature.objects.create(product=product, code="f", name="Feature")
    with django_assert_num_queries(2):
        assert sum(len(product.features.all()) for product in products()) == 15


def test_catalog_sync_creates_once_and_records_history(platform_operator, manifest):
    original = copy.deepcopy(manifest)
    result = synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert (result.products_created, result.features_created, result.names_updated) == (1, 1, 0)
    assert manifest == original
    change = CatalogChange.objects.get(pk=result.change_id)
    assert change.actor == platform_operator
    assert [item["kind"] for item in change.changes] == ["product", "feature", "feature_metadata"]
    assert all(item["before"] is None for item in change.changes)
    assert change.changes[0]["after"] == {"name": "HiFlow"}
    repeat = synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert (repeat.products_created, repeat.features_created, repeat.names_updated) == (0, 0, 0)
    assert repeat.change_id is None
    assert Product.objects.count() == Feature.objects.count() == CatalogChange.objects.count() == 1
    assert not FeatureGrant.objects.exists()


def test_sync_renames_labels_not_identity_or_entitlements(platform_operator, manifest, grant):
    product_id, feature_id = grant.feature.product_id, grant.feature_id
    manifest["products"][0]["name"] = " عنوان جدید "
    manifest["products"][0]["features"][0]["name"] = "پروژه‌ها"
    result = synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert result.names_updated == 2 and result.products_created == result.features_created == 0
    product = Product.objects.get(pk=product_id)
    feature = Feature.objects.get(pk=feature_id)
    assert product.name == "عنوان جدید" and product.code == "hiflow"
    assert feature.name == "پروژه‌ها" and feature.product_id == product_id
    grant.refresh_from_db()
    assert grant.feature_id == feature_id
    assert CatalogChange.objects.get().changes[0]["before"] == {"name": "HiFlow"}
    with pytest.raises(ProtectedError):
        feature.delete()
    with pytest.raises(ProtectedError):
        product.delete()


def test_omitted_products_features_and_empty_manifest_never_delete(platform_operator, manifest):
    synchronize_catalog(actor=platform_operator, manifest=manifest)
    for empty in (
        {"products": []},
        {"products": [{"code": "hiflow", "name": "HiFlow"}]},
        {"products": [{"code": "hiflow", "name": "HiFlow", "features": []}]},
    ):
        result = synchronize_catalog(actor=platform_operator, manifest=empty)
        assert result.change_id is None
    assert Product.objects.count() == Feature.objects.count() == 1


def test_same_feature_code_allowed_in_different_products(platform_operator, manifest):
    second = copy.deepcopy(manifest["products"][0])
    second["code"] = "second"
    manifest["products"].append(second)
    result = synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert result.products_created == result.features_created == 2
    assert Feature.objects.filter(code="projects").count() == 2


@pytest.mark.parametrize(
    "actor_type", ["anonymous", "owner", "staff", "inactive", "nonstaff_permission"]
)
def test_catalog_sync_requires_explicit_central_authority(owner, manifest, actor_type):
    actor = owner
    if actor_type == "anonymous":
        actor = AnonymousUser()
    elif actor_type in {"staff", "inactive"}:
        owner.is_staff = True
        if actor_type == "inactive":
            owner.is_active = False
            owner.is_superuser = True
        owner.save()
    elif actor_type == "nonstaff_permission":
        owner.user_permissions.add(Permission.objects.get(codename="manage_catalog"))
    with pytest.raises(PermissionDenied):
        synchronize_catalog(actor=actor, manifest=manifest)
    assert not Product.objects.exists() and not CatalogChange.objects.exists()


def test_delegated_central_catalog_permission(owner, manifest):
    owner.is_staff = True
    owner.save()
    owner.user_permissions.add(Permission.objects.get(codename="manage_catalog"))
    assert synchronize_catalog(actor=owner, manifest=manifest).products_created == 1


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        [],
        {},
        {"products": None},
        {"products": {}},
        {"products": [], "extra": True},
        {"products": [None]},
        {"products": [{"code": "p"}]},
        {"products": [{"code": "p", "name": "P", "price": 1}]},
        {"products": [{"code": "p", "name": "P", "features": None}]},
        {"products": [{"code": "p", "name": "P", "features": [{"code": "f"}]}]},
        {
            "products": [
                {
                    "code": "p",
                    "name": "P",
                    "features": [{"code": "f", "name": "F", "product_id": "other"}],
                }
            ]
        },
    ],
)
def test_invalid_manifest_is_rejected_without_writes(platform_operator, invalid):
    with pytest.raises(DomainError) as error:
        synchronize_catalog(actor=platform_operator, manifest=invalid)
    assert error.value.code == "invalid_catalog" and error.value.status == 400
    assert not Product.objects.exists() and not CatalogChange.objects.exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("code", ""),
        ("code", " space"),
        ("code", "not/a/slug"),
        ("code", "نام"),
        ("code", "a" * 51),
        ("code", None),
        ("code", True),
        ("code", "code\n"),
        ("name", ""),
        ("name", "   "),
        ("name", None),
        ("name", 3),
        ("name", "a" * 121),
        ("name", "control\x00char"),
    ],
)
@pytest.mark.parametrize("kind", ["product", "feature"])
def test_product_and_feature_validation(platform_operator, manifest, field, value, kind):
    item = manifest["products"][0]
    if kind == "feature":
        item = item["features"][0]
    item[field] = value
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert not Product.objects.exists()


@pytest.mark.parametrize("kind", ["product", "feature"])
def test_duplicate_codes_in_manifest_are_rejected(platform_operator, manifest, kind):
    entries = manifest["products"] if kind == "product" else manifest["products"][0]["features"]
    entries.append(copy.deepcopy(entries[0]))
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert not Product.objects.exists()


def test_manifest_limits(platform_operator, manifest, monkeypatch):
    monkeypatch.setattr("apps.catalog.services.MAX_PRODUCTS", 0)
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=manifest)
    monkeypatch.setattr("apps.catalog.services.MAX_PRODUCTS", 1000)
    monkeypatch.setattr("apps.catalog.services.MAX_FEATURES", 0)
    with pytest.raises(DomainError):
        synchronize_catalog(actor=platform_operator, manifest=manifest)


def test_history_failure_rolls_back_metadata(platform_operator, manifest):
    with patch("apps.catalog.services.CatalogChange.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert not Product.objects.exists() and not Feature.objects.exists()
    synchronize_catalog(actor=platform_operator, manifest=manifest)
    manifest["products"][0]["name"] = "Renamed"
    with patch("apps.catalog.services.CatalogChange.objects.create", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            synchronize_catalog(actor=platform_operator, manifest=manifest)
    assert Product.objects.get().name == "HiFlow" and CatalogChange.objects.count() == 1


def test_unique_code_constraints(feature):
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.create(code=feature.product.code, name="Duplicate")
    with pytest.raises(IntegrityError), transaction.atomic():
        Feature.objects.create(product=feature.product, code=feature.code, name="Duplicate")


def test_sync_command_replay_and_output(platform_operator, manifest, tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(manifest))
    first, second = StringIO(), StringIO()
    call_command("sync_catalog", str(path), operator=platform_operator.username, stdout=first)
    call_command("sync_catalog", str(path), operator=platform_operator.username, stdout=second)
    assert "Products created: 1; features created: 1" in first.getvalue()
    assert "none (no changes)" in second.getvalue()
    assert CatalogChange.objects.count() == 1


@pytest.mark.parametrize(
    "contents",
    [
        b"{",
        b"\xff",
        b'{"products": [], "products": []}',
        b'{"products": [{"code": "a", "code": "b", "name": "X"}]}',
        b"{}",
        b"[]",
        b" " * (1024 * 1024 + 1),
    ],
)
def test_sync_command_rejects_invalid_input(platform_operator, tmp_path, contents):
    path = tmp_path / "catalog.json"
    path.write_bytes(contents)
    with pytest.raises(CommandError):
        call_command("sync_catalog", str(path), operator=platform_operator.username)
    assert not Product.objects.exists()


def test_sync_command_authorization_and_missing_file(owner, platform_operator, tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text('{"products": []}')
    for username in ("not-an-operator", owner.username):
        with pytest.raises(CommandError):
            call_command("sync_catalog", str(path), operator=username)
    with pytest.raises(CommandError):
        call_command(
            "sync_catalog", str(tmp_path / "missing.json"), operator=platform_operator.username
        )


def test_central_sync_does_not_fabricate_tenant_events(platform_operator, manifest, org):
    from apps.audit.models import AuditEntry
    from apps.integrations.models import OutboxEvent

    before = (AuditEntry.objects.count(), OutboxEvent.objects.count(), org.version)
    synchronize_catalog(actor=platform_operator, manifest=manifest)
    org.refresh_from_db()
    assert (AuditEntry.objects.count(), OutboxEvent.objects.count(), org.version) == before


def test_demo_bootstrap_preserves_existing_catalog_labels(
    platform_operator, feature, monkeypatch, settings
):
    settings.DEBUG = True
    product = feature.product
    product.name = "Existing product label"
    product.save()
    feature.name = "Existing feature label"
    feature.save()
    monkeypatch.setattr(
        "apps.organizations.management.commands.bootstrap_demo.getpass",
        lambda prompt: "demo-password-12345",
    )
    call_command("bootstrap_demo", operator=platform_operator.username, stdout=StringIO())
    product.refresh_from_db()
    feature.refresh_from_db()
    assert product.name == "Existing product label" and feature.name == "Existing feature label"
    assert not CatalogChange.objects.exists()  # Existing names produce a no-op, even in bootstrap.


def test_demo_bootstrap_rolls_back_without_catalog_permission(owner, monkeypatch, settings):
    from django.contrib.auth import get_user_model

    from apps.organizations.models import Organization

    settings.DEBUG = True
    owner.is_staff = True
    owner.save()
    owner.user_permissions.add(Permission.objects.get(codename="provision_organization"))
    monkeypatch.setattr(
        "apps.organizations.management.commands.bootstrap_demo.getpass",
        lambda prompt: "demo-password-12345",
    )
    with pytest.raises(CommandError, match="catalog.manage_catalog"):
        call_command(
            "bootstrap_demo",
            operator=owner.username,
            service_feature_id="test.projects",
            stdout=StringIO(),
        )
    assert not get_user_model().objects.filter(username__startswith="demo-owner").exists()
    assert not Organization.objects.exists() and not Product.objects.exists()
