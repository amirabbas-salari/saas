from django.core.exceptions import ImproperlyConfigured

from config.database import database_config

from .base import *  # noqa: F403

if len(SECRET_KEY) < 50:  # noqa: F405
    raise ImproperlyConfigured("Set a strong DJANGO_SECRET_KEY (at least 50 characters).")
if not ALLOWED_HOSTS or ALLOWED_HOSTS == [""] or "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured("Set explicit DJANGO_ALLOWED_HOSTS.")
# Fail closed in production rather than silently switching to an empty SQLite database.
DATABASES = {"default": database_config(BASE_DIR, require_postgres=True)}  # noqa: F405
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_CONTENT_TYPE_NOSNIFF = True
# Configure proxy SSL headers only after validating your reverse proxy trust boundary.
