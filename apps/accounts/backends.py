import math
from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables

from .models import LoginBucket


def _key(value):
    return salted_hmac("accounts.login_limit", value, algorithm="sha256").hexdigest()


def _client_address(request):
    # Never trust arbitrary X-Forwarded-For from a browser. See docs/accounts.md.
    raw = request.META.get("REMOTE_ADDR", "") if request is not None else ""
    try:
        return str(ip_address(raw))
    except ValueError:
        return "unknown"


def _locked_bucket(key, now, window):
    bucket, _ = LoginBucket.objects.select_for_update().get_or_create(
        key=key, defaults={"window_started_at": now}
    )
    if now >= bucket.window_started_at + window:
        bucket.failures = 0
        bucket.window_started_at = now
        bucket.save(update_fields=["failures", "window_started_at"])
    return bucket


class RateLimitedModelBackend(ModelBackend):
    """Covers all Django authenticate() callers, including admin and api-auth forms.

    PostgreSQL serializes attempts per IP, then username/IP pair, across processes.
    Keep this as the ONLY password backend: a fallback ModelBackend bypasses the limit.
    """

    @sensitive_variables()
    def authenticate(self, request, username=None, password=None, **kwargs):
        if request is not None:
            request.account_login_retry_after = None
        username = username if username is not None else kwargs.get(get_user_model().USERNAME_FIELD)
        if username is None or password is None:
            return None
        window = timedelta(seconds=settings.ACCOUNTS_LOGIN_WINDOW_SECONDS)
        address = _client_address(request)
        # NFKC matches Django's username normalization. Case-folding is deliberately
        # stricter for limiting only; authentication remains case-sensitive.
        normalized = get_user_model().normalize_username(username).casefold()
        with transaction.atomic():
            now = timezone.now()
            ip_bucket = _locked_bucket(_key(f"ip:{address}"), now, window)
            if self._blocked(request, ip_bucket, settings.ACCOUNTS_LOGIN_IP_LIMIT, now, window):
                return None
            pair = _locked_bucket(_key(f"pair:{address}:{normalized}"), now, window)
            if self._blocked(request, pair, settings.ACCOUNTS_LOGIN_PAIR_LIMIT, now, window):
                return None
            # ModelBackend equalizes unknown-user password hashing and rejects inactive users.
            user = super().authenticate(request, username=username, password=password, **kwargs)
            if user is None:
                for bucket in (ip_bucket, pair):
                    bucket.failures += 1
                    bucket.save(update_fields=["failures"])
            else:
                # Successful auth never clears IP failures for other username guesses.
                pair.failures = 0
                pair.save(update_fields=["failures"])
            return user

    @staticmethod
    def _blocked(request, bucket, limit, now, window):
        if bucket.failures < limit:
            return False
        if request is not None:
            request.account_login_retry_after = max(
                1, math.ceil((bucket.window_started_at + window - now).total_seconds())
            )
        return True
