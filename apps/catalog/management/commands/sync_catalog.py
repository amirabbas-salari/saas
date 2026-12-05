import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import PermissionDenied

from apps.catalog.services import synchronize_catalog
from config.exceptions import DomainError

MAX_FILE_BYTES = 1024 * 1024


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object keys are not allowed.")
        result[key] = value
    return result


class Command(BaseCommand):
    help = (
        "Add/update central catalog metadata from JSON; never delete products/features or grants."
    )

    def add_arguments(self, parser):
        parser.add_argument("manifest", type=Path)
        parser.add_argument("--operator", required=True, help="Active central staff username.")

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(username=options["operator"])
        except get_user_model().DoesNotExist as exc:
            raise CommandError("Central operator not found.") from exc
        try:
            with options["manifest"].open("rb") as manifest_file:
                contents = manifest_file.read(MAX_FILE_BYTES + 1)
            if len(contents) > MAX_FILE_BYTES:
                raise ValueError("Manifest exceeds 1 MiB limit.")
            manifest = json.loads(contents.decode("utf-8"), object_pairs_hook=unique_keys)
        except (OSError, ValueError, RecursionError) as exc:
            raise CommandError(f"Cannot load catalog manifest: {exc}") from exc
        try:
            result = synchronize_catalog(actor=actor, manifest=manifest)
        except (DomainError, PermissionDenied) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Products created: {result.products_created}; "
                f"features created: {result.features_created}; "
                f"names updated: {result.names_updated}; "
                f"change: {result.change_id or 'none (no changes)'}."
            )
        )
