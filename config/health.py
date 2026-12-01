from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


class LivenessSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ok"], read_only=True)
    service = serializers.CharField(read_only=True)
    version = serializers.CharField(read_only=True)


class ReadinessSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ready"], read_only=True)


class UnavailableSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["unavailable"], read_only=True)


@extend_schema(
    tags=["Health"],
    summary="Check process liveness",
    description=(
        "Public process check. Does not query the database, broker, or external services."
    ),
    responses=LivenessSerializer,
    auth=[],
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def live(request):
    return Response({"status": "ok", "service": "saas-platform", "version": "0.1.0"})


@extend_schema(
    tags=["Health"],
    summary="Check database readiness",
    description=(
        "Public SELECT 1 check. Does not verify migrations, a broker, or external products."
    ),
    responses={200: ReadinessSerializer, 503: UnavailableSerializer},
    auth=[],
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return Response({"status": "unavailable"}, status=503)
    return Response({"status": "ready"})
