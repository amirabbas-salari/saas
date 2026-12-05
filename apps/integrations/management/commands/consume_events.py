import asyncio

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils.module_loading import import_string

from apps.integrations.rabbitmq import RabbitConfig, consume
from apps.integrations.services import validate_consumer_name


class Command(BaseCommand):
    help = "Consume a complete organization event stream with a configured real DB handler."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process at most one delivery.")

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("Ordered consumers require PostgreSQL.")
        try:
            if not settings.INTEGRATIONS_EVENT_HANDLER:
                raise ValueError("No handler configured.")
            handler = import_string(settings.INTEGRATIONS_EVENT_HANDLER)
            if not callable(handler) or asyncio.iscoroutinefunction(handler):
                raise ValueError("A synchronous transactional DB handler is required.")
            validate_consumer_name(settings.INTEGRATIONS_CONSUMER)
            asyncio.run(
                consume(
                    RabbitConfig.load(),
                    consumer=settings.INTEGRATIONS_CONSUMER,
                    handler=handler,
                    once=options["once"],
                )
            )
        except KeyboardInterrupt:
            return
        except Exception as exc:
            raise CommandError(
                f"Consumer stopped: {type(exc).__name__}; check handler/broker configuration."
            ) from None
