from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.generics import ListAPIView, RetrieveAPIView

from .selectors import entries_for, entry_for, filter_entries
from .serializers import AuditFilterSerializer, AuditSerializer, parse_filters


@extend_schema_view(
    get=extend_schema(
        tags=["Audit"],
        summary="List and filter organization audit history",
        description=(
            "Requires active membership and audit.view in this organization; no staff or central "
            "operator bypass. Paginated, 50 per page, ordered by created_at descending then UUID "
            "ascending. Exact action/actor/target and timezone-aware time bounds combine with AND. "
            "created_after is inclusive; created_before exclusive. Unknown query parameters, "
            "duplicates and invalid filters return 400 AFTER tenant authorization. Well-formed "
            "unknown actor/target/action filters return an empty list, not resource lookup. "
            "No free-text metadata search, arbitrary ordering or organization override. Metadata "
            "is allowlisted; tokens/passwords/request bodies are not returned. Non-cacheable; "
            "numbered pages are live observations, not an immutable export snapshot."
        ),
        parameters=[AuditFilterSerializer],
    ),
)
@method_decorator(never_cache, name="dispatch")
class AuditListView(ListAPIView):
    serializer_class = AuditSerializer
    schema_errors = {
        "get": {400: "Invalid, duplicate or unknown query parameters; field-keyed errors."}
    }

    def get_queryset(self):
        queryset = entries_for(
            user=self.request.user, organization_id=self.kwargs["organization_id"]
        )
        return filter_entries(queryset, filters=parse_filters(self.request.query_params))


@extend_schema_view(
    get=extend_schema(
        tags=["Audit"],
        summary="Read an organization audit entry",
        description=(
            "Requires active membership and audit.view in this organization; no staff bypass. "
            "Unknown or cross-organization entry IDs return 404. Same safe metadata projection "
            "as the list; no actor profile, email, credentials or internal outbox status. "
            "Read-only and non-cacheable; no API to create, update or delete audit entries."
        ),
    ),
)
@method_decorator(never_cache, name="dispatch")
class AuditDetailView(RetrieveAPIView):
    serializer_class = AuditSerializer

    def get_object(self):
        entry = entry_for(
            user=self.request.user,
            organization_id=self.kwargs["organization_id"],
            entry_id=self.kwargs["entry_id"],
        )
        self.check_object_permissions(self.request, entry)
        return entry
