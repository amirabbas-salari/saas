"""Portable Ed25519 manual-payment verifier for product backends.

Requires cryptography; no Django or platform ORM. Always supply locally trusted expected
bindings and verification keys obtained from your configured HTTPS platform endpoint.
A valid receipt is NOT a role grant or proof of current non-revocation.
"""

import base64
import json
from datetime import datetime, timezone
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN = b"saas.manual-payment.v1\x00"


class InvalidPaymentProof(ValueError):
    pass


def decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def parse_datetime(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def verify_payment_proof(proof, *, keys, issuer, product_id, organization_id, order_id, at=None):
    """Reference offline verifier. Expected bindings MUST come from trusted local purchase.

    Does not query DB/network or prove current non-revocation; reconcile status separately.
    Never create roles/permissions from a valid receipt.
    """
    try:
        if (
            not isinstance(proof, dict)
            or set(proof) != {"algorithm", "key_id", "claims", "signature"}
            or len(canonical(proof)) > 65536
        ):
            raise ValueError
        if proof["algorithm"] != "Ed25519":
            raise ValueError
        key = Ed25519PublicKey.from_public_bytes(decode(keys[proof["key_id"]]))
        signed = {k: v for k, v in proof.items() if k != "signature"}
        key.verify(decode(proof["signature"]), DOMAIN + canonical(signed))
        claims = proof["claims"]
        fields = {
            "schema_version",
            "kind",
            "issuer",
            "audience",
            "payment_id",
            "order_id",
            "product_id",
            "platform_organization_id",
            "service_organization_id",
            "offer_id",
            "amount_irr",
            "currency",
            "verified_at",
            "period_start",
            "period_end",
            "features",
            "base_revision",
        }
        if (
            set(claims) != fields
            or type(claims["schema_version"]) is not int
            or claims["schema_version"] != 1
            or claims["kind"] != "manual_payment_authorization"
        ):
            raise ValueError
        if (
            claims["issuer"],
            claims["product_id"],
            claims["platform_organization_id"],
            claims["order_id"],
            claims["audience"],
            claims["currency"],
        ) != (
            issuer,
            str(product_id),
            str(organization_id),
            str(order_id),
            "product:" + str(product_id),
            "IRR",
        ):
            raise ValueError
        for field in (
            "payment_id",
            "order_id",
            "product_id",
            "platform_organization_id",
            "offer_id",
        ):
            UUID(claims[field])
        if (
            type(claims["amount_irr"]) is not int
            or not 1 <= claims["amount_irr"] <= 9223372036854775807
        ):
            raise ValueError
        start, end, verified = [
            parse_datetime(claims[k]) for k in ("period_start", "period_end", "verified_at")
        ]
        now = at or datetime.now(timezone.utc)
        if (
            any(t is None or t.utcoffset() is None for t in (start, end, verified, now))
            or start >= end
            or verified > now
            or end <= now
        ):
            raise ValueError
        if type(claims["base_revision"]) is not int or claims["base_revision"] < 0:
            raise ValueError
        if not isinstance(claims["features"], list) or not claims["features"]:
            raise ValueError
        seen = set()
        for feature in claims["features"]:
            if (
                set(feature) != {"platform_feature_id", "service_feature_id", "licensed_user_limit"}
                or type(feature["licensed_user_limit"]) is not int
                or not 1 <= feature["licensed_user_limit"] <= 2147483647
            ):
                raise ValueError
            UUID(feature["platform_feature_id"])
            if (
                not isinstance(feature["service_feature_id"], str)
                or not feature["service_feature_id"]
                or feature["service_feature_id"] in seen
            ):
                raise ValueError
            seen.add(feature["service_feature_id"])
        if (
            not isinstance(claims["service_organization_id"], str)
            or not claims["service_organization_id"]
        ):
            raise ValueError
        return claims
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        InvalidSignature,
        RecursionError,
    ):
        raise InvalidPaymentProof("Invalid or mismatched payment authorization.") from None
