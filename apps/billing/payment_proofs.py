"""Versioned detached Ed25519 evidence. No keys are generated at import or migration."""

import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings

from config.exceptions import DomainError

DOMAIN = b"saas.manual-payment.v1\x00"


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode()


def signing_key():
    try:
        path = settings.BILLING_RECEIPT_PRIVATE_KEY_FILE
        kid = settings.BILLING_RECEIPT_KEY_ID
        if (
            not path
            or not kid
            or len(kid) > 80
            or not all(c.isascii() and (c.isalnum() or c in "-_.") for c in kid)
        ):
            raise ValueError
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError
        return kid, key
    except (OSError, ValueError, TypeError, AttributeError):
        raise DomainError(
            "payment_signing_unavailable", "Configure a valid external Ed25519 signing key.", 503
        ) from None


def public_keys():
    # Keep retired PUBLIC keys while receipts signed by them may still be used.
    keys = dict(settings.BILLING_RECEIPT_PUBLIC_KEYS)
    if settings.BILLING_RECEIPT_PRIVATE_KEY_FILE:
        kid, key = signing_key()
        current = encode(
            key.public_key().public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw
            )
        )
        if kid in keys and keys[kid] != current:
            raise DomainError(
                "payment_signing_unavailable", "Signing key ID conflicts with public key.", 503
            )
        keys[kid] = current
    return keys


def sign_payment(claims):
    kid, key = signing_key()
    public_keys()  # Refuse a conflicting key-ID configuration before durable verification.
    proof = {"algorithm": "Ed25519", "key_id": kid, "claims": claims}
    if len(canonical(proof)) > 64000:
        raise DomainError("payment_proof_too_large", "Payment proof exceeds safe wire size.", 400)
    return {**proof, "signature": encode(key.sign(DOMAIN + canonical(proof)))}


def verify_payment_proof(proof, **kwargs):
    """Django-facing error adapter around the portable reference verifier."""
    from integration_contracts.payment_proof import InvalidPaymentProof
    from integration_contracts.payment_proof import verify_payment_proof as verify

    try:
        return verify(proof, **kwargs)
    except InvalidPaymentProof:
        raise DomainError(
            "invalid_payment_proof", "Invalid or mismatched payment authorization.", 400
        ) from None
