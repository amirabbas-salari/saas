from django.core.management.base import BaseCommand, CommandError

from apps.integrations.identities import bind_organization_identity, bind_user_identity

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Bind a verified remote ID. No remote creation or reassignment."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--kind", choices=["user", "organization"], required=True)
        parser.add_argument("--central-id", type=uuid_argument, required=True)
        parser.add_argument("--external-id", required=True)

    def handle(self, *args, **options):
        try:
            params = dict(
                actor=operator(options["operator"]),
                product_id=options["product"],
                external_id=options["external_id"],
            )
            if options["kind"] == "user":
                link = bind_user_identity(user_id=options["central_id"], **params)
            else:
                link = bind_organization_identity(organization_id=options["central_id"], **params)
        except Exception as exc:
            raise CommandError(f"Identity binding refused: {type(exc).__name__}.") from None
        self.stdout.write(f"Service identity mapping: {link.pk}.")
