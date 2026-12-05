import json

from django.core.management.base import BaseCommand, CommandError

from apps.usage.selectors import verify_wallet

from ._common import uuid_argument


class Command(BaseCommand):
    help = "Offline O(n) ledger check; holds org lock. Read-only, never auto-repairs."

    def add_arguments(self, parser):
        parser.add_argument("--organization", type=uuid_argument, required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)

    def handle(self, *args, **options):
        try:
            result = verify_wallet(
                organization_id=options["organization"], product_id=options["product"]
            )
        except Exception as exc:
            raise CommandError(f"Verification failed: {type(exc).__name__}.") from None
        self.stdout.write(json.dumps(result))
