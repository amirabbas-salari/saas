from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group

from config.admin import register_records

from . import models
from .models import User


class SuperuserWritesMixin:
    """Staff model permissions must not be a path to escalating global privileges."""

    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_delete_permission(request, obj)


@admin.register(User)
class PlatformUserAdmin(SuperuserWritesMixin, UserAdmin):
    list_display = ("username", "email", "is_active", "is_staff", "date_joined")
    search_fields = ("=id", "username", "email", "first_name", "last_name")
    readonly_fields = ("id", "is_active", "session_version", "date_joined", "last_login")
    fieldsets = UserAdmin.fieldsets + (("شناسه و نشست", {"fields": ("id", "session_version")}),)

    def get_fieldsets(self, request, obj=None):
        if not request.user.is_superuser:
            return (
                (
                    "حساب کاربر",
                    {
                        "fields": (
                            "id",
                            "username",
                            "first_name",
                            "last_name",
                            "email",
                            "is_active",
                            "is_staff",
                            "date_joined",
                            "last_login",
                        )
                    },
                ),
            )
        return super().get_fieldsets(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.unregister(Group)


@admin.register(Group)
class PlatformGroupAdmin(SuperuserWritesMixin, GroupAdmin):
    pass


register_records(
    models,
    {
        "SecurityEvent": {
            "list_display": ("id", "user", "kind", "created_at"),
            "list_filter": ("kind",),
            "search_fields": ("user__username",),
            "date_hierarchy": "created_at",
        },
    },
)
