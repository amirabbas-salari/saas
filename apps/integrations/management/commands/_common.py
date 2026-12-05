from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError


def operator(username):
    try:
        return get_user_model().objects.get(username=username)
    except get_user_model().DoesNotExist as exc:
        raise CommandError("Central operator not found.") from exc


def uuid_argument(value):
    # argparse handles ValueError differently from ArgumentTypeError for some UUID inputs.
    from argparse import ArgumentTypeError

    try:
        return UUID(value)
    except ValueError as exc:
        raise ArgumentTypeError("Expected a UUID.") from exc
