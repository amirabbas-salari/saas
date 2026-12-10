from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Product
from apps.integrations.services import record_change
from apps.organizations.models import Membership, Organization
from apps.organizations.selectors import membership_for
from config.exceptions import DomainError

from .models import GovernanceEvent, OrganizationServiceManager, PlatformOwnership, ServiceManager


def require_platform_owner(actor, *, lock=False):
    qs = PlatformOwnership.objects.select_for_update() if lock else PlatformOwnership.objects
    ownership = qs.filter(pk=1, owner_id=actor.pk, owner__is_active=True).first()
    if ownership is None:
        raise PermissionDenied("Platform owner required; no staff/superuser bypass.")
    return ownership


def require_org_owner(actor, organization_id):
    membership = membership_for(user=actor, organization_id=organization_id)
    if membership.role != Membership.Role.OWNER:
        raise PermissionDenied("Organization owner required.")
    return membership


@sensitive_variables()
def check_password(actor, password):
    fresh = get_object_or_404(get_user_model(), pk=actor.pk, is_active=True)
    if not isinstance(password, str) or not fresh.check_password(password):
        raise PermissionDenied("Current password is required.")


@transaction.atomic
@sensitive_variables()
def transfer_platform(*, actor, user_id, current_password):
    ownership = require_platform_owner(actor, lock=True)
    check_password(actor, current_password)
    target = get_object_or_404(get_user_model(), pk=user_id, is_active=True)
    if target.pk == actor.pk:
        return
    ownership.owner = target
    ownership.save(update_fields=["owner"])
    # Remove old delegated global roles so the outgoing owner cannot retain implicit authority.
    ServiceManager.objects.filter(user=actor).delete()
    GovernanceEvent.objects.create(
        actor=actor, action="platform.ownership_transferred", target_id=target.pk
    )


@transaction.atomic
@sensitive_variables()
def transfer_organization(*, actor, organization_id, membership_id, current_password):
    org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
    current = require_org_owner(actor, org.pk)
    check_password(actor, current_password)
    target = get_object_or_404(
        Membership.objects.select_related("user"),
        pk=membership_id,
        organization=org,
        is_active=True,
        user__is_active=True,
    )
    if target.pk == current.pk:
        return
    if target.role == Membership.Role.OWNER:
        raise DomainError("already_owner", "Target is already an owner.")
    current.role, target.role = Membership.Role.MEMBER, Membership.Role.OWNER
    current.save(update_fields=["role"])
    target.save(update_fields=["role"])
    current.permission_overrides.all().delete()
    target.permission_overrides.all().delete()
    OrganizationServiceManager.objects.filter(membership=current).delete()
    record_change(
        organization=org,
        actor=actor,
        action="organization.ownership_transferred",
        target_id=target.pk,
        payload={"user_id": str(target.user_id)},
    )


@transaction.atomic
def set_service_manager(*, actor, product_id, user_id, enabled, organization_id=None):
    if type(enabled) is not bool:
        raise DomainError("invalid_manager", "enabled must be boolean.", 400)
    if organization_id is None:
        require_platform_owner(actor, lock=True)
        product = get_object_or_404(Product, pk=product_id)
        target = get_object_or_404(
            get_user_model(), pk=user_id, **({"is_active": True} if enabled else {})
        )
        qs = ServiceManager.objects.filter(product=product, user=target)
        if enabled:
            _, created = ServiceManager.objects.get_or_create(product=product, user=target)
            changed = created
        else:
            changed = qs.delete()[0] > 0
        if changed:
            GovernanceEvent.objects.create(
                actor=actor,
                product=product,
                target_id=target.pk,
                action="service.manager_assigned" if enabled else "service.manager_removed",
            )
    else:
        org = get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
        require_org_owner(actor, org.pk)
        product = get_object_or_404(Product, pk=product_id)
        target = get_object_or_404(
            Membership,
            organization=org,
            user_id=user_id,
            **({"is_active": True, "user__is_active": True} if enabled else {}),
        )
        qs = OrganizationServiceManager.objects.filter(product=product, membership=target)
        if enabled:
            _, created = OrganizationServiceManager.objects.get_or_create(
                product=product, membership=target
            )
            changed = created
        else:
            changed = qs.delete()[0] > 0
        if changed:
            record_change(
                organization=org,
                actor=actor,
                target_id=target.pk,
                action="service.manager_changed",
                payload={"product_id": str(product.pk), "enabled": enabled},
            )


def can_manage_service(*, actor, product_id, organization_id=None):
    if organization_id is None:
        if PlatformOwnership.objects.filter(pk=1, owner=actor, owner__is_active=True).exists():
            return
        if (
            actor.is_active
            and ServiceManager.objects.filter(
                product_id=product_id, user=actor, user__is_active=True
            ).exists()
        ):
            return
    else:
        member = membership_for(user=actor, organization_id=organization_id)
        if (
            member.role == Membership.Role.OWNER
            or OrganizationServiceManager.objects.filter(
                product_id=product_id, membership=member
            ).exists()
        ):
            return
    raise PermissionDenied("Manager authority for this service and scope required.")
