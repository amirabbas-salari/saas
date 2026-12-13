from django.core.management.base import BaseCommand, CommandError
from django.views.decorators.debug import sensitive_variables

from apps.integrations.service_credentials import SCOPES, issue_service_credential

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Issue a backend-only credential once. Stdout is SECRET; use a secure terminal/vault."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--organization", type=uuid_argument, action="append", default=[])
        parser.add_argument("--scope", choices=sorted(SCOPES), action="append", required=True)
        parser.add_argument("--ttl-hours", type=int, default=24)

    @sensitive_variables()
    def handle(self, *args, **options):
        try:
            credential, token = issue_service_credential(
                actor=operator(options["operator"]),
                product_id=options["product"],
                organization_ids=options["organization"],
                scopes=options["scope"],
                ttl_hours=options["ttl_hours"],
            )
        except Exception as exc:
            raise CommandError(f"Credential issuance refused: {type(exc).__name__}.") from None
        self.stderr.write(
            f"Credential {credential.pk}; expires {credential.expires_at.isoformat()}. "
            "Store stdout securely; token cannot be retrieved."
        )
        self.stdout.write(token)
