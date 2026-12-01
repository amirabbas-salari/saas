from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import LoginBucket


class Command(BaseCommand):
    help = "Delete obsolete login-limit buckets; schedule daily. No security events are deleted."

    def add_arguments(self, parser):
        parser.add_argument("--older-than-hours", type=int, default=24)

    def handle(self, *args, **options):
        retention = timedelta(hours=options["older_than_hours"])
        if retention <= timedelta(seconds=settings.ACCOUNTS_LOGIN_WINDOW_SECONDS):
            raise CommandError("Retention must be longer than the active login window.")
        deleted, _ = LoginBucket.objects.filter(
            window_started_at__lt=timezone.now() - retention
        ).delete()
        self.stdout.write(f"Deleted {deleted} obsolete login buckets.")
