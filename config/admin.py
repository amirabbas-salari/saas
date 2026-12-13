"""Read-only records: every business mutation goes through the operation center."""

from urllib.parse import urlencode

from django.contrib import admin
from django.db import models
from django.urls import reverse

# These values must never be exposed by a generic detail view or search.
HIDDEN_FIELDS = frozenset(
    {
        "token_digest",
        "digest",
        "proof",
        "rows",
        "payload",
        "envelope_digest",
        "body_digest",
        "settlement_reference",
        "reference",
        "session",
        "key",
    }
)


class OperationalRecordAdmin(admin.ModelAdmin):
    change_form_template = "admin/operational_record_change.html"
    actions = None
    list_per_page = 50
    show_full_result_count = False
    save_on_top = False
    view_on_site = False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        # Django's default also accepts change_model: here observation is explicitly granted.
        opts = self.model._meta
        return request.user.has_perm(f"{opts.app_label}.view_{opts.model_name}")

    def change_view(self, request, object_id, form_url="", extra_context=None):
        from apps.controlplane.admin_operations import OPERATIONS

        links = []
        # get_object is only used after the same explicit view permission as the detail page.
        if self.has_view_permission(request):
            obj = self.get_object(request, object_id)
            if obj is not None:
                specs = {
                    "organizations.organization": (
                        ["allocate", "grant", "invite-email"],
                        {"organization_id": obj.pk},
                    ),
                }
                label = obj._meta.label_lower
                if label == "billing.order":
                    specs[label] = (
                        ["verify-payment", "register-payment"],
                        {"organization_id": obj.organization_id, "order_id": obj.pk},
                    )
                elif label == "billing.paymentauthorization":
                    specs[label] = (
                        ["register-payment"],
                        {
                            "organization_id": obj.order.organization_id,
                            "order_id": obj.order_id,
                        },
                    )
                elif label == "billing.offer":
                    specs[label] = (["availability"], {"offer_id": obj.pk})
                elif label == "organizations.membership":
                    specs[label] = (
                        ["membership", "access", "transfer-organization"],
                        {
                            "organization_id": obj.organization_id,
                            "membership_id": obj.pk,
                        },
                    )
                elif label == "organizations.invitation":
                    specs[label] = (
                        ["revoke-invitation"],
                        {
                            "organization_id": obj.organization_id,
                            "invitation_id": obj.pk,
                        },
                    )
                elif label == "entitlements.featuregrant":
                    specs[label] = (
                        ["revoke-grant"],
                        {
                            "organization_id": obj.organization_id,
                            "grant_id": obj.pk,
                        },
                    )
                elif label == "integrations.servicecredential":
                    specs[label] = (["revoke-credential"], {"credential_id": obj.pk})
                elif label in {"integrations.outboxevent", "integrations.productsignal"}:
                    specs[label] = (
                        ["replay-outbox" if label.endswith("outboxevent") else "replay-signal"],
                        {"event_id": obj.pk},
                    )
                keys, params = specs.get(label, ([], {}))
                for key in keys:
                    if OPERATIONS[key].allowed(request.user):
                        links.append(
                            {
                                "title": OPERATIONS[key].title,
                                "url": reverse(
                                    f"{self.admin_site.name}:platform_operation", args=[key]
                                )
                                + "?"
                                + urlencode(params),
                            }
                        )
        return super().change_view(
            request,
            object_id,
            form_url,
            {
                **(extra_context or {}),
                "record_operations": links,
            },
        )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        relations = [f.name for f in self.model._meta.fields if f.many_to_one or f.one_to_one]
        return qs.select_related(*relations) if relations else qs

    def get_fields(self, request, obj=None):
        fields = []
        for field in self.model._meta.fields:
            if field.name not in HIDDEN_FIELDS:
                fields.append(f"related_{field.name}" if field.is_relation else field.name)
        fields.extend(f"collection_{f.name}" for f in self.model._meta.many_to_many)
        return fields

    def get_readonly_fields(self, request, obj=None):
        return self.get_fields(request, obj)


def register_records(module, definitions):
    """Explicit model registry; new models require a deliberate exposure review."""
    for name, options in definitions.items():
        model = getattr(module, name)
        attrs = {"__module__": module.__name__, **options}
        fields = {f.name: f for f in model._meta.fields}
        # IDs are always searchable, but never token/reference/proof fields.
        search = list(attrs.get("search_fields", ()))
        if "id" in fields:
            search.insert(0, "=id")
        attrs["search_fields"] = tuple(search)
        if "list_display" not in attrs:
            visible = [
                f.name
                for f in model._meta.fields
                if (
                    f.name not in HIDDEN_FIELDS
                    and not isinstance(f, (models.JSONField, models.TextField))
                )
            ]
            attrs["list_display"] = tuple(visible[:6])
        # Useful related labels instead of opaque "Model object (uuid)".
        for field in model._meta.fields:
            if not field.is_relation or field.name in HIDDEN_FIELDS:
                continue

            def related(self, obj, field=field):
                target = getattr(obj, field.name)
                if target is None:
                    return self.get_empty_value_display()
                label = next(
                    (
                        getattr(target, attr)
                        for attr in ("username", "name", "code")
                        if getattr(target, attr, None)
                    ),
                    str(target.pk),
                )
                return f"{label} · {target.pk}"

            # Plain labels don't leak permission-sensitive data via a cross-model link.
            related.short_description = field.verbose_name
            related.admin_order_field = field.name
            attrs[f"related_{field.name}"] = related
        for field in model._meta.many_to_many:

            def collection(self, obj, field=field):
                items = list(getattr(obj, field.name).all()[:101])
                labels = [
                    str(
                        next(
                            (
                                getattr(target, attr)
                                for attr in ("name", "code", "external_id")
                                if getattr(target, attr, None)
                            ),
                            target.pk,
                        )
                    )
                    + f" · {target.pk}"
                    for target in items[:100]
                ]
                return " | ".join(labels) + (" …" if len(items) > 100 else "") or "—"

            collection.short_description = field.verbose_name
            attrs[f"collection_{field.name}"] = collection
        attrs["list_display"] = tuple(
            f"related_{name}" if name in fields and fields[name].is_relation else name
            for name in attrs["list_display"]
        )
        admin.site.register(model, type(f"{name}Admin", (OperationalRecordAdmin,), attrs))
