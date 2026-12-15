import json
import os

from config.database import database_config
from config.environment import BASE_DIR, load_environment

load_environment()
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
DEBUG = False
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
INSTALLED_APPS = [
    "daphne",
    "apps.controlplane",
    "config.admin_apps.PlatformAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "apps.accounts",
    "apps.organizations",
    "apps.catalog",
    "apps.billing",
    "apps.usage",
    "apps.notifications",
    "apps.entitlements",
    "apps.audit",
    "apps.integrations",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "config.csrf.PlatformCsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
# Exact DRF view + method exceptions. Empty mapping protects every API mutation.
# Previous product decision is preserved: public password login/signup omit CSRF.
API_CSRF_EXEMPT_VIEWS = {
    "apps.accounts.api.LoginView": ("POST",),
    "apps.accounts.api.RegisterView": ("POST",),
    # Backend-only header credential; no SessionAuthentication/cookie fallback.
    "apps.integrations.service_api.ServiceEntitlementAckView": ("POST",),
    "apps.integrations.connection_api.ProvisionUserView": ("POST",),
    "apps.integrations.connection_api.ProvisionOrganizationView": ("POST",),
    "apps.integrations.connection_api.ProvisionMembershipView": ("POST",),
    "apps.integrations.connection_api.MemberSnapshotCreateView": ("POST",),
    "apps.integrations.connection_api.UsageReserveView": ("POST",),
    "apps.integrations.connection_api.UsageConsumeView": ("POST",),
    "apps.integrations.connection_api.UsageReleaseView": ("POST",),
    "apps.billing.connection_api.ServiceOrderCreateView": ("POST",),
    "apps.billing.connection_api.ServicePaymentRegisterView": ("POST",),
    "apps.billing.verification_api.ServicePaymentVerificationView": ("POST",),
}

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
DATABASES = {"default": database_config(BASE_DIR)}

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.RateLimitedModelBackend"]
# Shared database-backed limits, including Django admin and api-auth login forms.
# REMOTE_ADDR must be set safely by the infrastructure; arbitrary XFF is never trusted.
ACCOUNTS_LOGIN_WINDOW_SECONDS = 15 * 60
ACCOUNTS_LOGIN_PAIR_LIMIT = 5
ACCOUNTS_LOGIN_IP_LIMIT = 30
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "fa-ir"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "config.openapi.PlatformAutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "config.exceptions.exception_handler",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "SaaS Platform API",
    "VERSION": "0.1.0",
    "DESCRIPTION": (
        "Multi-organization SaaS backend. Public documentation at /api/docs. "
        "Sign in at /api-auth/login/ to execute protected APIs. "
        "Requests use the browser session, not JWT/Bearer tokens. Mutations "
        "require CSRF except public accounts login/register. "
        "Swagger reads the current CSRF cookie on each "
        "request. Organization IDs "
        "never grant authority: membership, platform permissions and product "
        "entitlements are "
        "checked separately. HTML admin/login pages are not JSON APIs."
    ),
    "COMPONENT_SPLIT_REQUEST": True,
    # Current custom PATCH handlers require their declared fields (no DRF partial=True).
    "COMPONENT_SPLIT_PATCH": False,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {
        "deepLinking": True,
        "displayRequestDuration": True,
        "filter": True,
        "persistAuthorization": False,
        "validatorUrl": None,
        "withCredentials": True,
    },
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "csrfAuth": {
                "type": "apiKey",
                "in": "header",
                "name": "X-CSRFToken",
                "description": (
                    "CSRF token, not an identity credential. Obtain from /api/v1/accounts/csrf/. "
                    "Browser Swagger injects the latest cookie automatically, including "
                    "after login rotation."
                ),
            }
        }
    },
    "TAGS": [
        {"name": "Service integration", "description": "Scoped backend-only product adapters."},
        {"name": "Governance", "description": "Ownership and service managers."},
        {
            "name": "Service identities",
            "description": "Read-only central-side product identity mappings.",
        },
        {
            "name": "Notifications",
            "description": "Private organization inbox and recipient preferences.",
        },
        {
            "name": "Usage",
            "description": "Product-isolated nonmonetary credits and reservation history.",
        },
        {"name": "Billing", "description": "Manual IRR payments and monthly product plans."},
        {"name": "Health", "description": "Public liveness and database readiness."},
        {
            "name": "Accounts",
            "description": "Session authentication, profile and account security.",
        },
        {
            "name": "Organizations",
            "description": "Own organization discovery; creation is administrative-only.",
        },
        {
            "name": "Memberships",
            "description": "Organization members, invitations and granular platform access.",
        },
        {"name": "Catalog", "description": "Product metadata; not a grant to use a product."},
        {
            "name": "Entitlements",
            "description": "Organization commercial licenses; product-owned user authorization.",
        },
        {"name": "Audit", "description": "Tenant-scoped change history."},
    ],
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}

# No broker connection is opened during HTTP startup. Workers require explicit RabbitMQ config.
INTEGRATIONS_RABBITMQ_URL = os.environ.get("INTEGRATIONS_RABBITMQ_URL", "")
INTEGRATIONS_EXCHANGE = "saas.events.v1"
INTEGRATIONS_QUEUE = os.environ.get("INTEGRATIONS_QUEUE", "saas.platform.events.v1")
INTEGRATIONS_CONSUMER = os.environ.get("INTEGRATIONS_CONSUMER", "platform-v1")
# Trusted dotted callable accepting one validated envelope. No default/no-op handler.
INTEGRATIONS_EVENT_HANDLER = ""
INTEGRATIONS_OUTBOX_MAX_ATTEMPTS = 10
INTEGRATIONS_CONSUMER_MAX_ATTEMPTS = 3
INTEGRATIONS_CONSUMER_RETRY_SECONDS = 2

DEFAULT_EXCEPTION_REPORTER_FILTER = "config.exceptions.PlatformExceptionReporterFilter"

# Shared across workers through DB buckets. Enforce trusted REMOTE_ADDR at the proxy.
ACCOUNTS_ONBOARDING_WINDOW_SECONDS = 3600
ACCOUNTS_REGISTRATION_IP_LIMIT = 10
ACCOUNTS_ORGANIZATION_USER_LIMIT = 20

# Invitation links always use this operator-controlled origin, never the request Host.
# Empty origin supports relative manual links; email delivery needs explicit HTTPS origin.
INVITATION_PUBLIC_BASE_URL = os.environ.get("INVITATION_PUBLIC_BASE_URL", "")
INVITATION_EMAIL_ENABLED = os.environ.get("INVITATION_EMAIL_ENABLED", "0") == "1"
INVITATION_EMAIL_MAX_ATTEMPTS = 5
INVITATION_ISSUE_USER_LIMIT = 50
INVITATION_PUBLIC_IP_LIMIT = 30
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")

NOTICE_SEND_USER_LIMIT = 20

ASGI_APPLICATION = "config.asgi.application"
NOTIFICATION_WS_INTERVAL_SECONDS = 3
GOVERNANCE_USER_LIMIT = 10
NOTIFICATION_WS_MAX_SECONDS = 3600
# Allow insecure WebSocket origins only for explicit local/test operation, never production.
NOTIFICATION_WS_ALLOW_HTTP = False

# WS tickets are only used with the explicit notifications.ticket.v1 subprotocol.
NOTIFICATION_WS_TICKET_TTL_SECONDS = 30
NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS = 5
NOTIFICATION_WS_TICKET_USER_LIMIT = 120

# External secret file only; never put PEM private material in settings or the repository.
BILLING_RECEIPT_PRIVATE_KEY_FILE = os.environ.get("BILLING_RECEIPT_PRIVATE_KEY_FILE", "")
BILLING_RECEIPT_KEY_ID = os.environ.get("BILLING_RECEIPT_KEY_ID", "")
BILLING_RECEIPT_ISSUER = os.environ.get("BILLING_RECEIPT_ISSUER", "saas-platform")
# Public Ed25519 raw keys, base64url by key ID; keep old public keys during rotation.

BILLING_RECEIPT_PUBLIC_KEYS = json.loads(os.environ.get("BILLING_RECEIPT_PUBLIC_KEYS", "{}"))
