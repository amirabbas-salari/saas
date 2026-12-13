"Shared documentation defaults. This module never changes runtime authorization."

from drf_spectacular.openapi import AutoSchema
from rest_framework.permissions import AllowAny

from config.csrf import api_requires_csrf

ERROR_SCHEMA = {
    "type": "object",
    "description": (
        "Domain errors use code/detail; DRF errors use detail or field-keyed "
        "validation errors. "
        "Validation values can be nested objects or arrays."
    ),
    "additionalProperties": True,
    "properties": {"code": {"type": "string"}, "detail": {"type": "string"}},
}


def error_response(description, *, html=False, retry_after=False):
    content = {"application/json": {"schema": ERROR_SCHEMA}}
    if html:
        content["text/html"] = {"schema": {"type": "string"}}
    response = {"description": description, "content": content}
    if retry_after:
        response["headers"] = {
            "Retry-After": {
                "description": "Seconds to wait before attempting sign-in again.",
                "schema": {"type": "integer", "minimum": 1},
            }
        }
    return response


class PlatformAutoSchema(AutoSchema):
    def get_operation(self, path, path_regex, path_prefix, method, registry):
        operation = super().get_operation(path, path_regex, path_prefix, method, registry)
        if operation is None:
            return None
        requires_csrf = api_requires_csrf(type(self.view), method)
        public = any(isinstance(permission, AllowAny) for permission in self.view.get_permissions())
        responses = operation["responses"]
        if not public or requires_csrf:
            responses.setdefault(
                "403",
                error_response(
                    "Missing session, insufficient organization permission, or failed CSRF "
                    "validation. "
                    "Central CSRF middleware may return Django HTML instead of JSON.",
                    html=requires_csrf,
                ),
            )
        if getattr(self.view, "service_only", False):
            responses.setdefault(
                "429",
                error_response("Authenticated service request budget exhausted.", retry_after=True),
            )
            responses.setdefault(
                "401",
                error_response(
                    "Missing, invalid, expired or revoked service credential; HTTPS required."
                ),
            )
            responses["403"] = error_response(
                "Authenticated service lacks the required operation scope."
            )
        parameters = operation.get("parameters", [])
        if any(param["in"] == "path" or param["name"] == "page" for param in parameters):
            responses.setdefault(
                "404",
                error_response(
                    "Resource does not exist, is outside your active organization membership, "
                    "or the requested page is invalid."
                ),
            )
        if operation.get("requestBody"):
            responses.setdefault(
                "400", error_response("Invalid input; see field-keyed validation errors.")
            )
        for status, description in (
            getattr(self.view, "schema_errors", {}).get(method.lower(), {}).items()
        ):
            responses[str(status)] = error_response(description, retry_after=str(status) == "429")
        if requires_csrf:
            # Login/public signup opt out explicitly; other unsafe operations retain CSRF.
            alternatives = operation.get("security") or [{}]
            operation["security"] = [{**auth, "csrfAuth": []} for auth in alternatives]
        for parameter in parameters:
            if parameter["in"] == "path":
                parameter.setdefault(
                    "description",
                    {
                        "organization_id": "Organization scope; active membership required.",
                        "membership_id": "Membership belonging to the organization in this URL.",
                        "grant_id": "Entitlement belonging to the organization in this URL.",
                        "user_id": "Central user UUID.",
                    }.get(parameter["name"], "UUID of the requested resource."),
                )
        if getattr(self.view, "service_only", False):
            if "404" in responses:
                responses["404"] = error_response(
                    "Organization not allowlisted, mapping missing or sync state not found."
                )
            for parameter in parameters:
                if parameter["in"] == "path" and parameter["name"] == "organization_id":
                    parameter["description"] = (
                        "Explicit organization allowlist of the authenticated product credential."
                    )
        return operation
