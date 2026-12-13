from config.admin import register_records

from . import models

register_records(
    models,
    {
        "Wallet": {
            "list_display": ("id", "organization", "product", "balance", "sequence"),
            "list_filter": ("product",),
            "search_fields": ("organization__name",),
        },
        "Reservation": {
            "list_display": ("id", "wallet", "amount", "status", "consumed_amount", "expires_at"),
            "list_filter": ("status",),
            "date_hierarchy": "created_at",
        },
        "LedgerEntry": {
            "list_display": (
                "id",
                "wallet",
                "kind",
                "delta",
                "balance_after",
                "sequence",
                "created_at",
            ),
            "list_filter": ("kind",),
            "date_hierarchy": "created_at",
        },
    },
)
