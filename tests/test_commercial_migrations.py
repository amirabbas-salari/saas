"""Exercise an actual pre-boundary database, isolated from the test runner's DB."""

import os
import subprocess
import sys
from pathlib import Path


def test_upgrade_preserves_legacy_history_without_fabricating_remote_identity(tmp_path):
    script = r"""
import django
from django.conf import settings

django.setup()
settings.DATABASES["default"]["NAME"] = __import__("sys").argv[1]
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from datetime import timedelta

before = [
    ("catalog", "0002_alter_product_options_catalogchange"),
    ("organizations", "0004_organizationcreation"),
    ("entitlements", "0002_alter_featuregrant_options"),
    ("integrations", "0003_organizationserviceidentity_userserviceidentity"),
]
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
user = apps.get_model("accounts", "User").objects.create(username="legacy")
org = apps.get_model("organizations", "Organization").objects.create(name="Existing")
member = apps.get_model("organizations", "Membership").objects.create(
    organization=org, user=user, role="owner"
)
Override = apps.get_model("organizations", "MembershipPermission")
Override.objects.create(membership=member, code="seats.view", is_allowed=False)
Override.objects.create(membership=member, code="seats.manage", is_allowed=True)
product = apps.get_model("catalog", "Product").objects.create(code="hiflow", name="HiFlow")
feature = apps.get_model("catalog", "Feature").objects.create(
    product=product, code="tasks", name="Tasks"
)
now = timezone.now()
grant = apps.get_model("entitlements", "FeatureGrant").objects.create(
    organization=org,
    feature=feature,
    provision_reference="legacy",
    seat_limit=2,
    starts_at=now,
    ends_at=now + timedelta(days=30),
)
seat = apps.get_model("entitlements", "SeatAssignment").objects.create(grant=grant, user=user)
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
apps = executor.loader.project_state().apps
assert apps.get_model("catalog", "Feature").objects.get(pk=feature.pk).service_feature_id is None
assert apps.get_model("entitlements", "SeatAssignment").objects.get(pk=seat.pk).user_id == user.pk
assert apps.get_model("entitlements", "FeatureGrant").objects.get(pk=grant.pk).seat_limit == 2
Override = apps.get_model("organizations", "MembershipPermission")
assert not Override.objects.filter(code="seats.view").exists()
assert Override.objects.get(code="entitlements.view").is_allowed is False
assert Override.objects.get(code="seats.manage").is_allowed is True
state = apps.get_model("integrations", "ProductEntitlementSync").objects.get()
assert state.organization_id == org.pk and state.product_id == product.pk
assert (state.revision, state.applied_revision, state.exported_revision) == (1, 0, 0)
assert not apps.get_model("integrations", "OrganizationServiceIdentity").objects.exists()
assert not apps.get_model("integrations", "UserServiceIdentity").objects.exists()
# Reversible permission rename must not violate the old check constraint.
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
assert (
    apps.get_model("organizations", "MembershipPermission")
    .objects.get(code="seats.view")
    .is_allowed
    is False
)
assert apps.get_model("entitlements", "SeatAssignment").objects.filter(pk=seat.pk).exists()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "upgrade.sqlite3")],
        cwd=Path(__file__).resolve().parents[1],
        env=os.environ | {"DJANGO_SETTINGS_MODULE": "config.settings.test", "TEST_POSTGRES": "0"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
