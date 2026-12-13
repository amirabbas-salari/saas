from config.admin import register_records

from . import models

register_records(
    models,
    {
        "Notification": {
            "list_display": ("id", "organization", "recipient", "category", "title", "created_at"),
            "list_filter": ("category",),
            "search_fields": ("title", "recipient__username", "organization__name"),
            "date_hierarchy": "created_at",
        },
        "Delivery": {
            "list_display": ("id", "notification", "status", "delivered_at", "read_at"),
            "list_filter": ("status", "read_at"),
        },
        "Preference": {"list_filter": ("activity_enabled",)},
        "OfficialNotice": {
            "list_display": ("id", "organization", "sender", "title", "audience", "created_at"),
            "search_fields": ("title", "organization__name"),
            "date_hierarchy": "created_at",
        },
        "NotificationDispatch": {
            "list_display": (
                "id",
                "sender",
                "organization",
                "product",
                "category",
                "title",
                "created_at",
            ),
            "list_filter": ("category",),
            "search_fields": ("title",),
        },
    },
)
