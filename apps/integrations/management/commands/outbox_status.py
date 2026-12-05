import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Min, Q
from django.utils import timezone

from apps.integrations.models import OutboxEvent


class Command(BaseCommand):
    help = (
        "Print aggregate outbox counts/oldest due age as JSON, never message bodies or credentials."
    )

    def handle(self, *args, **options):
        now = timezone.now()
        pending = Q(published_at=None, failed_at=None)
        try:
            status = OutboxEvent.objects.aggregate(
                pending=Count("id", filter=pending),
                failed=Count("id", filter=Q(failed_at__isnull=False, published_at=None)),
                published=Count("id", filter=Q(published_at__isnull=False)),
                oldest_due=Min("available_at", filter=pending & Q(available_at__lte=now)),
            )
        except Exception as exc:
            raise CommandError(f"Outbox status unavailable: {type(exc).__name__}.") from None
        oldest = status.pop("oldest_due")
        status["oldest_due_age_seconds"] = (
            max(0, int((now - oldest).total_seconds())) if oldest else None
        )
        self.stdout.write(json.dumps(status))
