from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security)
def account_security_settings(app_configs, **kwargs):
    errors = []
    for name in (
        "ACCOUNTS_LOGIN_WINDOW_SECONDS",
        "ACCOUNTS_LOGIN_PAIR_LIMIT",
        "ACCOUNTS_LOGIN_IP_LIMIT",
    ):
        value = getattr(settings, name, None)
        if type(value) is not int or value <= 0:
            errors.append(Error(f"{name} must be a positive integer.", id="accounts.E001"))
    if settings.AUTHENTICATION_BACKENDS != ["apps.accounts.backends.RateLimitedModelBackend"]:
        errors.append(
            Error(
                "Use only accounts' rate-limited password backend. Additional backends require "
                "an explicit security review to prevent login-limit bypass.",
                id="accounts.E002",
            )
        )
    return errors


@register(Tags.security)
def centralized_csrf_settings(app_configs, **kwargs):
    from django.utils.module_loading import import_string
    from rest_framework.views import APIView

    from config.csrf import SAFE_METHODS

    errors = []
    middleware = settings.MIDDLEWARE
    central = "config.csrf.PlatformCsrfViewMiddleware"
    session = "django.contrib.sessions.middleware.SessionMiddleware"
    if (
        middleware.count(central) != 1
        or "django.middleware.csrf.CsrfViewMiddleware" in middleware
        or session not in middleware
        or (
            central in middleware
            and session in middleware
            and middleware.index(central) < middleware.index(session)
        )
    ):
        errors.append(
            Error(
                "Configure PlatformCsrfViewMiddleware once, after SessionMiddleware, instead of "
                "Django's plain CsrfViewMiddleware so anonymous DRF writes are protected.",
                id="accounts.E003",
            )
        )
    exemptions = getattr(settings, "API_CSRF_EXEMPT_VIEWS", None)
    if not isinstance(exemptions, dict):
        return errors + [Error("API_CSRF_EXEMPT_VIEWS must be a dictionary.", id="accounts.E004")]
    for name, methods in exemptions.items():
        valid = isinstance(name, str) and isinstance(methods, (tuple, list)) and bool(methods)
        if valid:
            valid = all(
                isinstance(m, str) and m in {"POST", "PUT", "PATCH", "DELETE"} for m in methods
            )
        try:
            view = import_string(name) if isinstance(name, str) else None
            valid = valid and isinstance(view, type) and issubclass(view, APIView)
            valid = valid and all(
                hasattr(view, m.lower()) and m not in SAFE_METHODS for m in methods
            )
        except (ImportError, AttributeError, TypeError):
            valid = False
        if not valid:
            errors.append(
                Error(
                    "CSRF exemptions must reference a DRF view and explicit uppercase "
                    "unsafe methods implemented by it.",
                    id="accounts.E004",
                )
            )
    return errors


@register(Tags.security)
def websocket_ticket_settings(app_configs, **kwargs):
    errors = []
    for name, maximum in (
        ("NOTIFICATION_WS_TICKET_TTL_SECONDS", 120),
        ("NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS", 30),
        ("NOTIFICATION_WS_TICKET_USER_LIMIT", 10000),
    ):
        value = getattr(settings, name, None)
        if type(value) is not int or not 1 <= value <= maximum:
            errors.append(Error(f"{name} must be an integer in 1..{maximum}.", id="accounts.E005"))
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        errors.append(
            Error("Notification tickets require database-backed sessions.", id="accounts.E006")
        )
    return errors
