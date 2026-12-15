"""Explicit financial delegation; all approval paths share the same settlement claim."""

from uuid import UUID

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied

from apps.integrations.models import OrganizationServiceIdentity, UserServiceIdentity
from apps.integrations.service_credentials import authorized_service_organization
from apps.organizations.models import Membership, Organization
from config.exceptions import DomainError

from .models import (
    ManualPayment,
    Order,
    PaymentAuthorization,
    PaymentVerificationSubmission,
    PaymentVerifierGrant,
    PaymentVerifierGrantEvent,
)
from .payment_services import _verify_payment, claim_reference
from .services import _reference, require_operator


@transaction.atomic
def set_payment_verifier(*, actor, organization_id, product_id, service_user_id, enabled):
    require_operator(actor)
    if not actor.has_perm("billing.delegate_payment_verification"):
        raise PermissionDenied("Financial delegation permission required.")
    if type(enabled) is not bool:
        raise DomainError("invalid_verifier", "enabled must be boolean.", 400)
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    mapping = get_object_or_404(
        OrganizationServiceIdentity, organization=org, product_id=product_id
    )
    user = get_object_or_404(
        UserServiceIdentity, product_id=product_id, external_id=service_user_id
    )
    if enabled and (
        not user.user.is_active
        or not Membership.objects.filter(
            organization=org, user_id=user.user_id, is_active=True
        ).exists()
    ):
        raise DomainError("inactive_verifier", "Approver must be an active mapped member.")
    grant = PaymentVerifierGrant.objects.filter(mapping=mapping, service_user=user).first()
    if grant is not None and grant.is_active == enabled:
        return grant
    if grant is None:
        grant = PaymentVerifierGrant.objects.create(
            mapping=mapping,
            service_user=user,
            is_active=enabled,
            granted_by=actor,
        )
    else:
        grant.is_active, grant.granted_by = enabled, actor
        grant.save(update_fields=["is_active", "granted_by", "updated_at"])
    PaymentVerifierGrantEvent.objects.create(grant=grant, actor=actor, enabled=enabled)
    return grant


@sensitive_variables()
def verify_delegated_payment(
    *,
    credential_id,
    organization_id,
    order_id,
    service_user_id,
    verification_id,
    settlement_reference,
    amount_irr,
    currency,
    bank_verified,
):
    # Credential -> organization lock order matches the rest of the service boundary.
    with authorized_service_organization(
        credential_id=credential_id, organization_id=organization_id, scope="billing.verify_payment"
    ) as (credential, mapping):
        org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
        if (
            not isinstance(verification_id, UUID)
            or type(bank_verified) is not bool
            or not bank_verified
            or not _reference(settlement_reference)
            or type(amount_irr) is not int
            or currency != "IRR"
        ):
            raise DomainError("invalid_billing_input", "Invalid verified settlement input.", 400)
        grant = (
            PaymentVerifierGrant.objects.select_related("service_user__user")
            .filter(
                mapping=mapping,
                service_user__product_id=credential.product_id,
                service_user__external_id=service_user_id,
                service_user__user__is_active=True,
                is_active=True,
            )
            .first()
        )
        if (
            grant is None
            or not Membership.objects.filter(
                organization=org, user_id=grant.service_user.user_id, is_active=True
            ).exists()
        ):
            raise PermissionDenied("Explicit active financial approver grant required.")
        order = get_object_or_404(
            Order.objects.select_related("offer"),
            pk=order_id,
            organization=org,
            offer__product_id=credential.product_id,
        )
        if amount_irr != order.amount_irr:
            raise DomainError("payment_mismatch", "Amount must match the IRR order exactly.")
        previous = (
            PaymentVerificationSubmission.objects.select_related("verifier")
            .filter(
                product_id=credential.product_id,
                verification_id=verification_id,
            )
            .first()
        )
        if previous and (
            previous.order_id != order.pk
            or previous.verifier.service_user_id != grant.service_user_id
        ):
            raise DomainError("verification_key_conflict", "Verification key has another request.")
        if (
            ManualPayment.objects.filter(order=order).exists()
            and not PaymentAuthorization.objects.filter(order=order).exists()
        ):
            # A matching historic payment is already final; never fabricate a detached proof.
            claim_reference(order=order, reference=settlement_reference)
        else:
            _verify_payment(
                actor=grant.service_user.user,
                organization_id=org.pk,
                order_id=order.pk,
                amount_irr=amount_irr,
                currency=currency,
                settlement_reference=settlement_reference,
                source_credential=credential,
                source_service_user_id=service_user_id,
            )
        if previous is None:
            try:
                with transaction.atomic():
                    PaymentVerificationSubmission.objects.create(
                        product_id=credential.product_id,
                        verification_id=verification_id,
                        order=order,
                        credential=credential,
                        verifier=grant,
                    )
            except IntegrityError:
                # Different organizations can race on the global product request key.
                raise DomainError(
                    "verification_key_conflict", "Verification key has another request."
                ) from None
        return order
