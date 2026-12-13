"""Trusted product federation: new principals only, never fuzzy matching existing accounts."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import SecurityEvent
from apps.catalog.models import Product
from apps.organizations.models import Membership, Organization
from config.exceptions import DomainError

from .identities import _external_id
from .models import (
    FederatedOrganization,
    MemberSnapshot,
    OrganizationServiceIdentity,
    UserServiceIdentity,
)
from .services import record_change


@transaction.atomic
def provision_user(*, credential, service_user_id):
    _external_id(service_user_id)
    Product.objects.select_for_update().get(pk=credential.product_id)
    existing = (
        UserServiceIdentity.objects.select_related("user")
        .filter(product_id=credential.product_id, external_id=service_user_id)
        .first()
    )
    if existing:
        if not existing.user.is_active:
            raise DomainError("inactive_user", "Central account is inactive.")
        return existing
    user = get_user_model()(username="federated_" + uuid4().hex)
    user.set_unusable_password()
    user.save(force_insert=True)
    link = UserServiceIdentity.objects.create(
        user=user,
        product_id=credential.product_id,
        external_id=service_user_id,
        bound_by=credential.created_by,
    )
    SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.SERVICE_LINKED)
    return link


@transaction.atomic
def provision_organization(*, credential, service_organization_id, owner_service_user_id, name):
    _external_id(service_organization_id)
    _external_id(owner_service_user_id)
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 160
        or any(ord(c) < 32 for c in name)
    ):
        raise DomainError("invalid_name", "A valid organization name is required.", 400)
    Product.objects.select_for_update().get(pk=credential.product_id)
    existing = OrganizationServiceIdentity.objects.filter(
        product_id=credential.product_id, external_id=service_organization_id
    ).first()
    if existing:
        receipt = FederatedOrganization.objects.filter(mapping=existing).first()
        if receipt is None or (receipt.owner_service_user_id, receipt.original_name) != (
            owner_service_user_id,
            name.strip(),
        ):
            raise DomainError(
                "service_identity_conflict", "Existing organization cannot be claimed or changed."
            )
        # A new credential requires explicit operator authorization; replay cannot enlarge access.
        if not credential.organization_mappings.filter(pk=existing.pk).exists():
            raise DomainError(
                "organization_authorization_required",
                "Operator must allowlist this existing organization.",
                403,
            )
        return existing
    if credential.organization_mappings.count() >= 100:
        raise DomainError(
            "organization_limit_reached",
            "Rotate/partition the credential before creating more organizations.",
        )
    owner = get_object_or_404(
        UserServiceIdentity.objects.select_related("user"),
        product_id=credential.product_id,
        external_id=owner_service_user_id,
        user__is_active=True,
    )
    org = Organization.objects.create(name=name.strip())
    Membership.objects.create(organization=org, user=owner.user, role="owner")
    mapping = OrganizationServiceIdentity.objects.create(
        organization=org,
        product_id=credential.product_id,
        external_id=service_organization_id,
        bound_by=credential.created_by,
    )
    FederatedOrganization.objects.create(
        mapping=mapping,
        credential=credential,
        owner_service_user_id=owner_service_user_id,
        original_name=name.strip(),
    )
    credential.organization_mappings.add(mapping)
    record_change(organization=org, actor=None, action="organization.created", target_id=org.pk)
    record_change(
        organization=org,
        actor=None,
        action="service_identity.organization_bound",
        target_id=mapping.pk,
    )
    return mapping


@transaction.atomic
def provision_member(*, credential, mapping, service_user_id):
    _external_id(service_user_id)
    org = Organization.objects.select_for_update().get(pk=mapping.organization_id)
    user = get_object_or_404(
        UserServiceIdentity.objects.select_related("user"),
        product_id=credential.product_id,
        external_id=service_user_id,
        user__is_active=True,
    ).user
    membership = Membership.objects.filter(organization=org, user=user).first()
    if membership:
        if not membership.is_active:
            raise DomainError("invitation_required", "Inactive membership requires an invitation.")
        return membership
    membership = Membership.objects.create(organization=org, user=user, role="member")
    record_change(
        organization=org,
        actor=None,
        action="membership.changed",
        target_id=membership.pk,
        payload={"user_id": str(user.pk), "role": "member", "is_active": True},
    )
    return membership


@transaction.atomic
def capture_members(*, credential, mapping):
    org = Organization.objects.select_for_update().get(pk=mapping.organization_id)
    remote_id = UserServiceIdentity.objects.filter(
        product_id=credential.product_id, user_id=OuterRef("user_id")
    ).values("external_id")[:1]
    # One SQL statement captures account state, membership state and mappings consistently.
    rows = list(
        Membership.objects.filter(organization=org)
        .annotate(service_user_id=Subquery(remote_id))
        .order_by("pk")
        .values("id", "user_id", "is_active", "user__is_active", "service_user_id")[:5001]
    )
    if len(rows) > 5000:
        raise DomainError(
            "snapshot_too_large", "More than 5000 members requires a larger export workflow."
        )
    members = [
        {
            "membership_id": str(r["id"]),
            "platform_user_id": str(r["user_id"]),
            "service_user_id": r["service_user_id"],
            "is_active": r["is_active"] and r["user__is_active"],
        }
        for r in rows
    ]
    digest = hashlib.sha256(
        json.dumps(members, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return MemberSnapshot.objects.create(
        mapping=mapping,
        version=org.version,
        rows=members,
        digest=digest,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
