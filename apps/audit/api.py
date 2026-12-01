from drf_spectacular.utils import extend_schema, extend_schema_view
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


@extend_schema_view(
    get=extend_schema(
        tags=["Audit"],
        summary="List organization audit history",
        description=(
            "Requires audit.view in this organization; paginated, 50 per page. "
            "Tokens and passwords are not included."
        ),
    ),
)
class AuditListView(ListAPIView):
    serializer_class = AuditSerializer

    def get_queryset(self):
        org_id = self.kwargs["organization_id"]
        membership_for(
            user=self.request.user, organization_id=org_id, permission=PlatformPermission.AUDIT_VIEW
        )
        return AuditEntry.objects.filter(organization_id=org_id)
