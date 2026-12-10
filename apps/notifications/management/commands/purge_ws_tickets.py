from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from apps.notifications.models import WebSocketTicket


class Command(BaseCommand):
    help = (
        "Delete one bounded batch of expired or consumed WebSocket tickets; never prints secrets."
    )

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=1000)

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 10000:
            raise CommandError("limit must be 1..10000")
        ids = list(
            WebSocketTicket.objects.filter(
                Q(expires_at__lte=timezone.now()) | Q(consumed_at__isnull=False)
            )
            .order_by("expires_at", "id")
            .values_list("id", flat=True)[:limit]
        )
        count, _ = WebSocketTicket.objects.filter(pk__in=ids).delete()
        self.stdout.write(f"Deleted tickets: {count}")
