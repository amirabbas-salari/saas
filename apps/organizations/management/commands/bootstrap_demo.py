from datetime import timedelta
from getpass import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.catalog.models import Feature, Product
from apps.catalog.services import synchronize_catalog
from apps.entitlements.services import provision_grant_as_operator
from apps.organizations.services import accept_invitation, create_organization, invite_existing_user


class Command(BaseCommand):
    help = "Create LOCAL demo users, organization and an explicitly non-billing feature grant."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo-owner")
        parser.add_argument("--operator", required=True)
        parser.add_argument(
            "--service-feature-id",
            help=(
                "Actual service-owned projects feature ID; required for new commercial projections."
            ),
        )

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
        try:
            operator = User.objects.get(username=options["operator"])
        except User.DoesNotExist as exc:
            raise CommandError("Central operator not found.") from exc
        owner = User.objects.create_user(username=username, password=password)
        member = User.objects.create_user(username=f"{username}-member", password=password)
        try:
            org = create_organization(actor=operator, owner=owner, name="Demo Organization")
        except PermissionDenied as exc:
            raise CommandError(str(exc)) from exc
        _, token = invite_existing_user(actor=owner, organization_id=org.id, user_id=member.id)
        accept_invitation(actor=member, token=token)
        # Preserve existing metadata; route even the local bootstrap through the audited writer.
        product = Product.objects.select_for_update().filter(code="hiflow").first()
        feature = (
            Feature.objects.filter(product=product, code="projects").first() if product else None
        )
        if feature is None and not options["service_feature_id"]:
            raise CommandError(
                "Supply --service-feature-id from the actual product; no ID is invented."
            )
        try:
            synchronize_catalog(
                actor=operator,
                manifest={
                    "products": [
                        {
                            "code": "hiflow",
                            "name": product.name if product else "HiFlow",
                            "features": [
                                {
                                    "code": "projects",
                                    "name": feature.name if feature else "Projects",
                                    **(
                                        {"service_feature_id": options["service_feature_id"]}
                                        if feature is None
                                        else {}
                                    ),
                                }
                            ],
                        }
                    ]
                },
            )
        except PermissionDenied as exc:
            raise CommandError(str(exc)) from exc
        feature = Feature.objects.get(product__code="hiflow", code="projects")
        now = timezone.now()
        try:
            grant = provision_grant_as_operator(
                actor=operator,
                organization_id=org.id,
                feature=feature,
                reference=f"demo:{org.id}",
                seat_limit=2,
                starts_at=now,
                ends_at=now + timedelta(days=30),
            )
        except PermissionDenied as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Organization: {org.id}\nGrant: {grant.id}\nMember: {member.id}\n"
                "Sign in at /api-auth/login/ (demo users are not admin staff)."
            )
        )
