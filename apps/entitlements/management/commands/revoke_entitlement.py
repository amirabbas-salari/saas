from django.core.management.base import BaseCommand, CommandError
from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from apps.entitlements.services import revoke_grant_as_operator
from config.exceptions import DomainError

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Centrally revoke an entitlement idempotently. Does not refund or delete assignments."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", required=True, type=uuid_argument)
        parser.add_argument("--grant", required=True, type=uuid_argument)

    def handle(self, *args, **options):
        try:
            grant = revoke_grant_as_operator(
                actor=operator(options["operator"]),
                organization_id=options["organization"],
                grant_id=options["grant"],
            )
        except (DomainError, PermissionDenied, Http404) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Entitlement: {grant.pk}; revoked at: {grant.revoked_at.isoformat()}."
            )
        )
