"""Short-lived single-use tickets, bound to the issuing DB session and exact origin."""

import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import (
    BACKEND_SESSION_KEY,
    HASH_SESSION_KEY,
    SESSION_KEY,
    get_user_model,
    load_backend,
)
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied

from apps.organizations.models import Membership
from apps.organizations.selectors import membership_for

from .models import WebSocketTicket
from .origins import websocket_origin

TICKET_PROTOCOL = "notifications.ticket.v1"


@sensitive_variables()
def session_user(session_key):
    # Read-only equivalent of Django session authentication: no flush/key rotation while
    # consuming a ticket, avoiding lock cycles with session->ticket cascade deletion.
    session = SessionStore(session_key=session_key)
    backend_name = session.get(BACKEND_SESSION_KEY)
    if backend_name not in settings.AUTHENTICATION_BACKENDS:
        return None
    try:
        user_id = get_user_model()._meta.pk.to_python(session.get(SESSION_KEY))
    except (DjangoValidationError, ValueError, TypeError):
        return None
    user = load_backend(backend_name).get_user(user_id)
    digest = session.get(HASH_SESSION_KEY, "")
    if user is None or not user.is_active or not digest:
        return None
    hashes = [user.get_session_auth_hash(), *user.get_session_auth_fallback_hash()]
    return user if any(constant_time_compare(digest, value) for value in hashes) else None


@sensitive_variables()
def _digest(secret):
    return salted_hmac("notifications.websocket-ticket", secret, algorithm="sha256").hexdigest()


@sensitive_variables()
def issue_ticket(*, request, organization_id):
    membership_for(user=request.user, organization_id=organization_id)
    key = request.session.session_key
    user = session_user(key) if key else None
    if user is None or user.pk != request.user.pk:
        raise PermissionDenied("An active database-backed browser session is required.")
    host = request.get_host()
    origin = websocket_origin(host, request.headers.get("Origin", f"{request.scheme}://{host}"))
    if origin is None or len(origin) > 300:
        raise PermissionDenied("A permitted same-origin WebSocket origin is required.")
    secret = secrets.token_urlsafe(32)
    expires_at = timezone.now() + timedelta(seconds=settings.NOTIFICATION_WS_TICKET_TTL_SECONDS)
    try:
        with transaction.atomic():
            WebSocketTicket.objects.create(
                digest=_digest(secret),
                user=user,
                organization_id=organization_id,
                session_id=key,
                origin=origin,
                expires_at=expires_at,
            )
    except IntegrityError:
        raise PermissionDenied("Session changed; sign in again before issuing a ticket.") from None
    return {
        "ticket": secret,
        "expires_in": settings.NOTIFICATION_WS_TICKET_TTL_SECONDS,
        "expires_at": expires_at,
        "subprotocol": TICKET_PROTOCOL,
        "websocket_path": f"/ws/v1/organizations/{organization_id}/notifications/",
    }


@transaction.atomic
@sensitive_variables()
def consume_ticket(*, secret, organization_id, origin):
    if not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
        raise PermissionDenied("Invalid WebSocket ticket.")
    digest = _digest(secret)
    # Conditional UPDATE is atomic across processes, including simultaneous replay attempts.
    now = timezone.now()
    changed = WebSocketTicket.objects.filter(
        digest=digest,
        organization_id=organization_id,
        origin=origin,
        consumed_at=None,
        expires_at__gt=now,
    ).update(consumed_at=now)
    if changed != 1:
        raise PermissionDenied("Invalid WebSocket ticket.")
    ticket = WebSocketTicket.objects.get(digest=digest)
    user = session_user(ticket.session_id)
    if (
        ticket.expires_at <= timezone.now()
        or user is None
        or user.pk != ticket.user_id
        or not Membership.objects.filter(
            organization_id=organization_id, user=user, is_active=True
        ).exists()
    ):
        raise PermissionDenied("Invalid WebSocket ticket.")
    return ticket.session_id, user.pk
