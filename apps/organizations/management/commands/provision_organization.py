from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import PermissionDenied

from apps.organizations.services import create_organization
from config.exceptions import DomainError


class Command(BaseCommand):
    help = "Provision an organization for an existing owner, using an authorized central operator."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--owner", required=True)
        parser.add_argument("--name", required=True)

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            operator = User.objects.get(username=options["operator"])
            owner = User.objects.get(username=options["owner"])
            org = create_organization(actor=operator, owner=owner, name=options["name"])
        except (User.DoesNotExist, PermissionDenied, DomainError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Organization: {org.id}; owner: {owner.id}"))
