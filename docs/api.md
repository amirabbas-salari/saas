# API v1 — foundation

Machine-readable OpenAPI: `GET /api/v1/schema/` (authenticated).
Schema is also generated/validated in CI; it is not a claim of a completed product API.
All endpoints except health checks require an authenticated Django session.
Unsafe methods require a CSRF token; use a same-origin frontend/BFF, not browser localhost URLs.
No permissive CORS or cross-product cookie sharing is configured.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health/live/` | Process liveness |
| GET | `/health/ready/` | Database reachability (not migration / broker readiness) |
| GET | `/api/v1/me/` | Current central identity; no email/password exposed |
| GET, POST | `/api/v1/organizations/` | List active memberships / create with owner |
| GET | `/api/v1/organizations/{org}/` | Organization detail for active members |
| GET | `/api/v1/organizations/{org}/memberships/` | Manager-only member list |
| PATCH | `/api/v1/organizations/{org}/memberships/{membership}/` | Explicit role + active state |
| POST | `/api/v1/organizations/{org}/invitations/` | Invite existing user; one-time token |
| POST | `/api/v1/invitations/accept/` | Target user accepts token |
| GET | `/api/v1/products/` | Catalog with nested features |
| GET | `/api/v1/organizations/{org}/grants/` | Manager-only entitlements, including inactive |
| GET | `/api/v1/organizations/{org}/grants/{grant}/seats/` | Manager-only assignments |
| PUT, DELETE | `/api/v1/organizations/{org}/grants/{grant}/seats/{user}/` | Idempotent assign/release |
| GET | `/api/v1/organizations/{org}/audit/` | Manager-only change log |

Create organization: `{"name": "Acme"}`.
PATCH membership requires both `{"role": "member", "is_active": false}`.
Issue invitation: `{"user_id": "<existing-user-uuid>"}`.
Accept invitation: `{"token": "<one-time-token>"}`; do not put tokens in query strings.
Invitation issuance returns `id`, `token`, `expires_at`; it does NOT send an email.
Seat PUT/DELETE use path IDs, no request body. PUT returns 200 on first/repeated assignment;
DELETE returns 204 even when that user's assignment is already absent.
Invitations and organization creation do not allocate seats.

Paginated lists use DRF's `{count, next, previous, results}` envelope (50 per page).
UUIDs are strings over the wire; dates are UTC ISO-8601.
No API to mark payments successful, mint grants or bypass product permissions exists.
Provisioning/revocation are trusted internal services pending billing integration.

## Errors

- 400: serializer validation; field-keyed DRF errors.
- 403: missing session (SessionAuthentication uses 403), failed CSRF or insufficient role.
- 404: unknown/out-of-scope tenant/resource/token or expired/used invitation.
- 409: domain conflict, e.g. `{"code": "seat_capacity_exceeded", "detail": "No seats available."}`.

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
`invitation.accepted`, `entitlement.provisioned`, `entitlement.revoked`, `seat.assigned`,
`seat.released`. These describe implemented foundation changes, not final HiFlow integration contracts.
Event versions are per organization, not per seat. No tokens/passwords are emitted.
No broker or externally callable introspection endpoint is wired yet.
