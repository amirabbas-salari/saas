import os

from config.environment import load_environment

load_environment()
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

from django.core.asgi import get_asgi_application  # noqa: E402

http_application = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from django.urls import path  # noqa: E402

from apps.notifications.websocket import NotificationConsumer, SameOriginWebSocket  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": http_application,
        "websocket": SameOriginWebSocket(
            AuthMiddlewareStack(
                URLRouter(
                    [
                        path(
                            "ws/v1/organizations/<uuid:organization_id>/notifications/",
                            NotificationConsumer.as_asgi(),
                        ),
                    ]
                )
            )
        ),
    }
)
