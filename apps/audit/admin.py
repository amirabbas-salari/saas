from config.admin import register_records

from . import models

register_records(
    models,
    {
        "AuditEntry": {
            "list_display": ("id", "organization", "actor", "action", "target_id", "created_at"),
            "search_fields": ("organization__name", "actor__username", "action", "=target_id"),
            "date_hierarchy": "created_at",
        }
    },
)
