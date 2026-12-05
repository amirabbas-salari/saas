from django.core.management.base import BaseCommand, CommandError

from apps.usage.services import expire_reservations


class Command(BaseCommand):
    help = "Finalize a bounded batch of expired holds; availability does not depend on this job."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=500)

    def handle(self, *args, **options):
        try:
            count = expire_reservations(limit=options["limit"])
        except Exception as exc:
            raise CommandError(f"Expiration batch failed: {type(exc).__name__}.") from None
        self.stdout.write(f"Candidates processed: {count}.")
