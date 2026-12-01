# API v1 — foundation

Machine-readable OpenAPI: `GET /api/v1/schema/` (authenticated).
Schema is also generated/validated in CI; it is not a claim of a completed product API.
Business endpoints require an authenticated Django session. Health checks and the accounts
CSRF/login/logout endpoints allow anonymous callers; unsafe methods still enforce CSRF.
The accounts module is detailed in [accounts.md](accounts.md); organization-scoped access and
invitation-only enrollment are detailed in [organization-access.md](organization-access.md).
An identity without active membership can manage its account/accept invitations but cannot use business data.
Unsafe methods require a CSRF token; use a same-origin frontend/BFF, not browser localhost URLs.
No permissive CORS or cross-product cookie sharing is configured.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health/live/` | Process liveness |
| GET | `/health/ready/` | Database reachability (not migration / broker readiness) |
| GET | `/api/v1/accounts/csrf/` | Public CSRF bootstrap |
| POST | `/api/v1/accounts/login/` | Password login; CSRF required even for anonymous callers |
| POST | `/api/v1/accounts/logout/` | Idempotent current-session logout; CSRF required |
| GET, PATCH | `/api/v1/accounts/me/` | Current identity / edit first_name and last_name only |
| GET, PATCH | `/api/v1/me/` | Backward-compatible alias for accounts/me |
| POST | `/api/v1/accounts/password/change/` | Change password; preserve current session only |
| POST | `/api/v1/accounts/sessions/revoke-all/` | Invalidate all this user's Django sessions |
| GET | `/api/v1/accounts/security-events/` | Current user's security history |
| GET | `/api/v1/accounts/organizations/` | Own memberships, per-organization roles and effective permissions |
| GET | `/api/v1/organizations/` | List own organizations; public POST creation is disabled |
| GET | `/api/v1/organizations/{org}/` | Organization detail for active members |
| GET | `/api/v1/organizations/{org}/memberships/` | Requires members.view |
| GET, PUT | `/api/v1/organizations/{org}/memberships/{membership}/access/` | Replace role and granular overrides; access.manage + delegation checks |
| GET | `/api/v1/organizations/{org}/access-options/` | Permission catalog and role defaults; access.manage |
| GET | `/api/v1/organizations/{org}/sections/` | Own product sections/access; sections.view |
| PATCH | `/api/v1/organizations/{org}/memberships/{membership}/` | Explicit role + active state |
| POST | `/api/v1/organizations/{org}/invitations/` | Invite existing user; one-time token |
| POST | `/api/v1/invitations/accept/` | Target user accepts token |
| GET | `/api/v1/products/` | Global catalog metadata; at least one active organization membership |
| GET | `/api/v1/organizations/{org}/grants/` | Requires seats.view; includes inactive entitlements |
| GET | `/api/v1/organizations/{org}/grants/{grant}/seats/` | Requires seats.view |
| PUT, DELETE | `/api/v1/organizations/{org}/grants/{grant}/seats/{user}/` | Idempotent assign/release; requires seats.manage |
| GET | `/api/v1/organizations/{org}/audit/` | Requires audit.view |

Organization creation is administrative-only via `provision_organization`; authenticated public POST returns 405.
PATCH membership requires both `{"role": "member", "is_active": false}` and members.manage;
role changes additionally require access.manage. Reactivation requires a fresh invitation, not PATCH.
Issue invitation (members.invite): `{"user_id": "<existing-user-uuid>"}`.
Accept invitation: `{"token": "<one-time-token>"}`; do not put tokens in query strings.
Invitation issuance returns `id`, `token`, `expires_at`; it does NOT send an email.
Seat PUT/DELETE use path IDs, no request body. PUT returns 200 on first/repeated assignment;
DELETE returns 204 even when that user's assignment is already absent.
Invitations and organization creation do not allocate seats.

The sections endpoint is an unpaginated product array. Other paginated lists use DRF's `{count, next, previous, results}` envelope (50 per page).
UUIDs are strings over the wire; dates are UTC ISO-8601.
No API to mark payments successful, mint grants or bypass product permissions exists.
Provisioning/revocation are trusted internal services pending billing integration.

## Errors

- 400: serializer validation; field-keyed DRF errors.
- 403: missing session (SessionAuthentication uses 403), failed CSRF or insufficient role.
- 404: unknown/out-of-scope tenant/resource/token or expired/used invitation.
- 409: domain conflict, e.g. `{"code": "seat_capacity_exceeded", "detail": "No seats available."}`.
- 429: accounts login attempt limit reached; `Retry-After` is included.

Invalid login credentials return the same 400 for missing/inactive users and wrong passwords.
See the accounts guide for CSRF token rotation and password/session behavior.

Other stable domain codes include `last_owner`, `already_member`, `inactive_entitlement`,
`reference_conflict`, `grant_exists`. The exception layer intentionally retains DRF validation
errors rather than claiming a uniform error envelope across all errors.

## Events

```json
{
  "event_id": "uuid",
  "type": "seat.assigned",
  "schema_version": 1,
  "organization_id": "uuid",
  "aggregate_version": 3,
  "occurred_at": "2026-11-30T00:00:00+00:00",
  "payload": {"target_id": "uuid", "grant_id": "uuid", "user_id": "uuid"}
}
```

Current types: `organization.created`, `membership.changed`, `invitation.created`,
`invitation.accepted`, `membership.access_changed`, `entitlement.provisioned`, `entitlement.revoked`, `seat.assigned`,
`seat.released`. These describe implemented foundation changes, not final HiFlow integration contracts.
Event versions are per organization, not per seat. No tokens/passwords are emitted.
No broker or externally callable introspection endpoint is wired yet.
