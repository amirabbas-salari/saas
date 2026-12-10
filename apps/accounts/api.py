from django.contrib.auth import login, logout, update_session_auth_hash
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SecurityEvent
from .serializers import (
    CSRFSerializer,
    LoginResponseSerializer,
    LoginSerializer,
    MeSerializer,
    OrganizationContextSerializer,
    PasswordChangeSerializer,
    ProfileUpdateSerializer,
    RegistrationSerializer,
    SecurityEventSerializer,
    UserSerializer,
)
from .services import authenticate_password, change_password, revoke_all_sessions, update_profile


@method_decorator(never_cache, name="dispatch")
class AccountView(APIView):
    pass


@extend_schema_view(
    get=extend_schema(
        tags=["Accounts"],
        summary="Obtain a CSRF token",
        description=(
            "Public bootstrap; sets the CSRF cookie and returns a masked token. No "
            "session required."
        ),
    ),
)
class CSRFView(AccountView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses=CSRFSerializer, auth=[])
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


# SessionAuthentication does NOT check CSRF on anonymous requests. Protect the entire
# dispatch explicitly to prevent login CSRF, not just requests with an existing session.
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
@method_decorator(sensitive_post_parameters("password"), name="dispatch")
@extend_schema_view(
    post=extend_schema(
        tags=["Accounts"],
        summary="Sign in with username and password",
        description=(
            "Public but CSRF-protected. Invalid/missing/inactive accounts return "
            "the same 400. Sets an HttpOnly session cookie and rotates CSRF; use "
            "the returned csrf_token or latest cookie. Login is rate-limited."
        ),
    ),
)
class LoginView(AccountView):
    schema_errors = {
        "post": {
            400: (
                "Invalid credentials or invalid input. Missing/inactive accounts are "
                "indistinguishable from wrong passwords."
            ),
            429: "Too many sign-in attempts. Retry after the indicated delay.",
        }
    }

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, responses={200: LoginResponseSerializer}, auth=[])
    @sensitive_variables()
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate_password(request=request, **serializer.validated_data)
        login(request, user)
        SecurityEvent.objects.create(user=user, kind=SecurityEvent.Kind.LOGIN)
        # Django rotates CSRF on login; the client must use this NEW token afterwards.
        return Response({"user": UserSerializer(user).data, "csrf_token": get_token(request)})


@method_decorator(csrf_protect, name="dispatch")
@extend_schema_view(
    post=extend_schema(
        tags=["Accounts"],
        summary="Sign out the current session",
        description=(
            "Anonymous-safe and idempotent; always requires CSRF. Returns 204 with no body."
        ),
    ),
)
class LogoutView(AccountView):
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={204: None})
    @sensitive_variables()
    def post(self, request):
        if request.user.is_authenticated:
            SecurityEvent.objects.create(user=request.user, kind=SecurityEvent.Kind.LOGOUT)
        logout(request)
        return Response(status=204)


@extend_schema_view(
    get=extend_schema(
        tags=["Accounts"],
        summary="Read the current profile",
        description=(
            "Authenticated identity only; does not require organization membership."
            " /api/v1/me/ is a backward-compatible alias."
        ),
    ),
    patch=extend_schema(
        tags=["Accounts"],
        summary="Update profile names",
        description=(
            "Only first_name and last_name are accepted; send at least one field. "
            "Unknown fields are rejected. /api/v1/me/ is a backward-compatible "
            "alias."
        ),
    ),
)
class MeView(AccountView):
    @extend_schema(responses=MeSerializer)
    def get(self, request):
        return Response(MeSerializer(request.user).data)

    @extend_schema(request=ProfileUpdateSerializer, responses=MeSerializer)
    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = update_profile(actor=request.user, changes=serializer.validated_data)
        return Response(MeSerializer(user).data)


@method_decorator(
    sensitive_post_parameters("current_password", "new_password", "new_password_confirm"),
    name="dispatch",
)
@extend_schema_view(
    post=extend_schema(
        tags=["Accounts"],
        summary="Change your password",
        description=(
            "Requires current password, new password and confirmation. Applies "
            "Django password validators. Preserves this session but invalidates "
            "other sessions. Returns 204."
        ),
    ),
)
class PasswordChangeView(AccountView):
    @extend_schema(request=PasswordChangeSerializer, responses={204: None})
    @sensitive_variables()
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = change_password(
                actor=request.user,
                current_password=serializer.validated_data["current_password"],
                new_password=serializer.validated_data["new_password"],
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages}) from exc
        # Preserve only this session and rotate its key. Other sessions fail their auth hash.
        update_session_auth_hash(request, user)
        return Response(status=204)


@extend_schema_view(
    post=extend_schema(
        tags=["Accounts"],
        summary="Revoke all your sessions",
        description=(
            "Invalidates ALL sessions, including this caller and Swagger. No "
            "request body; returns 204. Sign in again to continue."
        ),
    ),
)
class RevokeSessionsView(AccountView):
    @extend_schema(request=None, responses={204: None})
    @sensitive_variables()
    def post(self, request):
        revoke_all_sessions(actor=request.user)
        logout(request)  # Revoke means ALL sessions, including the caller.
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
@extend_schema_view(
    get=extend_schema(
        tags=["Accounts"],
        summary="List your security events",
        description=(
            "Own events only; paginated, 50 per page. No organization membership required."
        ),
    ),
)
class SecurityEventListView(ListAPIView):
    serializer_class = SecurityEventSerializer

    def get_queryset(self):
        return SecurityEvent.objects.filter(user=self.request.user)


@method_decorator(never_cache, name="dispatch")
@extend_schema_view(
    get=extend_schema(
        tags=["Accounts"],
        summary="List your organization contexts",
        description=(
            "Own active memberships with roles and effective platform permissions; "
            "paginated, 50 per page. Empty means an invitation is required."
        ),
    ),
)
class AccountOrganizationsView(ListAPIView):
    "Onboarding-safe discovery: an empty list means an invitation is required."

    serializer_class = OrganizationContextSerializer

    def get_queryset(self):
        from apps.organizations.selectors import memberships_for

        return memberships_for(self.request.user)


@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
@method_decorator(sensitive_post_parameters("password", "password_confirm"), name="dispatch")
class RegisterView(AccountView):
    authentication_classes = []
    permission_classes = [AllowAny]
    schema_errors = {
        "post": {
            409: "username_unavailable; usernames are public identifiers.",
            429: "Registration IP budget exhausted; retry later.",
        }
    }

    @extend_schema(
        tags=["Accounts"],
        summary="Register an active user",
        description=(
            "Public, CSRF-protected and DB IP-rate-limited including invalid attempts. "
            "Username/password/password_confirm only. No privilege, email verification or SSO. "
            "Uses Django username normalization and password policy. Creates an active ordinary "
            "user and security event atomically. Does NOT log in: call login next. "
            "No organization, subscription or remote service account is created."
        ),
        request=RegistrationSerializer,
        responses={201: UserSerializer},
        auth=[],
    )
    @sensitive_variables()
    def post(self, request):
        from .onboarding_limits import charge_attempt
        from .services import register_user

        charge_attempt(request=request, operation="registration")
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = register_user(**serializer.validated_data)
        return Response(UserSerializer(user).data, status=201)
