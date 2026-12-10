from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.organizations.invitation_mail import send_one
from apps.organizations.invitations import public_base
from apps.organizations.models import InvitationMail
from config.exceptions import DomainError


class Command(BaseCommand):
    help = "Send a bounded batch of due invitation emails. Schedule periodically; never logs links."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("limit must be 1..1000")
        try:
            public_base(email=True)
        except DomainError as exc:
            raise CommandError(exc.message) from None
        ids = list(
            InvitationMail.objects.filter(status="queued", next_attempt_at__lte=timezone.now())
            .order_by("next_attempt_at", "pk")
            .values_list("pk", flat=True)[: options["limit"]]
        )
        sent = sum(send_one(pk) for pk in ids)
        self.stdout.write(f"Processed: {len(ids)}; accepted by mail backend: {sent}")
