from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import SpectacularSwaggerView


@method_decorator(never_cache, name="dispatch")
@method_decorator(login_required(login_url=reverse_lazy("rest_framework:login")), name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class SwaggerUIView(SpectacularSwaggerView):
    template_name = "api/swagger_ui.html"
    template_name_js = "api/swagger_ui.js"

    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response.data["csrf_cookie_name"] = settings.CSRF_COOKIE_NAME
        return response
