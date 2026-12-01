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
