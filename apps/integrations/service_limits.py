"""DB-shared fixed-window budgets for authenticated integration traffic."""

import hashlib
import math

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.accounts.models import LoginBucket


def charge_service_request(credential_id, *, provisioning=False):
    window, limit = (3600, 120) if provisioning else (300, 600)
    now = timezone.now()
    start = int(now.timestamp()) // window * window
    key = hashlib.sha256(f"service:{credential_id}:{provisioning}:{start}".encode()).hexdigest()
    with transaction.atomic():
        LoginBucket.objects.get_or_create(key=key, defaults={"window_started_at": now})
        bucket = LoginBucket.objects.select_for_update().get(pk=key)
        exhausted = bucket.failures >= limit
        if not exhausted:
            bucket.failures += 1
            bucket.save(update_fields=["failures"])
    if exhausted:
        raise Throttled(wait=max(1, math.ceil(start + window - now.timestamp())))
