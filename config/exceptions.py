from django.views.debug import SafeExceptionReporterFilter
from rest_framework.views import exception_handler as drf_exception_handler


class DomainError(Exception):
    def __init__(self, code, message, status=409):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


def exception_handler(exc, context):
    from rest_framework.response import Response

    if isinstance(exc, DomainError):
        return Response({"code": exc.code, "detail": exc.message}, status=exc.status)
    return drf_exception_handler(exc, context)


# AMQP connection URLs carry credentials but Django's default secret-key regex does not
# recognize a setting ending in URL. Redact it even on local technical debug pages.
class PlatformExceptionReporterFilter(SafeExceptionReporterFilter):
    def cleanse_setting(self, key, value):
        if isinstance(key, str) and key.upper() in {
            "INTEGRATIONS_RABBITMQ_URL",
            "HTTP_AUTHORIZATION",
            "AUTHORIZATION",
        }:
            return self.cleansed_substitute
        return super().cleanse_setting(key, value)
