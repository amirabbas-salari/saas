from django.core.management.base import BaseCommand, CommandError

from apps.integrations.services import replay_failed_event

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Centrally requeue ONE failed unpublished outbox event, preserving its identity."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--event-id", required=True, type=uuid_argument)

    def handle(self, *args, **options):
        try:
            event = replay_failed_event(
                actor=operator(options["operator"]), event_id=options["event_id"]
            )
        except Exception as exc:
            raise CommandError(f"Replay refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Scheduled unchanged event: {event.pk}.")
