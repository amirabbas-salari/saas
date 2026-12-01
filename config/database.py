import os

from django.core.exceptions import ImproperlyConfigured

POSTGRES_REQUIRED = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST")


def database_config(base_dir, environ=None, *, require_postgres=False):
    """Select a backend at startup, never fail over after a connection error."""
    env = os.environ if environ is None else environ
    missing = [name for name in POSTGRES_REQUIRED if not env.get(name, "").strip()]
    force_sqlite = env.get("USE_SQLITE", "0").strip() == "1"
    if require_postgres and force_sqlite:
        raise ImproperlyConfigured("USE_SQLITE=1 is not allowed when PostgreSQL is required.")
    if missing and require_postgres:
        raise ImproperlyConfigured("Missing PostgreSQL configuration: " + ", ".join(missing))
    if force_sqlite or missing:
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": base_dir / "db.sqlite3"}

    port = env.get("POSTGRES_PORT", "").strip() or "5432"
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ImproperlyConfigured("POSTGRES_PORT must be an integer between 1 and 65535.")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env["POSTGRES_DB"].strip(),
        "USER": env["POSTGRES_USER"].strip(),
        "PASSWORD": env["POSTGRES_PASSWORD"],  # Do not trim a real password.
        "HOST": env["POSTGRES_HOST"].strip(),
        "PORT": port,
        "CONN_MAX_AGE": 60,
    }
