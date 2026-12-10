from django.conf import settings
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.generic import TemplateView
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.onboarding_limits import charge_attempt
from apps.accounts.serializers import RegistrationSerializer, UserSerializer

from .api import InvitationAcceptSerializer, MembershipSerializer
from .invitations import inspect, register_and_join, revoke


class InvitationRegistrationSerializer(RegistrationSerializer):
    token = serializers.CharField(
        min_length=32, max_length=128, write_only=True, trim_whitespace=False
    )


class InvitationRegistrationResponseSerializer(serializers.Serializer):
    user = UserSerializer(read_only=True)
    membership = MembershipSerializer(read_only=True)


class InvitationInspectionSerializer(serializers.Serializer):
    organization_name = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    registration_allowed = serializers.BooleanField(read_only=True)
    kind = serializers.ChoiceField(choices=["user", "email", "link"], read_only=True)


@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
@method_decorator(never_cache, name="dispatch")
@method_decorator(
    sensitive_post_parameters("token", "password", "password_confirm"), name="dispatch"
)
class InvitationPublicView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    schema_errors = {
        "post": {
            404: "Invitation invalid, expired, revoked or consumed.",
            429: "Public invitation IP budget exhausted.",
        }
    }


class InvitationInspectView(InvitationPublicView):
    @extend_schema(
        tags=["Memberships"],
        summary="Inspect an invitation without consuming it",
        description=(
            "Public, CSRF-protected, IP-budgeted POST. Secret in JSON body only. "
            "Returns organization name and signup availability, never recipient "
            "email/user ID. GET is not supported and never joins."
        ),
        request=InvitationAcceptSerializer,
        responses=InvitationInspectionSerializer,
        auth=[],
    )
    @sensitive_variables()
    def post(self, request):
        charge_attempt(request=request, operation="invitation_public")
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(inspect(**serializer.validated_data))


class InvitationRegisterView(InvitationPublicView):
    schema_errors = {
        "post": {
            404: "Invitation invalid, expired, revoked or consumed.",
            409: (
                "username_unavailable or invitation_login_required; no partial account "
                "or membership."
            ),
            429: "Registration/invitation IP budget exhausted.",
        }
    }

    @extend_schema(
        tags=["Memberships"],
        summary="Register and join the invited organization atomically",
        description=(
            "Public, CSRF-protected and IP-budgeted. "
            "Username/password/password_confirm/token only. Creates an active "
            "ordinary user and member membership and consumes invitation in one "
            "transaction. User-bound or already verified email targets must log in "
            "instead. No automatic login, owner role, purchase, or product "
            "permissions. Normal registration remains unchanged."
        ),
        request=InvitationRegistrationSerializer,
        responses={201: InvitationRegistrationResponseSerializer},
        auth=[],
    )
    @sensitive_variables()
    def post(self, request):
        charge_attempt(request=request, operation="registration")
        charge_attempt(request=request, operation="invitation_public")
        serializer = InvitationRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, membership = register_and_join(**serializer.validated_data)
        return Response(
            {
                "user": UserSerializer(user).data,
                "membership": MembershipSerializer(membership).data,
            },
            status=201,
        )


@method_decorator(never_cache, name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class InvitationLandingView(TemplateView):
    template_name = "organizations/join.html"

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response.context_data["csrf_cookie_name"] = settings.CSRF_COOKIE_NAME
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response


@method_decorator(never_cache, name="dispatch")
class InvitationRevokeView(APIView):
    schema_errors = {"post": {409: "Invitation already accepted; suspend membership instead."}}

    @extend_schema(
        tags=["Memberships"],
        summary="Revoke an invitation",
        description=(
            "Requires members.invite in this organization. Idempotently revokes an "
            "unaccepted invitation and cancels queued email. Does not remove "
            "existing members. No request body."
        ),
        request=None,
        responses={204: None},
    )
    def post(self, request, organization_id, invitation_id):
        revoke(actor=request.user, organization_id=organization_id, invitation_id=invitation_id)
        return Response(status=204)
