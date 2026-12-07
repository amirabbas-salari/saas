"""Committed DB attempt budget: invalid input must not roll it back. Not a CAPTCHA."""

import math
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import Throttled

from .backends import _client_address, _key, _locked_bucket


def charge_attempt(*, request, operation):
    if operation not in {"registration", "organization"}:
        raise ValueError("Unknown onboarding operation")
    limit = (
        settings.ACCOUNTS_REGISTRATION_IP_LIMIT
        if operation == "registration"
        else settings.ACCOUNTS_ORGANIZATION_USER_LIMIT
    )
    if type(limit) is not int or limit < 1:
        raise ValueError("Invalid onboarding limit")
    identity = _client_address(request) if operation == "registration" else str(request.user.pk)
    window = timedelta(seconds=settings.ACCOUNTS_ONBOARDING_WINDOW_SECONDS)
    # Caller must run outside its business transaction; failed validation still costs an attempt.
    with transaction.atomic():
        now = timezone.now()
        bucket = _locked_bucket(_key(f"onboarding:{operation}:{identity}"), now, window)
        if bucket.failures >= limit:
            raise Throttled(
                wait=max(1, math.ceil((bucket.window_started_at + window - now).total_seconds()))
            )
        bucket.failures += 1
        bucket.save(update_fields=["failures"])
