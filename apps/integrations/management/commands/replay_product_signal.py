from django.core.management.base import BaseCommand, CommandError

from apps.integrations.product_signals import replay_failed_signal

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Replay a failed scoped invalidation without changing its ID/version/body."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--event", type=uuid_argument, required=True)

    def handle(self, *args, **options):
        try:
            replay_failed_signal(actor=operator(options["operator"]), event_id=options["event"])
        except Exception as exc:
            raise CommandError(f"Signal replay refused: {type(exc).__name__}.") from None
        self.stdout.write("Replay scheduled.")
