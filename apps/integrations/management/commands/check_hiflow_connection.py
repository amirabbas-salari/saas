import asyncio

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.billing.models import Offer
from apps.billing.payment_proofs import public_keys, signing_key
from apps.catalog.models import Product
from apps.integrations.models import ServiceCredential
from apps.integrations.rabbitmq import RabbitConfig, close_connection, open_connection

from ._common import uuid_argument


class Command(BaseCommand):
    help = (
        "Read-only deployment gate for the manual-payment product integration. No secrets printed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--product", type=uuid_argument, required=True)
        parser.add_argument("--probe-broker", action="store_true")

    def handle(self, *args, **options):
        failures = []
        if connection.vendor != "postgresql":
            failures.append("PostgreSQL is required for operational concurrency.")
        if MigrationExecutor(connection).migration_plan(
            MigrationExecutor(connection).loader.graph.leaf_nodes()
        ):
            raise CommandError("Pending migrations; backup and migrate before readiness checks.")
        if not Product.objects.filter(pk=options["product"]).exists():
            failures.append("Product not found.")
        offers = list(
            Offer.objects.filter(product_id=options["product"], is_available=True).prefetch_related(
                "features"
            )
        )
        if not offers or any(
            not offer.features.exists()
            or any(not f.service_feature_id for f in offer.features.all())
            for offer in offers
        ):
            failures.append("Publish a plan with verified feature mappings.")
        required = {
            "provisioning.write",
            "identities.read",
            "memberships.read",
            "billing.read",
            "billing.write",
            "entitlements.read",
            "entitlements.ack",
        }
        scopes = set()
        for credential in ServiceCredential.objects.filter(
            product_id=options["product"], revoked_at=None, expires_at__gt=timezone.now()
        ):
            scopes.update(credential.scopes)
        if not required <= scopes:
            failures.append("Missing active scoped credentials for required operations.")
        try:
            signing_key()
            public_keys()
            from apps.billing.checks import payment_proof_configuration

            if payment_proof_configuration(None):
                raise ValueError("Invalid payment configuration")
        except Exception:
            failures.append("Payment signing/rotation configuration is not ready.")
        try:
            config = RabbitConfig.load()
            if options["probe_broker"]:

                async def probe():
                    conn = await open_connection(config)
                    await close_connection(conn)

                asyncio.run(asyncio.wait_for(probe(), timeout=10))
        except Exception:
            failures.append("RabbitMQ configuration or requested connectivity probe failed.")
        if failures:
            raise CommandError("\n".join(failures))
        self.stdout.write(
            "Configuration gate passed. HiFlow E2E, queue ACLs, TLS proxy and load "
            "still require validation."
        )
