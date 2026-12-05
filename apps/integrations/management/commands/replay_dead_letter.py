import asyncio

from django.core.management.base import BaseCommand, CommandError

from apps.integrations.rabbitmq import RabbitConfig, replay_dead_letter
from apps.integrations.services import require_replay_operator

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Replay the DLQ HEAD only if it matches --event-id and validates, with central history."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--event-id", required=True, type=uuid_argument)

    def handle(self, *args, **options):
        try:
            actor = operator(options["operator"])
            require_replay_operator(actor)  # Before opening any broker connection.
            asyncio.run(
                replay_dead_letter(RabbitConfig.load(), actor=actor, event_id=options["event_id"])
            )
        except Exception as exc:
            raise CommandError(f"Dead-letter replay refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Replayed unchanged event: {options['event_id']}.")
