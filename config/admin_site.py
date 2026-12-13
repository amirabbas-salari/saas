"""Central operator UI. Tenant authority is still enforced by the domain services."""

from django.contrib.admin import AdminSite
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters


class PlatformAdminSite(AdminSite):
    site_header = "مدیریت پلتفرم"
    site_title = "پنل مدیریت پلتفرم"
    index_title = "نمای کلی عملیات"
    site_url = "/api/docs/"
    index_template = "admin/platform_index.html"
    empty_value_display = "—"

    def get_app_list(self, request, app_label=None):
        from config.admin_labels import APP_LABELS, MODEL_LABELS

        apps = super().get_app_list(request, app_label)
        for app in apps:
            app["name"] = APP_LABELS.get(app["app_label"], app["name"])
            for model in app["models"]:
                model["name"] = MODEL_LABELS.get(model["object_name"], model["name"])
        return apps

    def get_urls(self):
        return [
            path("operations/", self.admin_view(self.operations), name="platform_operations"),
            path(
                "operations/<slug:operation>/",
                self.admin_view(self.operation),
                name="platform_operation",
            ),
        ] + super().get_urls()

    def each_context(self, request):
        context = super().each_context(request)
        context["operations_url"] = reverse(f"{self.name}:platform_operations")
        return context

    def index(self, request, extra_context=None):
        from apps.billing.models import Order, PaymentAuthorization, Subscription
        from apps.integrations.models import OutboxEvent, ProductEntitlementSync, ProductSignal
        from apps.organizations.models import Organization

        now = timezone.now()
        cards = []
        # Never run a count or disclose global totals without the corresponding view permission.
        metrics = [
            (Organization, "سازمان‌ها", Organization.objects.all(), {}),
            (
                Order,
                "سفارش‌های منتظر پرداخت",
                Order.objects.filter(status="pending"),
                {"status__exact": "pending"},
            ),
            (
                PaymentAuthorization,
                "پرداخت تأییدشده؛ منتظر ثبت",
                PaymentAuthorization.objects.filter(applied_at=None),
                {"applied_at__isnull": "True"},
            ),
            (
                Subscription,
                "اشتراک فعال",
                Subscription.objects.filter(starts_at__lte=now, ends_at__gt=now),
                {"period_state": "active"},
            ),
            (
                ProductEntitlementSync,
                "همگام‌سازی عقب‌مانده",
                ProductEntitlementSync.objects.filter(applied_revision__lt=F("revision")),
                {"sync_state": "pending"},
            ),
            (
                ProductSignal,
                "سیگنال ناموفق",
                ProductSignal.objects.filter(failed_at__isnull=False),
                {"failed_at__isnull": "False"},
            ),
            (
                OutboxEvent,
                "رویداد ناموفق",
                OutboxEvent.objects.filter(failed_at__isnull=False),
                {"failed_at__isnull": "False"},
            ),
        ]
        from urllib.parse import urlencode

        for model, label, queryset, filters in metrics:
            opts = model._meta
            model_admin = self._registry.get(model)
            if model_admin and model_admin.has_view_permission(request):
                url = reverse(f"{self.name}:{opts.app_label}_{opts.model_name}_changelist")
                if filters:
                    url += "?" + urlencode(filters)
                cards.append({"label": label, "value": queryset.count(), "url": url})
        return super().index(request, {**(extra_context or {}), "metric_cards": cards})

    def operations(self, request):
        from apps.controlplane.admin_operations import OPERATIONS

        operations = [
            {"name": key, "title": item.title, "description": item.description}
            for key, item in OPERATIONS.items()
            if item.allowed(request.user)
        ]
        return TemplateResponse(
            request,
            "admin/platform_operations.html",
            {
                **self.each_context(request),
                "title": "عملیات کنترل‌شده",
                "operations": operations,
            },
        )

    @method_decorator(sensitive_post_parameters())
    def operation(self, request, operation):
        from django.contrib import messages
        from django.contrib.admin.models import CHANGE, LogEntry
        from django.http import Http404, HttpResponseRedirect
        from rest_framework.exceptions import APIException

        from apps.controlplane.admin_operations import OPERATIONS
        from config.exceptions import DomainError

        item = OPERATIONS.get(operation)
        if item is None:
            raise Http404
        if not item.allowed(request.user):
            raise PermissionDenied
        from django import forms

        initial = {}
        if request.method == "GET":
            for name, field in item.form.base_fields.items():
                if isinstance(field, forms.UUIDField) and name in request.GET:
                    try:
                        initial[name] = field.clean(request.GET[name])
                    except forms.ValidationError:
                        pass
        form = item.form(request.POST if request.method == "POST" else None, initial=initial)
        if request.method == "POST" and form.is_valid():
            try:
                item.run(request.user, form.cleaned_data)
            except DomainError as exc:
                form.add_error(None, f"عملیات انجام نشد: {exc.code}")
            except (APIException, Http404, PermissionDenied):
                form.add_error(None, "عملیات مجاز نیست یا رکورد/دسترسی معتبر یافت نشد.")
            else:
                # Domain writers supply the detailed history. Never log form values or secrets.
                LogEntry.objects.log_actions(
                    user_id=request.user.pk,
                    queryset=[request.user],
                    action_flag=CHANGE,
                    change_message=f"Controlled operation: {operation}",
                    single_object=True,
                )
                messages.success(request, "عملیات با موفقیت انجام شد.")
                return HttpResponseRedirect(reverse(f"{self.name}:platform_operations"))
        return TemplateResponse(
            request,
            "admin/platform_operation.html",
            {
                **self.each_context(request),
                "title": item.title,
                "description": item.description,
                "form": form,
                "media": form.media,
            },
        )
