from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.integrations.models import ProductSignal
from apps.integrations.services import require_replay_operator

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Replay a failed scoped invalidation without changing its ID/version/body."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--event", type=uuid_argument, required=True)

    def handle(self, *args, **options):
        try:
            actor = operator(options["operator"])
            require_replay_operator(actor)
            with transaction.atomic():
                row = get_object_or_404(
                    ProductSignal.objects.select_for_update(),
                    pk=options["event"],
                    failed_at__isnull=False,
                    published_at=None,
                )
                # Explicit immutable replay history separate from credentials.
                from apps.integrations.models import ProductSignalReplay

                ProductSignalReplay.objects.create(
                    signal=row, actor=actor, previous_attempts=row.attempts
                )
                row.attempts = 0
                row.failed_at = None
                row.available_at = timezone.now()
                row.last_error = ""
                row.save(update_fields=["attempts", "failed_at", "available_at", "last_error"])
        except Exception as exc:
            raise CommandError(f"Signal replay refused: {type(exc).__name__}.") from None
        self.stdout.write("Replay scheduled.")
