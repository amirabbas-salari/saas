import os

from config.database import database_config

from .base import *  # noqa: F403

SECRET_KEY = "test-only"
ALLOWED_HOSTS = ["testserver", "localhost"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
if os.environ.get("TEST_POSTGRES", "0") != "1":
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
else:
    DATABASES = {"default": database_config(BASE_DIR, require_postgres=True)}  # noqa: F405
NOTIFICATION_WS_ALLOW_HTTP = True
