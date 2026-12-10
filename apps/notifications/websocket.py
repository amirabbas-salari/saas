"""Authenticated, read-only WebSocket invalidations from committed DB state.

No in-memory groups and no competing RabbitMQ consumer: every ASGI process sees the
same durable inbox. DB sampling is intentional (not per-event broker push); coalesces
changes and needs capacity testing. The HTTP API remains the source of truth.
"""

import asyncio
import json
from contextlib import suppress
from hashlib import sha256
from urllib.parse import urlsplit

from channels.auth import get_user
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.db.models import Count, Max, Q
from django.http.request import validate_host
from django.utils import timezone

from apps.organizations.models import Membership

from .models import Delivery, Preference


class SameOriginWebSocket:
    """Reject missing/cross Origin and invalid Host before reading the session cookie."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = scope.get("headers", [])
        hosts = [v.decode("latin1") for k, v in headers if k.lower() == b"host"]
        origins = [v.decode("latin1") for k, v in headers if k.lower() == b"origin"]
        valid = False
        if len(hosts) == len(origins) == 1:
            try:
                origin = urlsplit(origins[0])
                host = urlsplit("//" + hosts[0])
                valid = (
                    origin.scheme in {"http", "https"}
                    and (
                        settings.DEBUG
                        or origin.scheme == "https"
                        or settings.NOTIFICATION_WS_ALLOW_HTTP
                    )
                    and not origin.username
                    and not origin.password
                    and origin.path in {"", "/"}
                    and not origin.query
                    and not origin.fragment
                    and not host.username
                    and not host.password
                    and not host.path
                    and not host.query
                    and not host.fragment
                    and origin.hostname == host.hostname
                    and (origin.port or (443 if origin.scheme == "https" else 80))
                    == (host.port or (443 if origin.scheme == "https" else 80))
                    and validate_host(host.hostname or "", settings.ALLOWED_HOSTS)
                    and not scope.get("query_string")
                )
            except (ValueError, UnicodeError):
                pass
        if not valid:
            await send({"type": "websocket.close", "code": 4403})
            return
        await self.app(scope, receive, send)


@database_sync_to_async
def inbox_state(user_id, organization_id):
    if not Membership.objects.filter(
        organization_id=organization_id, user_id=user_id, is_active=True, user__is_active=True
    ).exists():
        return None
    data = Delivery.objects.filter(
        notification__organization_id=organization_id,
        notification__recipient_id=user_id,
        status="delivered",
        channel="in_app",
    ).aggregate(
        total=Count("id"),
        unread=Count("id", filter=Q(read_at=None)),
        last_created=Max("created_at"),
        last_read=Max("read_at"),
    )
    data["activity_enabled"] = (
        Preference.objects.filter(organization_id=organization_id, user_id=user_id)
        .values_list("activity_enabled", flat=True)
        .first()
    )
    # A preference absent and explicitly true have identical user-facing behavior.
    if data["activity_enabled"] is None:
        data["activity_enabled"] = True
    return sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.task = None
        self.organization_id = self.scope["url_route"]["kwargs"]["organization_id"]
        if not await self.refresh_authorization():
            await self.close(code=4403)
            return
        self.last_state = await inbox_state(self.scope["user"].pk, self.organization_id)
        if self.last_state is None:
            await self.close(code=4403)
            return
        await self.accept()
        await self.send_json(
            {"type": "notifications.resync", "organization_id": str(self.organization_id)}
        )
        self.task = asyncio.create_task(self.watch())

    async def refresh_authorization(self):
        session_key = self.scope["session"].session_key
        if not session_key:
            return False
        # A NEW session store prevents a long-lived connection caching logout/revocation.
        scope = {**self.scope, "session": SessionStore(session_key=session_key)}
        user = await get_user(scope)
        self.scope["user"] = user
        return user.is_authenticated and user.is_active

    async def watch(self):
        started = timezone.now()
        try:
            while True:
                await asyncio.sleep(max(0.1, settings.NOTIFICATION_WS_INTERVAL_SECONDS))
                if (
                    timezone.now() - started
                ).total_seconds() >= settings.NOTIFICATION_WS_MAX_SECONDS:
                    await self.close(code=4000)
                    return
                if not await self.refresh_authorization():
                    await self.close(code=4403)
                    return
                state = await inbox_state(self.scope["user"].pk, self.organization_id)
                if state is None:
                    await self.close(code=4403)
                    return
                if state != self.last_state:
                    self.last_state = state
                    await self.send_json(
                        {
                            "type": "notifications.changed",
                            "organization_id": str(self.organization_id),
                        }
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            # Fail closed; no backend/session/payload detail sent to the client.
            await self.close(code=1011)

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        # Read-only protocol: no arbitrary group subscription or mark-read messages.
        await self.close(code=4400)
        if self.task:
            self.task.cancel()

    async def disconnect(self, close_code):
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
