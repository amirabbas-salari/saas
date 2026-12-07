"""Authoritative local mapping only; no invented remote accounts or email matching."""

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import SecurityEvent, User
from apps.catalog.models import Product
from apps.organizations.models import Organization
from config.exceptions import DomainError

from .models import OrganizationServiceIdentity, UserServiceIdentity
from .services import record_change


def require_identity_operator(actor):
    if not (
        actor.is_authenticated
        and actor.is_active
        and actor.is_staff
        and actor.has_perm("integrations.manage_service_identities")
    ):
        raise PermissionDenied("Central service identity management permission required.")


def _external_id(value):
    # Opaque case-sensitive ID, never a URL, secret, email or normalized username.
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 160
        or any(not (c.isascii() and (c.isalnum() or c in "-_.:")) for c in value)
    ):
        raise DomainError(
            "invalid_service_identity", "Opaque ASCII service identifier required.", 400
        )


def _bind(model, *, product, central_field, central, external_id, actor):
    existing = model.objects.filter(product=product, **{central_field: central}).first()
    if existing:
        if existing.external_id != external_id:
            raise DomainError("service_identity_conflict", "Central identity is already bound.")
        return existing
    try:
        with transaction.atomic():
            return model.objects.create(
                product=product, **{central_field: central}, external_id=external_id, bound_by=actor
            )
    except IntegrityError:
        # Different central identities may compete for one remote ID under different locks.
        if model.objects.filter(product=product, external_id=external_id).exists():
            raise DomainError(
                "service_identity_conflict", "Remote identity is already bound."
            ) from None
        raise


@transaction.atomic
def bind_user_identity(*, actor, user_id, product_id, external_id):
    require_identity_operator(actor)
    _external_id(external_id)
    user = get_object_or_404(User.objects.select_for_update(), pk=user_id, is_active=True)
    product = get_object_or_404(Product, pk=product_id)
    existed = UserServiceIdentity.objects.filter(user=user, product=product).exists()
    link = _bind(
        UserServiceIdentity,
        product=product,
        central_field="user",
        central=user,
        external_id=external_id,
        actor=actor,
    )
    if not existed:
        SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.SERVICE_LINKED)
    return link


@transaction.atomic
def bind_organization_identity(*, actor, organization_id, product_id, external_id):
    require_identity_operator(actor)
    _external_id(external_id)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    product = get_object_or_404(Product, pk=product_id)
    existed = OrganizationServiceIdentity.objects.filter(organization=org, product=product).exists()
    link = _bind(
        OrganizationServiceIdentity,
        product=product,
        central_field="organization",
        central=org,
        external_id=external_id,
        actor=actor,
    )
    if not existed:
        record_change(
            organization=org,
            actor=actor,
            action="service_identity.organization_bound",
            target_id=link.pk,
        )
    return link
