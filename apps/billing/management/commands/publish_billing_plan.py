from django.core.management.base import BaseCommand, CommandError

from apps.billing.services import publish_offer

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Publish an immutable monthly IRR product plan; price is approved final payable amount."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--code", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--amount-irr", type=int, required=True)
        parser.add_argument("--seat-limit", type=int, required=True)
        parser.add_argument("--feature", type=uuid_argument, action="append", required=True)

    def handle(self, *args, **options):
        try:
            offer = publish_offer(
                actor=operator(options["operator"]),
                product_id=options["product"],
                code=options["code"],
                name=options["name"],
                amount_irr=options["amount_irr"],
                seat_limit=options["seat_limit"],
                feature_ids=options["feature"],
            )
        except Exception as exc:
            raise CommandError(f"Plan publication refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Plan: {offer.pk}; IRR {offer.amount_irr} per calendar month.")
