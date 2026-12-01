from django.contrib.auth import login, logout, update_session_auth_hash
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import extend_schema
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
    OrganizationContextSerializer,
    PasswordChangeSerializer,
    ProfileUpdateSerializer,
    SecurityEventSerializer,
    UserSerializer,
)
from .services import authenticate_password, change_password, revoke_all_sessions, update_profile


@method_decorator(never_cache, name="dispatch")
class AccountView(APIView):
    pass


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
class LoginView(AccountView):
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
class LogoutView(AccountView):
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={204: None})
    @sensitive_variables()
    def post(self, request):
        if request.user.is_authenticated:
            SecurityEvent.objects.create(user=request.user, kind=SecurityEvent.Kind.LOGOUT)
        logout(request)
        return Response(status=204)


class MeView(AccountView):
    @extend_schema(responses=UserSerializer)
    def get(self, request):
        return Response(UserSerializer(request.user).data)

    @extend_schema(request=ProfileUpdateSerializer, responses=UserSerializer)
    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = update_profile(actor=request.user, changes=serializer.validated_data)
        return Response(UserSerializer(user).data)


@method_decorator(
    sensitive_post_parameters("current_password", "new_password", "new_password_confirm"),
    name="dispatch",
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


class RevokeSessionsView(AccountView):
    @extend_schema(request=None, responses={204: None})
    @sensitive_variables()
    def post(self, request):
        revoke_all_sessions(actor=request.user)
        logout(request)  # Revoke means ALL sessions, including the caller.
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class SecurityEventListView(ListAPIView):
    serializer_class = SecurityEventSerializer

    def get_queryset(self):
        return SecurityEvent.objects.filter(user=self.request.user)


@method_decorator(never_cache, name="dispatch")
class AccountOrganizationsView(ListAPIView):
    """Onboarding-safe discovery: an empty list means an invitation is required."""

    serializer_class = OrganizationContextSerializer

    def get_queryset(self):
        from apps.organizations.selectors import memberships_for

        return memberships_for(self.request.user)
