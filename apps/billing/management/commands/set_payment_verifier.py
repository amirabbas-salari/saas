from django.core.management.base import BaseCommand, CommandError

from apps.billing.payment_delegation import set_payment_verifier

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Explicitly grant/revoke one mapped member's financial approval in one product/org."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", type=uuid_argument, required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--service-user", required=True)
        parser.add_argument("--enabled", choices=["true", "false"], required=True)

    def handle(self, *args, **options):
        try:
            grant = set_payment_verifier(
                actor=operator(options["operator"]),
                organization_id=options["organization"],
                product_id=options["product"],
                service_user_id=options["service_user"],
                enabled=options["enabled"] == "true",
            )
        except Exception as exc:
            raise CommandError(f"Financial delegation refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Financial approval grant: {grant.pk}; active={grant.is_active}.")
