# API v1 — current platform

> **تکمیل قرارداد مالی:** [تأیید دوطرفهٔ مرکز / HiFlow](delegated-payment-verification.md).
> scope جدید `billing.verify_payment` و grant صریح ادمین مالی لازم‌اند؛ `billing.write`
> مجوز تأیید واریز نیست. این قرارداد، محدودیت‌های تاریخیِ تأیید فقط از مرکز را جایگزین می‌کند.


Backend-only scoped service endpoints are documented in [service integration](service-integration.md).
Current surface: **83 paths / 97 operations**; existing browser API contracts are unchanged.

Interactive Swagger UI: `GET /api/docs` (public; no login or redirect required).
`GET /api/docs/` is also supported; the old `/api/v1/docs/` route is removed.
Machine-readable OpenAPI: `GET /api/v1/schema/` (public; no login required).
Schema is also generated/validated in CI; it is not a claim of a completed product API.
Business endpoints require an authenticated Django session. Health checks and the accounts
CSRF/register/login/logout endpoints and invitation inspect/register allow anonymous callers; unsafe methods enforce CSRF except the public accounts login/register endpoints.
The accounts module is detailed in [accounts.md](accounts.md); organization-scoped access and
invitation-only enrollment are detailed in [organization-access.md](organization-access.md).
An identity without active membership can manage its account/accept invitations but cannot use business data.
Unsafe methods except public accounts login/register require a CSRF token; use a same-origin frontend/BFF, not browser localhost URLs.
No permissive CORS or cross-product cookie sharing is configured.

## Swagger UI

1. Open `/api/docs` on the application's own host; UI and schema are public, no login needed.
2. To execute protected APIs, sign in through the page's login link or the accounts login
   operation. A central superuser has no automatic organization bypass. Use the demo bootstrap
   described in README for tenant data; viewing docs never grants API permissions.
3. Select an operation, choose **Try it out**, fill path IDs/body, then **Execute**.
   The browser sends its HttpOnly Django session cookie automatically. Do not paste session
   cookies in Authorize, and do not use Bearer/JWT tokens: they are not supported here.
4. The page issues a CSRF cookie and the request interceptor reads the **current** cookie for
   every same-origin mutation. A login executed inside Swagger rotates this cookie; the next
   mutation automatically uses the replacement, not the token captured at page render.
   A manually supplied CSRF header in Authorize is replaced to avoid stale/duplicate headers.
   Safe requests do not send the CSRF header; cross-origin requests omit credentials and CSRF.
5. Logout/revoke-all ends access to protected APIs, but UI and schema remain available.
   Sign in again to resume protected operations. Password change preserves the caller's
   session; account endpoints do not require an existing organization membership.

Both schema and UI are public and non-cacheable. This exposes API documentation only, not
private account/organization data. Business API permissions and CSRF enforcement are unchanged.
All **49 API paths / 56 method operations**, including `/api/v1/me/` aliases and both health
checks, are documented. HTML `/admin/` and `/api-auth/` pages, automatic HEAD/OPTIONS, and the
schema/UI delivery routes are not business operations in OpenAPI.

Swagger assets are pinned with `drf-spectacular-sidecar` and served from local static files,
not a third-party CDN; the online schema validator is disabled. The implementation uses Django's
default readable CSRF cookie (not the HttpOnly session cookie). If the CSRF storage policy changes
to HttpOnly/session-backed tokens, update the interceptor and its tests to use the public CSRF
bootstrap endpoint's masked response instead of reading the cookie.

### Static assets in production

Development `runserver` serves the sidecar's assets through `django.contrib.staticfiles`.
Production Gunicorn does **not** serve static files. Run `python manage.py collectstatic --noinput`
with the production environment and publish `STATIC_ROOT` (`staticfiles/`) at `STATIC_URL`
(`/static/`) using your reverse proxy/static server on the same origin. This is a deployment
step, not something the current Dockerfile or Gunicorn performs automatically. No public CDN
or cross-origin schema host is needed.

### Contract for future APIs

Every new API route/method must have an explicit summary, description, tag, request serializer
(where applicable), success response/status, permission rules and relevant error responses.
Use `extend_schema` / `extend_schema_view` next to the view and `schema_errors` for domain errors
keyed by HTTP method/status. `config.openapi.PlatformAutoSchema` supplies shared session/CSRF
requirements and standard 400/403/404 response documentation; it does not change authorization.
Keep all API views under the existing `api/` or `health/` namespaces, or extend the coverage
collector if introducing a new API prefix.

`tests/test_openapi.py` resolves the URL tree independently of schema inclusion and compares
all API path/method pairs, including aliases. Thus silently excluding a new view from OpenAPI
fails the test. Update the explicit operation-count snapshot when intentionally adding routes.
It also validates tags, unique operation IDs, UUIDs, required PATCH fields, pagination, security,
no-body operations, local Swagger assets, session access and CSRF rotation. With Node.js installed,
it executes the actual rendered JavaScript interceptor against cookie rotation and external URLs;
CI installs Node.js explicitly. Run:

```bash
python manage.py spectacular --file /tmp/openapi.yaml --validate --fail-on-warn
pytest tests/test_openapi.py -q
```

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health/live/` | Process liveness |
| GET | `/health/ready/` | Database reachability (not migration / broker readiness) |
| GET | `/api/v1/accounts/csrf/` | Public CSRF bootstrap |
| POST | `/api/v1/accounts/register/` | Public username/password registration without CSRF; active ordinary user, no automatic login |
| GET | `/api/v1/accounts/service-identities/` | Current user mappings only, no self-binding |
| POST | `/api/v1/accounts/login/` | Password login without CSRF; returns a rotated token for subsequent protected writes |
| POST | `/api/v1/accounts/logout/` | Idempotent current-session logout; CSRF required |
| GET, PATCH | `/api/v1/accounts/me/` | Current identity / edit first_name and last_name only |
| GET, PATCH | `/api/v1/me/` | Backward-compatible alias for accounts/me |
| POST | `/api/v1/accounts/password/change/` | Change password; preserve current session only |
| POST | `/api/v1/accounts/sessions/revoke-all/` | Invalidate all this user's Django sessions |
| GET | `/api/v1/accounts/security-events/` | Current user's security history |
| GET | `/api/v1/accounts/organizations/` | Own memberships, per-organization roles and effective permissions |
| GET, POST | `/api/v1/organizations/` | List own organizations / create own organization with name + UUID idempotency_key |
| GET | `/api/v1/organizations/{org}/service-identities/` | Owner-only recorded organization-to-product identity mappings |
| GET | `/api/v1/organizations/{org}/` | Organization detail for active members |
| GET | `/api/v1/organizations/{org}/memberships/` | Requires members.view |
| GET, PUT | `/api/v1/organizations/{org}/memberships/{membership}/access/` | Replace role and granular overrides; access.manage + delegation checks |
| GET | `/api/v1/organizations/{org}/access-options/` | Permission catalog and role defaults; access.manage |
| GET | `/api/v1/organizations/{org}/sections/` | Organization license status only; sections.view |
| GET | `/api/v1/organizations/{org}/entitlement-sync/` | Owner-only blocked_mapping/pending/acknowledged revisions |
| PATCH | `/api/v1/organizations/{org}/memberships/{membership}/` | Explicit role + active state |
| GET, POST | `/api/v1/organizations/{org}/invitations/` | members.invite: list status / issue user-bound link, open link, or queued email |
| POST | `/api/v1/organizations/{org}/invitations/{invitation_id}/revoke/` | members.invite; idempotently revoke unaccepted invitation |
| POST | `/api/v1/invitations/inspect/` | Public + CSRF + IP budget; token in body, inspect without consuming |
| POST | `/api/v1/invitations/register/` | Public + CSRF + IP budget; atomically create ordinary user, member membership and consume invitation |
| POST | `/api/v1/invitations/accept/` | Signed-in user accepts valid link; user/email targets enforced |
| GET | `/api/v1/products/` | Global catalog metadata; at least one active organization membership |
| GET | `/api/v1/products/{product_id}/` | Product detail with nested features; same membership gate |
| GET | `/api/v1/products/{product_id}/features/` | Paginated product features; unknown product returns 404 |
| GET | `/api/v1/products/{product_id}/features/{feature_id}/` | Feature detail; parent/product mismatch returns 404 |
| GET | `/api/v1/organizations/{org}/grants/` | Requires entitlements.view; includes inactive entitlements |
| GET | `/api/v1/organizations/{org}/grants/{grant}/` | Requires entitlements.view; status and licensed_user_limit commercial capacity |
| GET | `/api/v1/organizations/{org}/feature-access/{feature}/` | Requires sections.view; organization commercial license, never user permission |
| GET | `/api/v1/organizations/{org}/billing/plans/` | Owner-only available immutable monthly IRR plans |
| GET, POST | `/api/v1/organizations/{org}/billing/orders/` | Owner-only history/create pending order; strict offer_id + idempotency_key |
| GET | `/api/v1/organizations/{org}/billing/orders/{order_id}/` | Owner-only same-tenant order and exact purchased period |
| POST | `/api/v1/organizations/{org}/billing/orders/{order_id}/cancel/` | Idempotent pending cancellation; paid orders cannot be refunded here |
| GET | `/api/v1/organizations/{org}/billing/subscriptions/` | Owner-only subscription periods/state; manual renewal |
| GET | `/api/v1/organizations/{org}/usage/products/{product_id}/wallet/` | Owner-only product credit snapshot; missing wallet 404 |
| GET | `/api/v1/organizations/{org}/usage/products/{product_id}/ledger/` | Owner-only paginated ledger, descending sequence; no private allocation reference |
| GET | `/api/v1/organizations/{org}/usage/products/{product_id}/reservations/` | Owner-only reservation history; effective expiry independent of cleanup |
| GET | `/api/v1/organizations/{org}/notifications/` | Current recipient's inbox only; optional unread=true/false |
| GET | `/api/v1/organizations/{org}/notifications/unread-count/` | My delivered unread count, excluding suppressed messages |
| GET, PUT | `/api/v1/organizations/{org}/notifications/preferences/` | My per-org activity preference; required administrative category cannot be disabled |
| GET | `/api/v1/organizations/{org}/notifications/{delivery_id}/` | My visible delivery; GET does not mark read |
| POST | `/api/v1/organizations/{org}/notifications/{delivery_id}/read/` | CSRF-protected idempotent read, no body |
| GET | `/api/v1/organizations/{org}/audit/` | Requires audit.view; exact action/actor/target, system-only and time filters |
| GET | `/api/v1/organizations/{org}/audit/{entry_id}/` | Read one same-tenant entry; safe metadata, no staff bypass |

Catalog metadata is read-only through HTTP. Central writes use the permission-gated, audited
`sync_catalog` management command, not tenant roles; see [catalog.md](catalog.md).

Organization self-service POST is enabled for active authenticated users; caller becomes owner.
`provision_organization` remains permission-gated for administrative creation. See [onboarding and identities](onboarding-and-identities.md).
PATCH membership requires both `{"role": "member", "is_active": false}` and members.manage;
role changes additionally require access.manage. Reactivation requires a fresh invitation, not PATCH.
Issue invitation (members.invite): `{"user_id":"<existing-user-uuid>"}` preserves the user-bound flow;
`{"delivery":"link"}` creates a deliberately transferable single-use signup/join link;
`{"email":"recipient@example.com","delivery":"email"}` queues email and returns NO token/link.
Email delivery requires configured SMTP/origin and scheduled mail worker; 201/queued is not sent.
Accept invitation: `{"token":"<one-time-token>"}` in POST body, never query strings.
Signup-and-join: POST `/api/v1/invitations/register/` with token, username, password,
password_confirm. Returns user + member membership atomically; does not log in automatically.
GET `/join/` is a public landing form, not a membership mutation; links carry token in fragment.
See [invitation onboarding, trust model, SMTP and rollout](invitation-onboarding.md).
Seat routes are retired (404); no central product-user assignment API remains.
Invitations and organization creation do not allocate seats.

The sections endpoint is an unpaginated product array. Other paginated lists use DRF's `{count, next, previous, results}` envelope (50 per page).
UUIDs are strings over the wire; dates are UTC ISO-8601.
No PUBLIC API to mark payments successful, mint grants or bypass product permissions exists.
[Billing](billing.md) supports operator-confirmed manual IRR settlement, not a gateway. Organization
owners create pending orders; amount/currency/paid state are server-controlled. One UTC Gregorian
calendar month is applied atomically after verified manual confirmation; early renewal starts at
the current end, lapsed renewal at confirmation. Plan changes/refunds/tax calculation are not implemented.
Provisioning/revocation remain internal services, with permission-gated operator wrappers and
`provision_entitlement` / `revoke_entitlement` commands. These never prove payment; see
[entitlements.md](entitlements.md) for central permissions, strict validation and replay behavior.
Grant detail and feature-access snapshots are non-cacheable organization license observations, not user authorization,
service introspection or resource authorization. All Entitlements responses use no-store.

Audit list filters and detail are documented in [audit.md](audit.md). Filters are strict and
combine with AND, after tenant authorization; unknown/duplicate/malformed parameters return 400.
Time bounds are timezone-aware: inclusive created_after, exclusive created_before. Numbered pages
are live, not export snapshots. Metadata is projected through a typed per-action allowlist; legacy
unknown/invalid fields are hidden, not erased from storage. All Audit responses use no-store.

## Errors

- 400: serializer validation; field-keyed DRF errors.
- 403: missing session (SessionAuthentication uses 403), failed CSRF or insufficient role.
- 404: unknown/out-of-scope tenant/resource/token or expired/used invitation.
- 409: domain conflict, e.g. `{"code": "reference_conflict", "detail": "Provision reference has different parameters."}`.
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
  "type": "commercial.entitlements_changed",
  "schema_version": 1,
  "organization_id": "uuid",
  "aggregate_version": 3,
  "occurred_at": "2026-11-30T00:00:00+00:00",
  "payload": {"target_id": "sync-state-uuid", "product_id": "product-uuid", "revision": 7}
}
```

Current types: `organization.created`, `membership.changed`, `invitation.created`,
`invitation.accepted`, `invitation.revoked`, `membership.access_changed`, `entitlement.provisioned`, `entitlement.revoked`,
`commercial.entitlements_changed`, `entitlement.extended`, `billing.order_created`, `billing.order_cancelled`,
`billing.payment_confirmed`. These describe implemented foundation changes, not final HiFlow integration contracts.
Event versions are per organization, not per seat. No tokens/passwords are emitted.
RabbitMQ transport and operator workers are implemented; see [integrations.md](integrations.md)
for confirms, bounded outbox retry, quarantine, controlled replay and ordered local consumers.
A real product handler and snapshot/reconciliation are not wired, and no public message-ingress
or introspection endpoint is exposed. No new HTTP route was added for the broker; the current
49 paths / 56 operations remain covered by Swagger. Local real-broker validation is pending CI.


## Product usage credits

[Usage/Credits](usage.md) provides product-isolated organization wallets with integer nonmonetary
credits. Only central operators allocate credits; only trusted in-process ProductConsumer callers
reserve/consume/release. There is NO public mutation API or independent service authentication yet.
Credit balance does not confer entitlement, seat or resource permission. The three GET reports above
require an active owner membership with no staff bypass; all responses are no-store. Wallet creation
is explicit on allocation. Reservations cease blocking immediately at expiration, regardless of cleanup.
Billing prices/subscriptions do not automatically allocate credits. Amounts are int64; JavaScript
clients must use lossless integer parsing beyond Number.MAX_SAFE_INTEGER.


## Private in-app notifications

[Notifications](notifications.md) is explicit trusted in-process creation only, with recipient/org
idempotency and per-org preferences. No public creation, email delivery or automatic event subscription.
Active membership is required, but no owner/staff role can see another recipient's messages. Plain text
must be escaped by the frontend. Opt-out suppresses only future new activity keys, not mandatory
administrative notices or already-delivered messages. Suppressed keys remain suppressed on retries.
All responses/errors are no-store; writes require CSRF. Message content is not copied to Audit/Outbox.

Public account registration is IP-rate-limited, does not require CSRF and does not log in automatically. Service mapping
GETs expose only the current user or owner-authorized organization. No public bind/rebind or
remote-service provisioning API exists. Purchases still require manual IRR operator confirmation.

## Breaking commercial-boundary update

Product owns feature definitions and all product user roles/permissions. Catalog returns
`description` and stable `service_feature_id`; new projections require the real product ID.
`licensed` means organization commercial right only; `product_authorization_required` is true.
`assigned`, `can_access`, `seats_used`, `seats_available` are removed. Grant/offer HTTP capacity
is `licensed_user_limit` (internal DB/CLI `seat_limit` retained). No central seat routes remain;
old seat helpers fail closed with 410. `seats.view` migrates to `entitlements.view`, legacy
`seats.manage` has no effect and is not accepted. Existing rows/history are preserved.
`entitlement-sync/` is read-only; no HTTP ack endpoint. Broker confirmation is not product apply.
See [the authoritative contract and rollout](commercial-boundary.md).


## به‌روزرسانی ابلاغیه رسمی

Notifications اکنون `official_notice` الزامی با اولویت بالا و پین تا خواندن دارد. مجوز
`notices.send` برای owner/admin پیش‌فرض و برای سایر اعضا قابل اعطا با override است؛ همان مجوز
فقط گزارش خواندن ابلاغیه‌های سازمان را باز می‌کند، نه صندوق خصوصی دیگران. API انتشار و
گزارش زیر `/api/v1/organizations/{organization_id}/notices/` است؛ جزئیات، حدود audience،
idempotency و rollback در [قرارداد Notifications](notifications.md). رویداد `notice.sent`
فقط recipient_count دارد؛ consumer allowlist باید به‌روز باشد. read اثبات حقوقی نیست.


## اعلان زنده، انتشار سرویس و حاکمیت

WebSocket read-only با session و Origin هم‌مبدأ برای صندوق خود کاربر اضافه شد؛ ASGI/Daphne
لازم است و فرانت‌اند به RabbitMQ وصل نمی‌شود. API انتشار category عادی/رسمی، ارسال به
کاربران mapped سرویس، access سازمانی در me، انتقال مالکیت در دو سطح و تعیین مدیر سرویس
در سطح سازمان/سراسری پیاده شده‌اند. هیچ permission داخلی HiFlow یا SSO ایجاد نشده است.
قرارداد فعلی و محدودیت‌های sampling/سقف audience/rollout در
[اعلان زنده و حاکمیت](realtime-and-governance.md) بر اشاره‌های تاریخی نبود WebSocket مقدم است.


### CSRF exception: public password login and signup

Only POST /api/v1/accounts/login/ and POST /api/v1/accounts/register/ omit CSRF enforcement
and the OpenAPI csrfAuth requirement, including when an existing session cookie is present.
No new CORS policy is enabled. CSRF Origin rejection no longer protects these two endpoints;
this explicitly accepts the login-CSRF risk. Login still returns csrf_token and rotates the
cookie for later writes. Invitation signup, logout, other mutations and HTML login/admin
remain protected. The CSRF bootstrap endpoint is retained, but is not a prerequisite for
public password login/signup.


### Central CSRF policy

API CSRF enforcement now lives in `config.csrf.PlatformCsrfViewMiddleware`, replacing the plain
Django CsrfViewMiddleware at the same point after SessionMiddleware. Unlike the plain middleware,
it also protects DRF anonymous unsafe requests. API views no longer use csrf_protect decorators
or per-view CSRF schema flags. `API_CSRF_EXEMPT_VIEWS` in settings is the shared runtime/OpenAPI
policy; it currently exempts only POST on the public accounts LoginView and RegisterView. An
empty mapping protects those too. New DRF views are protected by default. Safe HTTP methods
and ordinary HTML CSRF behavior are unchanged. Clients still send X-CSRFToken for protected writes;
central middleware does not automatically attach it. CSRF failures may be HTML 403 before the view
runs and are no-store for APIs. See accounts.md for configuration and system-check guards.


## دسته‌های اعلان و تیکت WebSocket

`GET /api/v1/organizations/{organization_id}/notifications/categories/` برای metadata دسته‌ها
و `POST /api/v1/organizations/{organization_id}/notifications/ws-ticket/` برای تیکت
یک‌بارمصرف مقید به نشست/کاربر/سازمان/Origin اضافه شدند. صدور با session+CSRF و handshake
با subprotocol notifications.ticket.v1 و اولین پیام authenticate انجام می‌شود؛ URL تیکت ندارد.
قرارداد، نمونه پاسخ و اتصال فرانت‌اند، حدود و migration در [مستندات تیکت](notification-metadata-and-tickets.md).

Manual-payment / federation connection release: [runbook](hiflow-connection-runbook.md).
