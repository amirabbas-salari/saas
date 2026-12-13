from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.integrations.models import MemberSnapshot


class Command(BaseCommand):
    help = "Delete a bounded batch of expired member snapshots."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=1000)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 5000:
            raise CommandError("limit must be 1..5000")
        ids = list(
            MemberSnapshot.objects.filter(expires_at__lte=timezone.now())
            .order_by("expires_at")
            .values_list("pk", flat=True)[: options["limit"]]
        )
        deleted, _ = MemberSnapshot.objects.filter(pk__in=ids).delete()
        self.stdout.write(f"Deleted snapshots: {deleted}.")
