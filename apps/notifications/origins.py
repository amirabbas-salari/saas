"""Shared, exact same-origin policy for HTTP ticket issuance and WebSocket handshakes."""

from urllib.parse import urlsplit

from django.conf import settings
from django.http.request import validate_host


def websocket_origin(host_header, origin_header):
    try:
        origin = urlsplit(origin_header)
        host = urlsplit("//" + host_header)
        if not (
            origin.scheme in {"http", "https"}
            and (settings.DEBUG or origin.scheme == "https" or settings.NOTIFICATION_WS_ALLOW_HTTP)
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
        ):
            return None
        hostname = f"[{origin.hostname}]" if ":" in origin.hostname else origin.hostname
        port = origin.port or (443 if origin.scheme == "https" else 80)
        suffix = "" if port == (443 if origin.scheme == "https" else 80) else f":{port}"
        return f"{origin.scheme}://{hostname}{suffix}"
    except (ValueError, TypeError, UnicodeError):
        return None
