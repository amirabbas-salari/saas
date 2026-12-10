"""Authenticated, read-only WebSocket invalidations from committed DB state.

No in-memory groups and no competing RabbitMQ consumer: every ASGI process sees the
same durable inbox. DB sampling is intentional (not per-event broker push); coalesces
changes and needs capacity testing. The HTTP API remains the source of truth.
"""

import asyncio
import json
from contextlib import suppress
from hashlib import sha256

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.organizations.models import Membership

from .models import Delivery, Preference
from .origins import websocket_origin
from .tickets import TICKET_PROTOCOL, consume_ticket, session_user


class SameOriginWebSocket:
    """Reject missing/cross Origin and invalid Host before reading the session cookie."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = scope.get("headers", [])
        hosts = [v.decode("latin1") for k, v in headers if k.lower() == b"host"]
        origins = [v.decode("latin1") for k, v in headers if k.lower() == b"origin"]
        origin = websocket_origin(hosts[0], origins[0]) if len(hosts) == len(origins) == 1 else None
        if origin is None or scope.get("query_string"):
            await send({"type": "websocket.close", "code": 4403})
            return
        scope = {**scope, "notification_origin": origin}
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
        self.auth_task = None
        self.authenticated = False
        self.closing = False
        self.bound_user_id = None
        self.organization_id = self.scope["url_route"]["kwargs"]["organization_id"]
        protocols = self.scope.get("subprotocols", [])
        self.ticket_mode = protocols == [TICKET_PROTOCOL]
        if protocols and not self.ticket_mode:
            await self.close(code=4400)
            return
        if self.ticket_mode:
            self.session_key = None
            self.auth_deadline = (
                asyncio.get_running_loop().time() + settings.NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS
            )
            await self.accept(subprotocol=TICKET_PROTOCOL)
            self.auth_task = asyncio.create_task(self.wait_for_auth())
            return
        self.session_key = self.scope["session"].session_key
        if not await self.prepare_state():
            await self.close(code=4403)
            return
        await self.accept()
        await self.start_watching()

    async def wait_for_auth(self):
        await asyncio.sleep(max(0, self.auth_deadline - asyncio.get_running_loop().time()))
        if not self.authenticated:
            self.closing = True
            await self.close(code=4408)

    async def prepare_state(self):
        if not await self.refresh_authorization():
            return False
        self.last_state = await inbox_state(self.scope["user"].pk, self.organization_id)
        return self.last_state is not None

    async def start_watching(self):
        self.authenticated = True
        if self.auth_task:
            self.auth_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.auth_task
            self.auth_task = None
        await self.send_json(
            {"type": "notifications.resync", "organization_id": str(self.organization_id)}
        )
        self.task = asyncio.create_task(self.watch())

    async def refresh_authorization(self):
        if not self.session_key:
            return False
        user = await database_sync_to_async(session_user)(self.session_key)
        if user is None or (self.bound_user_id is not None and user.pk != self.bound_user_id):
            return False
        self.bound_user_id = user.pk
        self.scope["user"] = user
        return True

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
        if self.closing:
            return
        if self.ticket_mode and not self.authenticated:
            if text_data is None or len(text_data.encode("utf-8")) > 1024:
                self.closing = True
                await self.close(code=1009 if text_data else 4400)
                return
            try:
                data = json.loads(text_data)
                if (
                    not isinstance(data, dict)
                    or set(data) != {"type", "ticket"}
                    or data["type"] != "authenticate"
                ):
                    raise ValueError()
            except (ValueError, TypeError):
                self.closing = True
                await self.close(code=4400)
                return
            try:
                from rest_framework.exceptions import PermissionDenied

                self.session_key, self.bound_user_id = await database_sync_to_async(consume_ticket)(
                    secret=data["ticket"],
                    organization_id=self.organization_id,
                    origin=self.scope["notification_origin"],
                )
                if self.closing or asyncio.get_running_loop().time() >= self.auth_deadline:
                    return
                if not await self.prepare_state():
                    raise PermissionDenied()
                if self.closing or asyncio.get_running_loop().time() >= self.auth_deadline:
                    return
            except PermissionDenied:
                self.closing = True
                await self.close(code=4403)
                return
            except Exception:
                self.closing = True
                await self.close(code=1011)
                return
            await self.start_watching()
            return
        # Once authenticated, no mutations/subscription messages are accepted.
        self.closing = True
        await self.close(code=4400)
        if self.task:
            self.task.cancel()

    async def disconnect(self, close_code):
        self.closing = True
        for task in [self.auth_task, self.task]:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
