from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class PlatformUserAdmin(UserAdmin):
    # Global deactivation needs an explicit multi-organization lifecycle use case.
    # Do not bypass last-owner protections through a generic admin checkbox.
    readonly_fields = ("is_active", "session_version")

    def has_delete_permission(self, request, obj=None):
        return False
