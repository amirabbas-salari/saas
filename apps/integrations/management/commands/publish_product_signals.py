from django.core.management.base import BaseCommand, CommandError

from apps.integrations.product_signals import deliver_product_signal


class Command(BaseCommand):
    help = "Publish a bounded batch of scoped product invalidations. Schedule repeatedly."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("limit must be 1..1000")
        try:
            processed = 0
            while processed < options["limit"] and deliver_product_signal():
                processed += 1
        except Exception as exc:
            raise CommandError(f"Signal worker stopped: {type(exc).__name__}.") from None
        self.stdout.write(f"Processed signals: {processed}.")
