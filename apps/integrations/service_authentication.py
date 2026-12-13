"""Bearer service credentials, intentionally separate from browser authentication."""

from dataclasses import dataclass
from uuid import UUID

from django.views.decorators.debug import sensitive_variables
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission

from .service_credentials import authenticate_service_token


@dataclass(frozen=True)
class ServicePrincipal:
    credential_id: UUID
    is_authenticated: bool = True
    is_active: bool = True
    is_anonymous: bool = False


class ServiceCredentialAuthentication(BaseAuthentication):
    @sensitive_variables()
    def authenticate(self, request):
        # Do not trust arbitrary forwarded headers. Configure TLS termination explicitly.
        if not request.is_secure():
            raise AuthenticationFailed("HTTPS is required for service authentication.")
        header = get_authorization_header(request)
        if len(header) > 256:
            raise AuthenticationFailed("Invalid service credential.")
        parts = header.split()
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            raise AuthenticationFailed("Service credential required.")
        try:
            token = parts[1].decode("ascii")
        except UnicodeError:
            raise AuthenticationFailed("Invalid service credential.") from None
        credential = authenticate_service_token(token)
        from .service_limits import charge_service_request

        charge_service_request(
            credential.pk, provisioning=request.path.startswith("/api/v1/service/provision/")
        )
        return ServicePrincipal(credential.pk), credential

    def authenticate_header(self, request):
        return 'Bearer realm="platform-service"'


class ServiceCredentialPermission(BasePermission):
    def has_permission(self, request, view):
        from .models import ServiceCredential

        return (
            isinstance(request.user, ServicePrincipal)
            and isinstance(request.auth, ServiceCredential)
            and request.user.credential_id == request.auth.pk
        )


class ServiceCredentialAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = ServiceCredentialAuthentication
    name = "serviceBearer"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "opaque svc1 credential (not JWT)",
            "description": (
                "Backend-only opaque credential over HTTPS. Product, organization allowlist, "
                "scopes, expiry and revocation enforced server-side. No cookie authentication."
            ),
        }
