from django.contrib import admin
from django.db.models import F
from django.utils import timezone


class SubscriptionWindowFilter(admin.SimpleListFilter):
    title = "وضعیت دوره"
    parameter_name = "period_state"

    def lookups(self, request, model_admin):
        return [("active", "فعال"), ("expired", "منقضی"), ("future", "آینده")]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "active":
            return queryset.filter(starts_at__lte=now, ends_at__gt=now)
        if self.value() == "expired":
            return queryset.filter(ends_at__lte=now)
        if self.value() == "future":
            return queryset.filter(starts_at__gt=now)
        return queryset


class SyncStatusFilter(admin.SimpleListFilter):
    title = "وضعیت اعمال در محصول"
    parameter_name = "sync_state"

    def lookups(self, request, model_admin):
        return [("pending", "عقب‌مانده"), ("current", "همگام")]

    def queryset(self, request, queryset):
        if self.value() == "pending":
            return queryset.filter(applied_revision__lt=F("revision"))
        if self.value() == "current":
            return queryset.filter(applied_revision=F("revision"))
        return queryset
