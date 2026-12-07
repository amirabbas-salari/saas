from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import PermissionDenied, Throttled

from config.exceptions import DomainError

from .models import SecurityEvent


@sensitive_variables()
def authenticate_password(*, request, username, password):
    # Do NOT wrap this call in a transaction that will roll back on invalid credentials:
    # the backend must commit failed-attempt counters even when the API rejects login.
    user = authenticate(request=request, username=username, password=password)
    if user is None:
        wait = getattr(request, "account_login_retry_after", None)
        if wait:
            raise Throttled(wait=wait, detail="Too many sign-in attempts. Try again later.")
        # Identical response for nonexistent, inactive, unusable-password and wrong-password users.
        raise DomainError("invalid_credentials", "Invalid username or password.", 400)
    return user


def _locked_user(actor):
    if not actor.is_authenticated:
        raise PermissionDenied()
    user = get_user_model().objects.select_for_update().get(pk=actor.pk)
    if not user.is_active:
        raise PermissionDenied()
    return user


@transaction.atomic
def update_profile(*, actor, changes):
    user = _locked_user(actor)
    # Enforce the whitelist even for future callers outside DRF.
    if not changes or set(changes) - {"first_name", "last_name"}:
        raise DomainError(
            "invalid_profile_fields", "Only first_name and last_name may change.", 400
        )
    changed = []
    for key, value in changes.items():
        if not isinstance(value, str) or len(value.strip()) > 150:
            raise DomainError("invalid_profile_value", "Names must be at most 150 characters.", 400)
        value = value.strip()
        if getattr(user, key) != value:
            setattr(user, key, value)
            changed.append(key)
    if changed:
        user.save(update_fields=changed)
        SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.PROFILE_UPDATED)
    return user


@sensitive_variables()
@transaction.atomic
def change_password(*, actor, current_password, new_password):
    user = _locked_user(actor)
    if not user.check_password(current_password):
        raise DomainError("invalid_current_password", "Current password is incorrect.", 400)
    if current_password == new_password:
        raise DomainError("password_unchanged", "Choose a different password.", 400)
    validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.PASSWORD_CHANGED)
    return user


@transaction.atomic
def revoke_all_sessions(*, actor):
    user = _locked_user(actor)
    user.session_version += 1
    user.save(update_fields=["session_version"])
    SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.SESSIONS_REVOKED)
    return user


@sensitive_variables("password", "password_confirm")
@transaction.atomic
def register_user(*, username, password, password_confirm):
    from django.db import IntegrityError

    User = get_user_model()
    if (
        not isinstance(username, str)
        or not isinstance(password, str)
        or not isinstance(password_confirm, str)
        or not 1 <= len(password) <= 4096
        or password != password_confirm
    ):
        raise DomainError("invalid_registration", "Invalid registration parameters.", 400)
    username = User.normalize_username(username)
    candidate = User(username=username)
    # Validate only username: password is hashed only AFTER running password validators.
    try:
        User._meta.get_field("username").clean(username, candidate)
        validate_password(password, user=candidate)
    except ValidationError:
        raise DomainError(
            "invalid_registration", "Invalid username or password policy.", 400
        ) from None
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                password=password,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
    except IntegrityError:
        if User.objects.filter(username=username).exists():
            raise DomainError("username_unavailable", "Username is unavailable.", 409) from None
        raise
    SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.REGISTERED)
    return user
