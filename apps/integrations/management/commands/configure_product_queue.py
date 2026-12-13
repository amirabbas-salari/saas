import asyncio

from django.core.management.base import BaseCommand, CommandError
from django.shortcuts import get_object_or_404

from apps.integrations.identities import require_identity_operator
from apps.integrations.models import OrganizationServiceIdentity
from apps.integrations.product_signals import configure_queue, queue_name

from ._common import operator, uuid_argument


class Command(BaseCommand):
    help = "Configure one existing mapped product/organization queue. Broker ACLs are separate."

    def add_arguments(self, parser):
        parser.add_argument("--operator", required=True)
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--organization", type=uuid_argument, required=True)

    def handle(self, *args, **options):
        try:
            require_identity_operator(operator(options["operator"]))
            mapping = get_object_or_404(
                OrganizationServiceIdentity,
                product_id=options["product"],
                organization_id=options["organization"],
            )
            asyncio.run(asyncio.wait_for(configure_queue(mapping), timeout=15))
        except Exception as exc:
            raise CommandError(f"Queue setup failed: {type(exc).__name__}.") from None
        self.stdout.write(queue_name(mapping))
