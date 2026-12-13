from django.core.management.base import BaseCommand, CommandError

from apps.billing.models import PaymentAuthorization
from apps.billing.payment_services import reconcile_payment


class Command(BaseCommand):
    help = "Apply a bounded batch of durable verified manual payments. Schedule externally."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = options["limit"]
        if not 1 <= limit <= 1000:
            raise CommandError("limit must be 1..1000")
        rows = list(
            PaymentAuthorization.objects.filter(applied_at=None)
            .order_by("attempts", "verified_at")
            .values_list("order__organization_id", "order_id")[:limit]
        )
        succeeded, failed = 0, 0
        for organization_id, order_id in rows:
            try:
                reconcile_payment(organization_id=organization_id, order_id=order_id)
                succeeded += 1
            except Exception:
                failed += 1
        self.stdout.write(f"Registered: {succeeded}; pending/failed: {failed}.")
        if failed:
            raise CommandError(
                "Some verified payments remain pending; inspect redacted last_error and retry."
            )
