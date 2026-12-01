from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import Feature, Product
from apps.entitlements.services import provision_grant
from apps.organizations.models import Membership
from apps.organizations.services import create_organization


@pytest.fixture
def owner(db):
    return get_user_model().objects.create_user(username="owner", password="test-password-123")


@pytest.fixture
def member(db):
    return get_user_model().objects.create_user(username="member", password="test-password-123")


@pytest.fixture
def outsider(db):
    return get_user_model().objects.create_user(username="outsider", password="test-password-123")


@pytest.fixture
def platform_operator(db):
    return get_user_model().objects.create_superuser(username="platform-operator", password=None)


@pytest.fixture
def org(owner, platform_operator):
    return create_organization(actor=platform_operator, owner=owner, name="First Organization")


@pytest.fixture
def membership(org, member):
    return Membership.objects.create(organization=org, user=member)


@pytest.fixture
def feature(db):
    product = Product.objects.create(code="hiflow", name="HiFlow")
    return Feature.objects.create(product=product, code="projects", name="Projects")


@pytest.fixture
def grant(org, feature):
    now = timezone.now()
    return provision_grant(
        organization_id=org.id,
        feature=feature,
        reference="manual:test",
        seat_limit=1,
        starts_at=now - timedelta(seconds=1),
        ends_at=now + timedelta(days=30),
    )


@pytest.fixture
def client(owner):
    client = APIClient()
    client.force_authenticate(owner)
    return client
