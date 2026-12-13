from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def payment_proof_configuration(app_configs, **kwargs):
    from .payment_proofs import public_keys, signing_key

    try:
        signing_key()
        public_keys()
        if (
            not isinstance(settings.BILLING_RECEIPT_ISSUER, str)
            or not settings.BILLING_RECEIPT_ISSUER.strip()
        ):
            raise ValueError
    except Exception:
        return [
            Error(
                "Configure external Ed25519 signing key, unique key ID, issuer and rotation "
                "public keys before connected payments.",
                id="billing.E001",
            )
        ]
    return []
