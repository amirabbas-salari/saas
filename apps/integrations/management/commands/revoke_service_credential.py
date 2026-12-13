from django.core.management.base import BaseCommand, CommandError

from apps.integrations.service_credentials import revoke_service_credential

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Revoke a service credential idempotently. Does not revoke browser sessions."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--credential", type=uuid_argument, required=True)

    def handle(self, *args, **options):
        try:
            credential = revoke_service_credential(
                actor=operator(options["operator"]), credential_id=options["credential"]
            )
        except Exception as exc:
            raise CommandError(f"Credential revocation refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Revoked credential {credential.pk}.")
