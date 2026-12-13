from config.admin import register_records
from config.admin_filters import SubscriptionWindowFilter

from . import models

register_records(
    models,
    {
        "FeatureGrant": {
            "list_display": (
                "id",
                "organization",
                "feature",
                "seat_limit",
                "starts_at",
                "ends_at",
                "revoked_at",
            ),
            "list_filter": ("revoked_at", "feature__product", SubscriptionWindowFilter),
            "search_fields": ("organization__name", "feature__code"),
        },
        "SeatAssignment": {},
    },
)
