from config.admin import register_records
from config.admin_filters import SyncStatusFilter

from . import models

register_records(
    models,
    {
        "OutboxEvent": {
            "list_display": (
                "id",
                "organization",
                "aggregate_version",
                "event_type",
                "published_at",
                "failed_at",
                "attempts",
            ),
            "list_filter": ("published_at", "failed_at", "event_type"),
            "search_fields": ("organization__name", "event_type"),
            "date_hierarchy": "occurred_at",
        },
        "InboxReceipt": {"search_fields": ("consumer", "=event_id")},
        "ConsumerCheckpoint": {"search_fields": ("consumer", "=organization_id")},
        "OutboxReplay": {},
        "DeadLetterReplay": {},
        "UserServiceIdentity": {
            "list_filter": ("product",),
            "search_fields": ("user__username", "external_id"),
        },
        "OrganizationServiceIdentity": {
            "list_filter": ("product",),
            "search_fields": ("organization__name", "external_id"),
        },
        "ProductEntitlementSync": {
            "list_display": (
                "id",
                "organization",
                "product",
                "revision",
                "exported_revision",
                "applied_revision",
                "acknowledged_at",
            ),
            "list_filter": ("product", SyncStatusFilter),
            "search_fields": ("organization__name",),
        },
        "ServiceCredential": {
            "list_display": (
                "id",
                "product",
                "created_by",
                "created_at",
                "expires_at",
                "revoked_at",
            ),
            "list_filter": ("product", "revoked_at"),
        },
        "ServiceCredentialAudit": {"list_filter": ("action",)},
        "FederatedOrganization": {},
        "MemberSnapshot": {
            "list_display": ("id", "mapping", "version", "created_at", "expires_at")
        },
        "ProductSignal": {
            "list_display": (
                "id",
                "mapping",
                "organization_version",
                "published_at",
                "failed_at",
                "attempts",
            ),
            "list_filter": ("failed_at", "published_at"),
        },
        "ProductSignalReplay": {},
    },
)
