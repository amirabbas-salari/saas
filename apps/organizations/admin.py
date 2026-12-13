from config.admin import register_records

from . import models

register_records(
    models,
    {
        "Organization": {
            "list_display": ("id", "name", "version", "created_at"),
            "search_fields": ("name",),
            "date_hierarchy": "created_at",
        },
        "Membership": {
            "list_display": ("id", "organization", "user", "role", "is_active"),
            "list_filter": ("role", "is_active"),
            "search_fields": ("organization__name", "user__username"),
        },
        "MembershipPermission": {"list_filter": ("code", "is_allowed")},
        "Invitation": {
            "list_display": (
                "id",
                "organization",
                "invited_user",
                "kind",
                "created_at",
                "expires_at",
                "accepted_at",
                "revoked_at",
            ),
            "list_filter": ("kind", "accepted_at", "revoked_at"),
            "search_fields": ("organization__name", "invited_user__username", "invited_email"),
        },
        "InvitationMail": {"list_filter": ("status",)},
        "OrganizationCreation": {},
        "VerifiedInvitationEmail": {"search_fields": ("email", "user__username")},
    },
)
