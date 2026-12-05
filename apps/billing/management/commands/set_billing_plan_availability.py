from django.core.management.base import BaseCommand, CommandError

from apps.billing.services import set_offer_availability

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Enable/disable NEW orders for an immutable plan; existing orders remain payable."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--plan", required=True, type=uuid_argument)
        parser.add_argument("--available", required=True, choices=["true", "false"])

    def handle(self, *args, **options):
        try:
            offer = set_offer_availability(
                actor=operator(options["operator"]),
                offer_id=options["plan"],
                available=options["available"] == "true",
            )
        except Exception as exc:
            raise CommandError(f"Availability change refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Plan: {offer.pk}; available: {offer.is_available}.")
