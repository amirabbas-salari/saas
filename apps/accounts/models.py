import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.crypto import salted_hmac


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_version = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta:
        permissions = [
            ("provision_organization", "Can provision organizations with an initial owner")
        ]

    def _get_session_auth_hash(self, secret=None):
        # Django also calls this with SECRET_KEY_FALLBACKS during key rotation.
        return salted_hmac(
            "accounts.User.session_auth_hash",
            f"{self.password}:{self.session_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()


class LoginBucket(models.Model):
    """Shared fixed-window limits. Keys are HMAC digests, never raw usernames/IPs."""

    key = models.CharField(max_length=64, primary_key=True)
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField(db_index=True)


class SecurityEvent(models.Model):
    class Kind(models.TextChoices):
        SERVICE_LINKED = "service_linked", "Service identity linked"
        REGISTERED = "registered", "Registered"
        LOGIN = "login", "Login"
        LOGOUT = "logout", "Logout"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        SESSIONS_REVOKED = "sessions_revoked", "All sessions revoked"
        PROFILE_UPDATED = "profile_updated", "Profile updated"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=32, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "-created_at"], name="account_security_events_idx")]
