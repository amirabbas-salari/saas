"""Controlled central catalog writes, independent of tenant permissions and billing."""

import re
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import PermissionDenied

from config.exceptions import DomainError

from .models import CatalogChange, Feature, Product

MAX_PRODUCTS = 1000
MAX_FEATURES = 5000


@dataclass(frozen=True)
class CatalogSyncResult:
    products_created: int
    features_created: int
    names_updated: int
    change_id: UUID | None


def _invalid(message):
    raise DomainError("invalid_catalog", message, 400)


def _object(value, *, required, optional=frozenset(), location):
    if not isinstance(value, dict) or not required <= value.keys():
        _invalid(f"{location}: expected an object with {', '.join(sorted(required))}.")
    if value.keys() - required - optional:
        _invalid(f"{location}: unknown fields are not allowed.")


def _metadata(value, location):
    code, name = value["code"], value["name"]
    # Codes are identities, not labels. Preserve existing SlugField case/underscore semantics.
    if not isinstance(code, str) or not re.fullmatch(r"[-a-zA-Z0-9_]{1,50}", code):
        _invalid(f"{location}: code must be 1–50 ASCII letters, digits, underscores or hyphens.")
    if not isinstance(name, str):
        _invalid(f"{location}: name must be a string.")
    name = name.strip()
    if not name or len(name) > 120 or any(ord(char) < 32 or ord(char) == 127 for char in name):
        _invalid(f"{location}: name must be 1–120 characters without control characters.")
    return {"code": code, "name": name}


def validate_manifest(manifest):
    """Validate the entire input before writing; never silently coerce or ignore keys."""
    _object(manifest, required={"products"}, location="catalog")
    products = manifest["products"]
    if not isinstance(products, list) or len(products) > MAX_PRODUCTS:
        _invalid(f"products must be an array of at most {MAX_PRODUCTS} items.")
    normalized, seen_products, feature_count = [], set(), 0
    for index, product in enumerate(products):
        location = f"products[{index}]"
        _object(product, required={"code", "name"}, optional={"features"}, location=location)
        item = _metadata(product, location)
        if item["code"] in seen_products:
            _invalid(f"{location}: duplicate product code.")
        seen_products.add(item["code"])
        features = product.get("features", [])
        if not isinstance(features, list):
            _invalid(f"{location}.features must be an array.")
        feature_count += len(features)
        if feature_count > MAX_FEATURES:
            _invalid(f"catalog may contain at most {MAX_FEATURES} features per sync.")
        item["features"], seen_features = [], set()
        for feature_index, feature in enumerate(features):
            feature_location = f"{location}.features[{feature_index}]"
            _object(
                feature,
                required={"code", "name"},
                optional={"description", "service_feature_id"},
                location=feature_location,
            )
            entry = _metadata(feature, feature_location)
            if "description" in feature:
                description = feature["description"]
                if (
                    not isinstance(description, str)
                    or len(description) > 4000
                    or any(
                        (ord(c) < 32 and c != "\n")
                        or 127 <= ord(c) <= 159
                        or 0xD800 <= ord(c) <= 0xDFFF
                        for c in description
                    )
                ):
                    _invalid(f"{feature_location}: invalid description.")
                entry["description"] = description
            if "service_feature_id" in feature:
                remote = feature["service_feature_id"]
                if not isinstance(remote, str) or not re.fullmatch(
                    r"[a-zA-Z0-9_.:-]{1,160}", remote
                ):
                    _invalid(f"{feature_location}: invalid service feature ID.")
                entry["service_feature_id"] = remote
            if entry["code"] in seen_features:
                _invalid(f"{feature_location}: duplicate feature code within product.")
            seen_features.add(entry["code"])
            item["features"].append(entry)
        item["features"].sort(key=lambda feature: feature["code"])
        normalized.append(item)
    return sorted(normalized, key=lambda product: product["code"])


def _record_metadata(*, instance, created, name, kind, changes):
    if not created and instance.name == name:
        return
    before = None if created else {"name": instance.name}
    if not created:
        instance.name = name
        instance.save(update_fields=["name"])
    changes.append(
        {
            "kind": kind,
            "id": str(instance.pk),
            "code": instance.code,
            "product_id": str(instance.product_id) if kind == "feature" else str(instance.pk),
            "before": before,
            "after": {"name": name},
        }
    )


@transaction.atomic
def synchronize_catalog(*, actor, manifest):
    """Add products/features and update labels; omitted records are NEVER removed.

    Identifiers and product associations are immutable in this use case. Lock products in
    code order (including newly created rows); feature writes share their parent's lock.
    get_or_create uses unique code constraints for concurrent initial creation. All writers use
    this service; SQLite does not provide the PostgreSQL concurrency guarantee.
    """
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("catalog.manage_catalog")
    ):
        raise PermissionDenied("Active central staff with catalog.manage_catalog required.")
    products = validate_manifest(manifest)
    changes = []
    products_created = features_created = names_updated = 0
    for item in products:
        product, created = Product.objects.get_or_create(
            code=item["code"], defaults={"name": item["name"]}
        )
        product = Product.objects.select_for_update().get(pk=product.pk)
        products_created += int(created)
        names_updated += int(not created and product.name != item["name"])
        _record_metadata(
            instance=product, created=created, name=item["name"], kind="product", changes=changes
        )
        for entry in item["features"]:
            feature, created = Feature.objects.get_or_create(
                product=product, code=entry["code"], defaults={"name": entry["name"]}
            )
            if created and "service_feature_id" not in entry:
                _invalid(
                    "New commercial features require the actual defining service's feature ID."
                )
            features_created += int(created)
            names_updated += int(not created and feature.name != entry["name"])
            _record_metadata(
                instance=feature,
                created=created,
                name=entry["name"],
                kind="feature",
                changes=changes,
            )
            metadata = {}
            for field in ("description", "service_feature_id"):
                if field in entry and getattr(feature, field) != entry[field]:
                    if field == "service_feature_id":
                        if feature.service_feature_id is not None:
                            _invalid(
                                "Service feature mapping is immutable; explicit migration required."
                            )
                        if (
                            Feature.objects.filter(product=product, service_feature_id=entry[field])
                            .exclude(pk=feature.pk)
                            .exists()
                        ):
                            _invalid("Duplicate service feature ID within product.")
                    metadata[field] = entry[field]
            if metadata:
                before = None if created else {field: getattr(feature, field) for field in metadata}
                for field, value in metadata.items():
                    setattr(feature, field, value)
                feature.save(update_fields=list(metadata))
                changes.append(
                    {
                        "kind": "feature_metadata",
                        "id": str(feature.pk),
                        "before": before,
                        "after": metadata,
                    }
                )
    # A replay is a real no-op, including history. No tenant audit/outbox event is fabricated.
    change = CatalogChange.objects.create(actor=actor, changes=changes) if changes else None
    return CatalogSyncResult(
        products_created=products_created,
        features_created=features_created,
        names_updated=names_updated,
        change_id=change.pk if change else None,
    )
