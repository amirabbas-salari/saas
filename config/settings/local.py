import os

from .base import *  # noqa: F403

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "local-only-not-for-production")
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0", ".e2b.app"]
# SQLite is only for local exploration; CI/production use PostgreSQL.
if os.environ.get("USE_SQLITE", "0") == "1":
    DATABASES = {
        "default": {  # noqa: F405
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",  # noqa: F405
        }
    }
CSRF_TRUSTED_ORIGINS = ["https://*.e2b.app"]
