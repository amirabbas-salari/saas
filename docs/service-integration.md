# اتصال سرویس مستقل — مرحلهٔ اول: اعتماد backend و آداپتور entitlement

> **تکمیل قرارداد مالی:** [تأیید دوطرفهٔ مرکز / HiFlow](delegated-payment-verification.md).
> scope جدید `billing.verify_payment` و grant صریح ادمین مالی لازم‌اند؛ `billing.write`
> مجوز تأیید واریز نیست. این قرارداد، محدودیت‌های تاریخیِ تأیید فقط از مرکز را جایگزین می‌کند.


> نسخهٔ اتصال فعلی: [راهنمای نهایی HiFlow با پرداخت دستی و provisioning](hiflow-connection-runbook.md).
> بخش‌های تاریخی این سند دربارهٔ نبود provisioning، رسید یا adapter با این راهنما تکمیل می‌شوند.

وضعیت: سمت پلتفرم پیاده شده و با درخواست‌های واقعی DRF و PostgreSQL موقت تست شده است.
**HiFlow، SSO، provisioning شبکه‌ای، checkout، رسید پرداخت و فعال‌سازی محلی با ثبت مؤخر
پیاده‌سازی نشده‌اند.** این مرحله فقط اپ integrations را تکمیل می‌کند؛ Billing همچنان دستی IRR است.
APIهای قبلی و شناسه‌ها/پاسخ‌های آن‌ها تغییر نکرده‌اند. چهار مسیر/چهار عملیات جدید افزوده شده؛
کل schema اکنون **۶۶ مسیر / ۷۹ عملیات** دارد. Swagger عمومی `/api/docs` و schema عمومی
`/api/v1/schema/` هستند؛ هیچ مسیر قبلی برای تخصیص کاربر محصول احیا نشده است.

## ۱. مرز اعتماد

- ServiceCredential یک principal مستقل backend است؛ نه User، نه session مرورگر و نه SSO.
- توکن opaque است، نه JWT/OAuth/OIDC؛ issuer/audience/JWKS یا refresh token ندارد.
- قالب آن `svc1.<public credential UUID>.<256-bit random secret>` است. فقط SHA-256 کل توکن
  ذخیره می‌شود؛ secret بازیابی‌پذیر نیست. UUID به‌تنهایی هیچ اختیاری ندارد.
- credential به **یک محصول**، **۱ تا ۱۰۰ سازمان صریحاً مجاز** و scopeهای منتخب محدود است.
- سازمان‌ها باید قبلاً OrganizationServiceIdentity واقعی همان محصول داشته باشند؛ issuance
  mapping یا حساب remote نمی‌سازد. proof صحت mapping همچنان با فرایند اپراتوری موجود است.
- product_id از credential معتبر گرفته می‌شود؛ نه URL، body یا query مرورگر.
- TTL پیش‌فرض ۲۴ ساعت، بازهٔ مجاز ۱ تا ۷۲۰ ساعت؛ انقضا و revoke در هر درخواست کنترل می‌شوند.
- scopes/allowlist پس از صدور از API قابل ویرایش نیستند؛ برای تغییر، credential جدید صادر و قبلی
  revoke شود. هم‌پوشانی کوتاه برای rotation ممکن است. هیچ credential خودکار در migration ساخته نمی‌شود.
- حذف دسترسی اپراتور صادرکننده به‌تنهایی credential مستقل را باطل نمی‌کند؛ offboarding باید
  فهرست credentialهای صادرشده را نیز بررسی و revoke کند. ابطال آن نشست کاربران را تغییر نمی‌دهد.
- اعتبار و scope یک بار دیگر در تراکنش زیر قفل credential بررسی می‌شوند. revoke با عملیات
  درحال‌اجرا serialize می‌شود؛ عملیاتی که قبل از revoke مجاز شده ممکن است پیش از تکمیل revoke
  commit شود، ولی عملیات بعدی رد می‌شود. قفل credential پیش از قفل Organization است.
  عملیات یک credential در DB سریالی می‌شوند؛ برای بار بالا partition و load-test لازم است؛
  این طراحی ادعای ظرفیت نامحدود یا بدون contention ندارد.
- هیچ viewای SessionAuthentication ندارد؛ session، staff، superuser و CSRF token جای credential
  را نمی‌گیرند. همچنین service credential روی APIهای session-based کاربران معتبر نیست.
- HTTPS الزامی است؛ Host/TLS termination و trusted proxy باید توسط استقرار تنظیم شوند.
  X-Forwarded-Proto دلخواه پذیرفته نمی‌شود. کلیدها را در مرورگر قرار ندهید؛ CORS باز نشده است.

## ۲. صدور، ابطال و audit

فقط staff فعال دارای `integrations.manage_service_credentials` می‌تواند صادر/باطل کند.
این permission مستقل از `integrations.manage_service_identities` و نقش owner سازمان است.
ابزارهای shell اپراتوری هستند؛ `--operator` مدرک احراز هویت صاحب shell نیست.

ابتدا backup و migration طبق رویهٔ استقرار؛ migration جدید:
`integrations/0005_servicecredential_servicecredentialaudit_and_more`.
تمام mappingها و کاربران قبلی حفظ می‌شوند. migration دادهٔ واقعی HiFlow یا credential نمی‌سازد.

نمونهٔ فرمان با متغیرهای واقعی محیط اپراتوری (مقادیر secret در مستندات نیست):

```bash
python manage.py issue_service_credential \
  --operator "$OPERATOR_USERNAME" \
  --product "$PRODUCT_ID" \
  --organization "$ORGANIZATION_ID" \
  --scope identities.read \
  --scope entitlements.read \
  --scope entitlements.ack \
  --ttl-hours 24
```

`--organization` و `--scope` قابل تکرارند؛ duplicate رد می‌شود. scopeهای مجاز دقیقاً سه مقدار
بالا هستند. اصل حداقل اختیار را رعایت کنید؛ برای worker فقط scopeهای لازم را بدهید.
**stdout این فرمان secret است و فقط یک بار چاپ می‌شود**؛ از ترمینال امن/مسیر مورداعتماد secret
manager استفاده کنید. در CI عمومی، transcript اشتراکی یا log جمع‌آوری‌شونده اجرا نکنید.
شناسهٔ credential و زمان انقضا، بدون secret، در stderr چاپ می‌شوند. این مرحله vault خودکار ندارد.

```bash
python manage.py revoke_service_credential \
  --operator "$OPERATOR_USERNAME" --credential "$CREDENTIAL_ID"
```

revoke تکراری no-op است؛ audit تکراری نمی‌سازد. ServiceCredentialAudit صدور/ابطال را در همان
تراکنش، با actor، زمان و metadata محدودِ scopes/org IDs/expiry ثبت می‌کند؛ توکن در audit نیست.
مدل‌ها در Django Admin قابل ویرایش نیستند. DB و shell دسترسی trusted دارند؛ audit tamper-proof نیست.
ورودی نادرست/اختیار ناکافی/شکست audit، صدور و ابطال نیمه‌کاره نمی‌سازد. در صورت از دست رفتن
stdout پس از commit، credential را revoke و جایگزین کنید؛ فرمان issue idempotent نیست و هر بار
credential جدید می‌سازد. خطای CLI فقط نام کلاس خطا را نمایش می‌دهد.

## ۳. APIهای جدید

پیشوند:
`/api/v1/service/organizations/{organization_id}`

همهٔ درخواست‌ها:
- HTTPS + هدر Authorization با scheme برابر Bearer و secret صادرشده از CLI؛
- هیچ product_id یا credential در URL، body، query، cookie یا log نباشد؛
- query parameter پشتیبانی نمی‌شود؛ پاسخ‌ها و خطاها no-store؛
- عملیات خارج از این چهار قرارداد پشتیبانی نمی‌شود.

| Method / suffix | scope | نتیجه |
| --- | --- | --- |
| GET `/identity/` | `identities.read` | نگاشت موجود سازمان همین محصول |
| GET `/users/{user_id}/identity/` | `identities.read` | نگاشت کاربر فعال و عضو فعال همین سازمان/محصول |
| GET `/entitlements/` | `entitlements.read` | `{snapshot, digest}` دقیق قرارداد تجاری |
| POST `/entitlements/ack/` | `entitlements.ack` | اعمال revision/digest دقیق؛ 204 بدون بدنه |

### GET identity سازمان

```text
{ product_id, platform_organization_id, service_organization_id }
```

### GET identity کاربر

خروجی بالا به‌علاوهٔ `platform_user_id`, `service_user_id`؛ بدون ایمیل، نام، رمز یا permission
کاربر. `user_id` شناسهٔ UUID مرکزی است، نه ایمیل یا external ID. کاربر بدون mapping همان محصول،
حساب غیرفعال یا عضویت غیرفعال 404 است. این endpoint فهرست/snapshot اعضا نیست و reverse lookup
سراسری یا write/bind API هم نیست. پاسخ مجوز منبع و تخصیص قابلیت HiFlow را اثبات نمی‌کند.

### GET entitlement

از تابع موجود `export_product_entitlements` استفاده می‌کند؛ payload و hash آن تغییر نکرده‌اند.
[قرارداد دقیق snapshot](commercial-boundary.md) مرجع است:

- full replace، schema_version=1، revision مستقل org/product؛
- features شامل آینده/منقضی/revoked، مرتب با platform_feature_id؛
- `[starts_at, ends_at)` و revoke مقدم؛ نبود feature یعنی نبود license، نه حذف داده؛
- service org/feature mapping واقعی لازم؛ state ناموجود 404، mapping ناقص 409؛
- export، exported_revision/digest را ثبت می‌کند ولی applied_revision را تغییر نمی‌دهد؛
- رشته‌های زمان دقیق تابع export بدون reserialization زمانی برگردانده می‌شوند تا digest عوض نشود.

Hash: SHA-256 حاصل از Python
`json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()`.
SHA-256 امضای پرداخت یا احراز اصالت مستقل فرستنده نیست؛ اصالت این پاسخ به HTTPS/credential متکی است.

### POST ack

```json
{"revision": 7, "digest": "<64 lowercase hexadecimal characters>"}
```

نمونه قالب است؛ digest باید واقعی و حاصل از snapshot دریافت‌شده باشد.
بدنه دقیقاً همین دو فیلد را می‌پذیرد؛ revision عدد صحیح JSON مثبت است، نه رشته/float/bool.
کاربر، محصول، زمان یا وضعیت موفقیت قابل انتخاب در body نیست.

فقط **پس از commit واقعی snapshot داخل DB محصول** فراخوانی شود. این API ادعای محصولِ
احرازشده را می‌پذیرد؛ پلتفرم DB remote را نمی‌بیند. product worker باید checkpoint و outbox
ack را با اعمال snapshot در یک تراکنش محلی ثبت کند؛ دریافت HTTP یا broker confirm کافی نیست.
ack دقیق تکراری 204؛ revision قدیمی/آینده یا digest نامنطبق 409 `stale_sync_ack`.
اگر desired revision جلو رفته، آخرین snapshot reconcile شود؛ ack قدیمی بی‌نهایت retry نشود.

### خطاها و retry

| وضعیت | معنی / اقدام |
| --- | --- |
| 400 | ورودی/پارامتر نامعتبر؛ درخواست را اصلاح کنید |
| 401 | credential غایب/نامعتبر/منقضی/باطل، یا HTTP ناامن؛ cookie fallback ندارد |
| 403 | scope کافی نیست؛ credential مناسب لازم است |
| 404 | سازمان خارج از allowlist، نگاشت یا sync state/کاربر مجاز موجود نیست |
| 409 `service_mapping_required` | رفع نگاشت واقعی لازم است؛ هیچ ID جعلی ساخته نمی‌شود |
| 409 `stale_sync_ack` | snapshot جدید را fetch و reconcile کنید |
| 5xx / timeout | وضعیت نامشخص؛ retry سقف‌دار با jitter و همان revision/digest |

خطاهای دامنه code/detail، خطاهای DRF detail یا field-keyed هستند. هیچ قالب خطای جدیدی به
APIهای قبلی تحمیل نشده است. credential منقضی را بی‌نهایت retry نکنید؛ rotation لازم است.

## ۴. CSRF و Swagger

سیاست همچنان مرکزی در settings/middleware است؛ خاموش‌سازی عمومی انجام نشده است.
فقط POST کلاس `ServiceEntitlementAckView` در `API_CSRF_EXEMPT_VIEWS` اضافه شده؛ دلیل:
header credential مستقل از cookie و authentication/permission مخصوص سرویس، بدون session fallback.
login/register استثناهای قبلی‌اند؛ سایر mutationهای کاربر از جمله logout، خرید، دعوت و ticket
همچنان CSRF می‌خواهند. اضافه‌شدن معافیت به معنی مجازبودن cookie برای این API نیست.

OpenAPI چهار عملیات را با `serviceBearer` معرفی می‌کند، نه cookieAuth/csrfAuth؛ endpointهای
قبلی همان security schema را حفظ کرده‌اند. 401/403/404/409 و schemaهای snapshot/ack مستندند.
هدر Authorization در exception reporter نیز redact می‌شود؛ reverse proxy/APM باید مستقلاً
از logکردن این header و secret stdout جلوگیری کنند. request-level audit و rate limit لبه،
secret manager و ممیزی دسترسی shell مسئولیت عملیاتی هستند و این تغییر آن‌ها را نصب نمی‌کند.

## ۵. مسیر استفادهٔ تیم HiFlow

1. ثبت مستقل mappingهای واقعی و projection قابلیت با ابزار اپراتوری قبلی.
2. صدور credential حداقلی برای orgهای pilot و نگهداری فقط در backend.
3. دریافت identity موجود؛ تطبیق با local IDs واقعی، نه ساخت binding از روی email.
4. دریافت snapshot و strict validation؛ enforce محلی tenant/زمان/ظرفیت/permission.
5. commit محلی entitlement + revision/digest + ack outbox.
6. POST ack پس از commit؛ retry امن و نمایش وضعیت sync.
7. fetch/reconciliation دوره‌ای توسط worker HiFlow (هنوز خود worker پیاده نشده است).

این مسیر به RabbitMQ یا session کاربر مرکزی وابسته نیست؛ RabbitMQ موجود بدون تغییر باقی
مانده و topology/handler scope‌شدهٔ HiFlow هنوز باید جدا طراحی شود. APIهای محصول و login مستقل
HiFlow لازم نیست برای مصرف این adapterها بازنویسی شوند.

## ۶. مرز این مرحله و کارهای باقی‌مانده

این تغییر قابلیت‌های زیر را **ایجاد نمی‌کند**:

- ساخت/claim حساب و سازمان از ادعای سرویس؛ binding دوطرفه یا SSO؛
- snapshot نسخه‌دار اعضا، lifecycle stream کاربر یا تعلیق سازمان؛
- checkout، درگاه، webhook یا رسید پرداخت معتبر و قابل بررسی مستقل؛
- فعال‌سازی محلی پس از پرداخت با ثبت مرکزی مؤخر؛
- API مصرف usage یا انتشار اعلان توسط backend محصول؛
- topology امن اختصاصی HiFlow، reconciliation خودکار، UI یا استقرار واقعی HiFlow.

مرحلهٔ بعد Billing باید تصمیم صریح دربارهٔ پرداخت دستی یا درگاه، سابقهٔ durable پرداخت،
proof، delegated purchase و precedence وضعیت محلی/مرکزی داشته باشد. snapshot فعلی را
بدون این قرارداد، برای پاک‌کردن provisional entitlement مبتنی بر پرداخت استفاده نکنید.
نقش/permissionهای کاربران محصول در هیچ‌کدام از این عملیات تغییر نمی‌کنند.

## ۷. rollout و rollback

- backup، اجرای migration در روند کنترل‌شدهٔ استقرار، سپس اعطای permission اپراتوری محدود؛
- TLS و trusted proxy درست، edge rate/connection limits و redaction لاگ الزامی؛
- pilot با orgهای موجود mapped؛ توکن به کاربران مرورگر یا مخزن frontend نرسد؛
- rotation با credential جدید و revoke قبلی؛ مقیاس هر credential حداکثر ۱۰۰ org است؛
  onboarding وسیع نیازمند سیاست credential/partition جداست، نه wildcard؛
- پیش از rollback: clientهای جدید را متوقف و credentialها را revoke کنید؛ rollback schema
  credentialها و audit جدید را حذف می‌کند. backup برای حفظ تاریخچه لازم است؛
- جدول/وضعیت entitlement قدیمی دست‌نخورده است، ولی ack واقعی ایجادشده نباید جعلی تلقی شود؛
  بازیابی با آخرین snapshot و reconciliation انجام شود. rollback نقش کاربری محصول را تغییر نمی‌دهد.

## ۸. نتیجهٔ اعتبارسنجی این مرحله

SQLite: **۱۰۲۰ passed / ۶۴ skipped**؛ PostgreSQL موقت واقعی: **۱۰۸۰ passed / ۴ skipped**.
دو تست رقابتی جدید روی PostgreSQL اجرا شدند؛ RabbitMQ زنده در این مرحله اجرا نشده است.
جزئیات و محدودیت‌ها در [verification](verification.md).
