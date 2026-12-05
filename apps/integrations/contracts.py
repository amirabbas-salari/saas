"""Strict v1 event wire contract. Broker peers are trusted service identities, not browsers."""

import hashlib
import json
from datetime import timezone as datetime_timezone
from uuid import UUID

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.audit.policy import validated_metadata

MAX_EVENT_BYTES = 65536
ENVELOPE_KEYS = {
    "event_id",
    "type",
    "schema_version",
    "organization_id",
    "aggregate_version",
    "occurred_at",
    "payload",
}


class InvalidEnvelope(ValueError):
    pass


class EventConflict(ValueError):
    pass


class SequenceGap(RuntimeError):
    pass


def _uuid(value):
    if not isinstance(value, str):
        raise InvalidEnvelope("UUID strings required.")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise InvalidEnvelope("Invalid UUID.") from exc


def validate_envelope(value):
    try:
        if not isinstance(value, dict) or value.keys() != ENVELOPE_KEYS:
            raise InvalidEnvelope("Unexpected envelope fields.")
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise InvalidEnvelope("Unsupported schema version.")
        if (
            type(value["aggregate_version"]) is not int
            or not 1 <= value["aggregate_version"] <= 9223372036854775807
        ):
            raise InvalidEnvelope("Invalid aggregate version.")
        at = parse_datetime(value["occurred_at"]) if isinstance(value["occurred_at"], str) else None
        if at is None or timezone.is_naive(at):
            raise InvalidEnvelope("Timezone-aware occurrence time required.")
        payload = value["payload"]
        if not isinstance(payload, dict) or "target_id" not in payload:
            raise InvalidEnvelope("Target required.")
        target = _uuid(payload["target_id"])
        metadata = validated_metadata(
            action=value["type"],
            payload={key: item for key, item in payload.items() if key != "target_id"},
        )
        normalized = {
            **value,
            "event_id": _uuid(value["event_id"]),
            "organization_id": _uuid(value["organization_id"]),
            "occurred_at": at.astimezone(datetime_timezone.utc).isoformat(),
            "payload": {"target_id": target, **metadata},
        }
        if len(canonical_bytes(normalized)) > MAX_EVENT_BYTES:
            raise InvalidEnvelope("Envelope too large.")
        return normalized
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise InvalidEnvelope("Invalid v1 event envelope.") from exc


def canonical_bytes(envelope):
    return json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def envelope_digest(envelope):
    return hashlib.sha256(canonical_bytes(envelope)).hexdigest()


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidEnvelope("Duplicate JSON keys.")
        result[key] = value
    return result


def decode_envelope(body):
    if not isinstance(body, bytes) or len(body) > MAX_EVENT_BYTES:
        raise InvalidEnvelope("Invalid message size/type.")
    try:
        value = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InvalidEnvelope("Invalid event JSON.") from exc
    return validate_envelope(value)
