import os
import subprocess
import sys
from pathlib import Path


def test_existing_notifications_preferences_and_permission_overrides_survive_upgrade(tmp_path):
    script = """
import sys
import django
from django.conf import settings

django.setup()
settings.DATABASES["default"]["NAME"] = sys.argv[1]
from uuid import uuid4
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

before = [
    ("notifications", "0002_notification_notification_recipient_inbox"),
    ("organizations", "0006_invitation_onboarding"),
]
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
user = apps.get_model("accounts", "User").objects.create(username="legacy")
org = apps.get_model("organizations", "Organization").objects.create(name="Existing")
member = apps.get_model("organizations", "Membership").objects.create(
    organization=org, user=user, role="admin"
)
apps.get_model("organizations", "MembershipPermission").objects.create(
    membership=member, code="audit.view", is_allowed=False
)
Notification = apps.get_model("notifications", "Notification")
first = Notification.objects.create(
    organization=org,
    recipient=user,
    idempotency_key=uuid4(),
    source="legacy",
    category="administrative",
    title="Private",
    body="Private body",
)
second = Notification.objects.create(
    organization=org,
    recipient=user,
    idempotency_key=uuid4(),
    source="legacy",
    category="activity",
    title="Optional",
    body="Private body",
)
now = timezone.now()
delivery = apps.get_model("notifications", "Delivery").objects.create(
    notification=first, status="delivered", delivered_at=now, read_at=now
)
suppressed = apps.get_model("notifications", "Delivery").objects.create(
    notification=second, status="suppressed"
)
apps.get_model("notifications", "Preference").objects.create(
    organization=org, user=user, activity_enabled=False
)
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
apps = executor.loader.project_state().apps
assert apps.get_model("notifications", "Notification").objects.get(pk=first.pk).notice_id is None
assert (
    apps.get_model("notifications", "Notification").objects.get(pk=first.pk).category
    == "administrative"
)
assert apps.get_model("notifications", "Delivery").objects.get(pk=delivery.pk).read_at == now
assert (
    apps.get_model("notifications", "Delivery").objects.get(pk=suppressed.pk).status == "suppressed"
)
assert apps.get_model("notifications", "Preference").objects.get().activity_enabled is False
assert not apps.get_model("notifications", "OfficialNotice").objects.exists()
Override = apps.get_model("organizations", "MembershipPermission")
assert Override.objects.get(code="audit.view").is_allowed is False
Override.objects.create(membership_id=member.pk, code="notices.send", is_allowed=True)
Override.objects.create(membership_id=member.pk, code="notifications.send", is_allowed=False)
old_notification = apps.get_model("notifications", "Notification").objects.get(pk=first.pk)
assert old_notification.product_id is None and old_notification.dispatch_id is None
assert not apps.get_model("controlplane", "PlatformOwnership").objects.exists()
assert not apps.get_model("notifications", "WebSocketTicket").objects.exists()
# With no official publications, rollback removes only unrepresentable new overrides.
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
assert (
    not apps.get_model("organizations", "MembershipPermission")
    .objects.filter(code="notices.send")
    .exists()
)
assert (
    apps.get_model("organizations", "MembershipPermission")
    .objects.get(code="audit.view")
    .is_allowed
    is False
)
assert apps.get_model("notifications", "Delivery").objects.get(pk=delivery.pk).read_at == now
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "upgrade.sqlite3")],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        env=os.environ | {"DJANGO_SETTINGS_MODULE": "config.settings.test", "TEST_POSTGRES": "0"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
