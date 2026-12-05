from django.core.management.base import BaseCommand, CommandError

from apps.usage.services import allocate_credits

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Allocate nonmonetary product credits using a globally unique non-sensitive reference."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", type=uuid_argument, required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--amount", type=int, required=True)
        parser.add_argument("--reference", required=True)

    def handle(self, *args, **options):
        try:
            entry = allocate_credits(
                actor=operator(options["operator"]),
                organization_id=options["organization"],
                product_id=options["product"],
                amount=options["amount"],
                reference=options["reference"],
            )
        except Exception as exc:
            raise CommandError(f"Allocation refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Allocation entry: {entry.pk}; credits: {entry.delta}.")
