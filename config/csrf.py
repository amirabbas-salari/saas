"""One CSRF policy for middleware and OpenAPI; no view-level security opt-outs.

DRF marks APIView callbacks csrf_exempt and its SessionAuthentication only checks
CSRF for authenticated requests. Central enforcement must also cover anonymous
unsafe requests (e.g. invitation signup), without changing Django's HTML policy.
"""

from functools import wraps

from django.conf import settings
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.cache import add_never_cache_headers

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def api_csrf_exempt(view_class, method):
    name = f"{view_class.__module__}.{view_class.__qualname__}"
    return method.upper() in getattr(settings, "API_CSRF_EXEMPT_VIEWS", {}).get(name, ())


def api_requires_csrf(view_class, method):
    return method.upper() not in SAFE_METHODS and not api_csrf_exempt(view_class, method)


class PlatformCsrfViewMiddleware(CsrfViewMiddleware):
    def process_view(self, request, callback, callback_args, callback_kwargs):
        # Delay the DRF import: this module is also imported during schema setup.
        from rest_framework.views import APIView

        view_class = getattr(callback, "cls", None)
        is_api = isinstance(view_class, type) and issubclass(view_class, APIView)
        if not is_api:
            return super().process_view(request, callback, callback_args, callback_kwargs)
        if api_csrf_exempt(view_class, request.method):
            return self._accept(request)

        # Inspect a local wrapper, never mutate the shared URL callback's csrf_exempt flag.
        @wraps(callback)
        def protected_callback(*args, **kwargs):
            return callback(*args, **kwargs)

        protected_callback.csrf_exempt = False
        response = super().process_view(request, protected_callback, callback_args, callback_kwargs)
        if response is not None:
            # Rejection occurs before the view's never_cache decorator can run.
            add_never_cache_headers(response)
        return response
