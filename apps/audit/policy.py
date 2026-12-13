"""Explicit, version-controlled metadata allowlists. No free-text request bodies."""

from uuid import UUID

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.organizations.policy import ALL_PERMISSIONS, ROLE_PERMISSIONS


def _uuid(value):
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _role(value):
    return isinstance(value, str) and value in ROLE_PERMISSIONS


def _boolean(value):
    return type(value) is bool


def _overrides(value):
    return (
        isinstance(value, dict)
        and not value.keys() - ALL_PERMISSIONS
        and all(type(item) is bool for item in value.values())
    )


def _capacity(value):
    return type(value) is int and 1 <= value <= 2147483647


def _timestamp(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = parse_datetime(value)
    except (ValueError, OverflowError):
        return False
    return parsed is not None and timezone.is_aware(parsed)


# Add a new action here with its small, typed metadata contract before adding its writer.
# Fields are optional for compatibility with historic events that recorded less metadata.
METADATA_FIELDS = {
    "organization.ownership_transferred": {"user_id": _uuid},
    "service.manager_changed": {"product_id": _uuid, "enabled": _boolean},
    "commercial.entitlements_changed": {
        "product_id": _uuid,
        "revision": lambda value: type(value) is int and 1 <= value <= 9223372036854775807,
    },
    "service_identity.organization_bound": {},
    "notification.created": {},
    "notification.batch_sent": {
        "recipient_count": lambda value: type(value) is int and 1 <= value <= 500
    },
    "notice.sent": {"recipient_count": lambda value: type(value) is int and 1 <= value <= 500},
    "notification.read": {},
    "notification.preference_changed": {},
    "usage.allocation": {"product_id": _uuid},
    "usage.reservation": {"product_id": _uuid},
    "usage.consumption": {"product_id": _uuid},
    "usage.release": {"product_id": _uuid},
    "usage.expiration": {"product_id": _uuid},
    "billing.payment_verified": {"product_id": _uuid},
    "billing.order_created": {},
    "billing.order_cancelled": {},
    "billing.payment_confirmed": {},
    "entitlement.extended": {"starts_at": _timestamp, "ends_at": _timestamp},
    "organization.created": {},
    "membership.changed": {"user_id": _uuid, "role": _role, "is_active": _boolean},
    "membership.access_changed": {"user_id": _uuid, "role": _role, "overrides": _overrides},
    "invitation.created": {"user_id": _uuid},
    "invitation.revoked": {},
    "invitation.accepted": {"user_id": _uuid, "membership_id": _uuid},
    "entitlement.provisioned": {
        "feature_id": _uuid,
        "seat_limit": _capacity,
        "starts_at": _timestamp,
        "ends_at": _timestamp,
    },
    "entitlement.revoked": {},
    "seat.assigned": {"grant_id": _uuid, "user_id": _uuid},
    "seat.released": {"grant_id": _uuid, "user_id": _uuid},
}


def validated_metadata(*, action, payload):
    """Fail closed on developer misuse, before audit OR outbox can persist sensitive data."""
    fields = METADATA_FIELDS.get(action) if isinstance(action, str) else None
    if fields is None or not isinstance(payload, dict) or payload.keys() - fields.keys():
        raise ValueError("Unregistered audit action or unsupported metadata fields.")
    if any(not fields[key](value) for key, value in payload.items()):
        raise ValueError("Invalid audit metadata value.")
    # Copy nested overrides too: caller mutations must not change the validated snapshot.
    return {
        key: dict(value) if isinstance(value, dict) else value for key, value in payload.items()
    }


def public_metadata(*, action, payload):
    """Defense in depth for historic/direct-ORM rows; unknown actions expose no metadata.

    This is not a DB cleanup and does not rewrite historical events. Invalid/unknown values
    are omitted rather than trusting arbitrary nested JSON in read responses.
    """
    if not isinstance(payload, dict):
        return {}
    fields = METADATA_FIELDS.get(action, {})
    return {
        key: dict(value) if isinstance(value, dict) else value
        for key, value in payload.items()
        if key in fields and fields[key](value)
    }
