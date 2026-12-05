import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection

from apps.integrations.rabbitmq import RabbitConfig, publish_envelope
from apps.integrations.services import deliver_one


class Command(BaseCommand):
    help = "Publish due outbox events to RabbitMQ with confirms. Requires PostgreSQL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once", action="store_true", help="Attempt at most one bounded batch."
        )
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--poll-interval", type=float, default=1)

    def handle(self, *args, **options):
        if not 1 <= options["batch_size"] <= 1000 or not 0.1 <= options["poll_interval"] <= 30:
            raise CommandError("Invalid batch/poll limits.")
        if connection.vendor != "postgresql":
            raise CommandError("Outbox publisher requires PostgreSQL.")
        try:
            RabbitConfig.load()  # Fail configuration before consuming retry budgets.
            while True:
                close_old_connections()
                count = 0
                for _ in range(options["batch_size"]):
                    if not deliver_one(publish_envelope):
                        break
                    count += 1
                if options["once"]:
                    self.stdout.write(f"Attempted events: {count} (not necessarily published).")
                    return
                time.sleep(options["poll_interval"])
        except KeyboardInterrupt:
            return
        except Exception as exc:
            raise CommandError(f"Publisher stopped: {type(exc).__name__}.") from None
