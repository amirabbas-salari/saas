from datetime import timedelta
from getpass import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Feature, Product
from apps.entitlements.services import provision_grant
from apps.organizations.models import Membership
from apps.organizations.services import create_organization


class Command(BaseCommand):
    help = "Create LOCAL demo users, organization and an explicitly non-billing feature grant."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo-owner")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.conf import settings

        if not settings.DEBUG:
            raise CommandError("Demo bootstrap is only allowed with DEBUG=True.")
        username = options["username"]
        User = get_user_model()
        if User.objects.filter(username__in=[username, f"{username}-member"]).exists():
            raise CommandError("Demo username already exists; no changes made.")
        password = getpass("Demo password (minimum 12 characters): ")
        if len(password) < 12:
            raise CommandError("Password must contain at least 12 characters.")
        owner = User.objects.create_user(username=username, password=password)
        member = User.objects.create_user(username=f"{username}-member", password=password)
        org = create_organization(actor=owner, name="Demo Organization")
        Membership.objects.create(organization=org, user=member)
        product, _ = Product.objects.get_or_create(code="hiflow", defaults={"name": "HiFlow"})
        feature, _ = Feature.objects.get_or_create(
            product=product,
            code="projects",
            defaults={"name": "Projects"},
        )
        now = timezone.now()
        grant = provision_grant(
            organization_id=org.id,
            feature=feature,
            reference=f"demo:{org.id}",
            seat_limit=2,
            starts_at=now,
            ends_at=now + timedelta(days=30),
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Organization: {org.id}\nGrant: {grant.id}\nMember: {member.id}\n"
                "Sign in at /api-auth/login/ (demo users are not admin staff)."
            )
        )
