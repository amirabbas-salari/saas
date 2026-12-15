"""Product-scoped server credentials. No user impersonation, provisioning or login."""

import hashlib
import hmac
import secrets
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.catalog.models import Product
from config.exceptions import DomainError

from .models import OrganizationServiceIdentity, ServiceCredential, ServiceCredentialAudit

SCOPES = frozenset(
    {
        "identities.read",
        "entitlements.read",
        "entitlements.ack",
        "provisioning.write",
        "memberships.read",
        "billing.read",
        "billing.write",
        "billing.verify_payment",
        "usage.write",
    }
)
MAX_ORGANIZATIONS = 100


def require_credential_operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("integrations.manage_service_credentials")
    ):
        raise PermissionDenied("Central service credential management permission required.")


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def credential_active(credential):
    return credential.revoked_at is None and credential.expires_at > timezone.now()


@sensitive_variables()
@transaction.atomic
def issue_service_credential(*, actor, product_id, organization_ids, scopes, ttl_hours=24):
    require_credential_operator(actor)
    if (
        type(ttl_hours) is not int
        or not 1 <= ttl_hours <= 720
        or not isinstance(scopes, (list, tuple))
        or not scopes
        or any(not isinstance(scope, str) or scope not in SCOPES for scope in scopes)
        or len(set(scopes)) != len(scopes)
        or not isinstance(organization_ids, (list, tuple))
        or not 0 <= len(organization_ids) <= MAX_ORGANIZATIONS
        or (not organization_ids and "provisioning.write" not in scopes)
        or any(not isinstance(value, UUID) for value in organization_ids)
        or len(set(organization_ids)) != len(organization_ids)
    ):
        raise DomainError("invalid_service_credential", "Invalid scope, organizations or TTL.", 400)
    if "billing.verify_payment" in scopes:
        from apps.billing.services import require_operator

        require_operator(actor)
        if not organization_ids:
            raise DomainError(
                "financial_organization_required",
                "Financial credentials require explicitly allowed organizations.",
                400,
            )
    product = get_object_or_404(Product, pk=product_id)
    mappings = list(
        OrganizationServiceIdentity.objects.filter(
            product=product, organization_id__in=organization_ids
        ).order_by("organization_id")
    )
    if len(mappings) != len(organization_ids):
        raise DomainError(
            "service_mapping_required", "Every organization needs a verified mapping."
        )
    credential = ServiceCredential(
        product=product,
        created_by=actor,
        scopes=sorted(scopes),
        expires_at=timezone.now() + timedelta(hours=ttl_hours),
    )
    # UUID is a public selector; only the 256-bit random secret grants access.
    token = f"svc1.{credential.pk}.{secrets.token_hex(32)}"
    credential.token_digest = token_digest(token)
    credential.save(force_insert=True)
    credential.organization_mappings.set(mappings)
    ServiceCredentialAudit.objects.create(
        credential=credential,
        actor=actor,
        action="issued",
        metadata={
            "scopes": credential.scopes,
            "organization_ids": [str(mapping.organization_id) for mapping in mappings],
            "expires_at": credential.expires_at.isoformat(),
        },
    )
    return credential, token  # Only the issuing caller receives the raw secret, once.


@transaction.atomic
def revoke_service_credential(*, actor, credential_id):
    require_credential_operator(actor)
    credential = get_object_or_404(ServiceCredential.objects.select_for_update(), pk=credential_id)
    if credential.revoked_at is None:
        credential.revoked_at = timezone.now()
        credential.save(update_fields=["revoked_at"])
        ServiceCredentialAudit.objects.create(
            credential=credential, actor=actor, action="revoked", metadata={}
        )
    return credential


@sensitive_variables()
def authenticate_service_token(token):
    try:
        prefix, selector, secret = token.split(".")
        if (
            prefix != "svc1"
            or len(secret) != 64
            or any(c not in "0123456789abcdef" for c in secret)
        ):
            raise ValueError
        selector = UUID(selector)
        digest = token_digest(token)
    except (ValueError, TypeError, AttributeError, UnicodeError):
        raise AuthenticationFailed("Invalid service credential.") from None
    credential = ServiceCredential.objects.filter(pk=selector).first()
    # Constant-time digest comparison; the selector is deliberately public.
    matches = hmac.compare_digest(credential.token_digest if credential else "0" * 64, digest)
    if not matches or credential is None or not credential_active(credential):
        raise AuthenticationFailed("Invalid service credential.")
    return credential


@contextmanager
def authorized_service_organization(*, credential_id, organization_id, scope):
    """Recheck under a lock: revoke and an in-flight operation serialize on credential.

    Credential FIRST, then Organization in downstream services. No network I/O here.
    Organization bindings and scopes are fixed at issuance; rotate rather than edit.
    """
    with transaction.atomic():
        credential = get_object_or_404(
            ServiceCredential.objects.select_for_update(), pk=credential_id
        )
        if not credential_active(credential):
            raise AuthenticationFailed("Invalid service credential.")
        if scope not in credential.scopes:
            raise PermissionDenied("Service scope required.")
        mapping = get_object_or_404(
            credential.organization_mappings.select_related("organization"),
            organization_id=organization_id,
            product_id=credential.product_id,
        )
        yield credential, mapping


@contextmanager
def authorized_service(*, credential_id, scope):
    with transaction.atomic():
        credential = get_object_or_404(
            ServiceCredential.objects.select_for_update(), pk=credential_id
        )
        if not credential_active(credential):
            raise AuthenticationFailed("Invalid service credential.")
        if scope not in credential.scopes:
            raise PermissionDenied("Service scope required.")
        yield credential
