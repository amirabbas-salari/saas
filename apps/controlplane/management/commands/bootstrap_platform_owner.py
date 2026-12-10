from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.controlplane.models import GovernanceEvent, PlatformOwnership


class Command(BaseCommand):
    help = "One-time trusted operator initialization of central ownership; never replaces an owner."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["username"], is_active=True).first()
        if user is None:
            raise CommandError("Active user required.")
        ownership, created = PlatformOwnership.objects.get_or_create(pk=1, defaults={"owner": user})
        if not created:
            raise CommandError(
                "Platform ownership already initialized; use authenticated transfer."
            )
        GovernanceEvent.objects.create(actor=user, action="platform.initialized", target_id=user.pk)
        self.stdout.write("Platform owner initialized; no staff/superuser flags changed.")
