from config.admin import register_records

from . import models

register_records(
    models,
    {
        "DemoDataset": {
            "list_display": ("id", "namespace", "schema_version", "created_by", "created_at"),
            "search_fields": ("namespace",),
        },
        "PlatformOwnership": {},
        "ServiceManager": {},
        "OrganizationServiceManager": {},
        "GovernanceEvent": {
            "search_fields": ("action", "=target_id"),
            "date_hierarchy": "created_at",
        },
    },
)
