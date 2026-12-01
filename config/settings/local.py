import os

from .base import *  # noqa: F403

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "local-only-not-for-production")
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0", ".e2b.app"]
# The base settings automatically use SQLite until PostgreSQL credentials are complete.
CSRF_TRUSTED_ORIGINS = ["https://*.e2b.app"]
