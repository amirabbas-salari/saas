from django.core.management.base import BaseCommand, CommandError
from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Feature
from apps.entitlements.services import provision_grant_as_operator
from config.exceptions import DomainError

from ._common import operator, timestamp_argument, uuid_argument


class Command(BaseCommand):
    help = "Centrally provision a manual entitlement; not a purchase or payment verification."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--organization", required=True, type=uuid_argument)
        parser.add_argument("--feature", required=True, type=uuid_argument)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--seat-limit", required=True, type=int)
        parser.add_argument("--starts-at", required=True, type=timestamp_argument)
        parser.add_argument("--ends-at", required=True, type=timestamp_argument)

    def handle(self, *args, **options):
        actor = operator(options["operator"])
        try:
            feature = Feature.objects.get(pk=options["feature"])
        except Feature.DoesNotExist as exc:
            raise CommandError("Feature not found.") from exc
        try:
            grant = provision_grant_as_operator(
                actor=actor,
                organization_id=options["organization"],
                feature=feature,
                reference=options["reference"],
                seat_limit=options["seat_limit"],
                starts_at=options["starts_at"],
                ends_at=options["ends_at"],
            )
        except (DomainError, PermissionDenied, Http404) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Entitlement: {grant.pk}; revoked: {grant.revoked_at is not None}. "
                "No payment verified; no seat assigned."
            )
        )
