from config.admin import register_records

from . import models

register_records(
    models,
    {
        "Product": {"list_display": ("id", "code", "name"), "search_fields": ("code", "name")},
        "Feature": {
            "list_display": ("id", "product", "code", "name", "service_feature_id"),
            "list_filter": ("product",),
            "search_fields": ("code", "name", "service_feature_id"),
        },
        "CatalogChange": {"date_hierarchy": "created_at"},
    },
)
