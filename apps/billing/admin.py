from config.admin import register_records
from config.admin_filters import SubscriptionWindowFilter

from . import models

register_records(
    models,
    {
        "PaymentVerifierGrant": {"list_filter": ("is_active",)},
        "PaymentVerifierGrantEvent": {},
        "PaymentVerificationSubmission": {"search_fields": ("=verification_id",)},
        "Offer": {
            "list_display": (
                "id",
                "code",
                "name",
                "product",
                "amount_irr",
                "seat_limit",
                "is_available",
            ),
            "list_filter": ("is_available", "product"),
            "search_fields": ("code", "name"),
        },
        "OfferFeature": {},
        "Order": {
            "list_display": ("id", "organization", "offer", "amount_irr", "status", "created_at"),
            "list_filter": ("status", "offer__product"),
            "search_fields": ("organization__name", "created_by__username", "offer__code"),
            "date_hierarchy": "created_at",
        },
        "Subscription": {
            "list_display": ("id", "organization", "product", "offer", "starts_at", "ends_at"),
            "list_filter": ("product", SubscriptionWindowFilter),
            "search_fields": ("organization__name", "offer__code"),
        },
        "SubscriptionGrant": {},
        "ManualPayment": {"date_hierarchy": "confirmed_at"},
        "OfferPublication": {},
        "SettlementClaim": {},
        "PaymentAuthorization": {
            "list_display": (
                "id",
                "order",
                "source_service_user_id",
                "verified_at",
                "applied_at",
                "applied_revision",
                "attempts",
                "last_error",
            ),
            "list_filter": ("applied_at",),
            "date_hierarchy": "verified_at",
        },
    },
)
