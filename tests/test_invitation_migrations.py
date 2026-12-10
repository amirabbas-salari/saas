"""Upgrade legacy invitations in an isolated SQLite database, not the runner's DB."""

import os
import subprocess
import sys
from pathlib import Path


def test_legacy_user_bound_invitation_is_preserved(tmp_path):
    script = """
import sys
import django
from django.conf import settings
django.setup()
settings.DATABASES["default"]["NAME"] = sys.argv[1]
from datetime import timedelta
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
before = [("organizations", "0005_remove_membershippermission_known_platform_permission_and_more")]
executor = MigrationExecutor(connection)
executor.migrate(before)
apps = executor.loader.project_state(before).apps
user = apps.get_model("accounts", "User").objects.create(username="legacy")
org = apps.get_model("organizations", "Organization").objects.create(name="Existing")
invitation = apps.get_model("organizations", "Invitation").objects.create(
    organization=org, invited_user=user, token_digest="d"*64,
    expires_at=timezone.now()+timedelta(days=7))
executor = MigrationExecutor(connection)
executor.migrate(executor.loader.graph.leaf_nodes())
apps = executor.loader.project_state().apps
updated = apps.get_model("organizations", "Invitation").objects.get(pk=invitation.pk)
assert updated.invited_user_id == user.pk and updated.kind == "user"
assert updated.invited_email == "" and updated.token_digest == "d"*64
assert updated.accepted_at is None and updated.revoked_at is None
assert not apps.get_model("organizations", "InvitationMail").objects.exists()
assert not apps.get_model("organizations", "VerifiedInvitationEmail").objects.exists()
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
