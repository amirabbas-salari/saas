from getpass import getpass

from django.core.management.base import BaseCommand, CommandError
from django.views.decorators.debug import sensitive_variables

from apps.billing.services import confirm_manual_payment, require_operator

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Confirm a verified manual settlement; reference is prompted, never a CLI argument."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", type=uuid_argument, required=True)
        parser.add_argument("--order", type=uuid_argument, required=True)
        parser.add_argument("--amount-irr", type=int, required=True)
        parser.add_argument("--currency", choices=["IRR"], required=True)

    @sensitive_variables("reference")
    def handle(self, *args, **options):
        try:
            actor = operator(options["operator"])
            require_operator(actor)
            reference = getpass("Verified settlement reference (not a card/account number): ")
            order = confirm_manual_payment(
                actor=actor,
                organization_id=options["organization"],
                order_id=options["order"],
                amount_irr=options["amount_irr"],
                currency=options["currency"],
                settlement_reference=reference,
            )
        except Exception as exc:
            raise CommandError(f"Confirmation refused: {type(exc).__name__}.") from None
        self.stdout.write(
            f"Paid order: {order.pk}; period: {order.period_start.isoformat()} "
            f"to {order.period_end.isoformat()}."
        )
