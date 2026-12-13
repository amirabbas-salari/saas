from getpass import getpass

from django.core.management.base import BaseCommand, CommandError
from django.views.decorators.debug import sensitive_variables

from apps.billing.payment_services import verify_manual_payment

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = (
        "Record independently verified manual IRR settlement and signed evidence; no "
        "subscription write."
    )

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", type=uuid_argument, required=True)
        parser.add_argument("--order", type=uuid_argument, required=True)
        parser.add_argument("--amount-irr", type=int, required=True)

    @sensitive_variables()
    def handle(self, *args, **options):
        try:
            authorization = verify_manual_payment(
                actor=operator(options["operator"]),
                organization_id=options["organization"],
                order_id=options["order"],
                amount_irr=options["amount_irr"],
                currency="IRR",
                settlement_reference=getpass("Verified settlement reference: "),
            )
        except Exception as exc:
            raise CommandError(f"Verification refused: {type(exc).__name__}.") from None
        self.stdout.write(
            f"Verified payment {authorization.pk}; commercial registration is separate."
        )
