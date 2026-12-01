from rest_framework import serializers
from rest_framework.generics import ListAPIView

from apps.organizations.policy import PlatformPermission
from apps.organizations.selectors import membership_for

from .models import AuditEntry


class AuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEntry
        fields = ["id", "actor_id", "action", "target_id", "metadata", "created_at"]
        read_only_fields = fields


class AuditListView(ListAPIView):
    serializer_class = AuditSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(
            user=self.request.user, organization_id=org_id, permission=PlatformPermission.AUDIT_VIEW
        )
        return AuditEntry.objects.filter(organization_id=org_id)
