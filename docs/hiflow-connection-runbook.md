# نسخهٔ اتصال HiFlow — پرداخت دستی + هویت فدره‌شده، قرارداد v1

> **تکمیل قرارداد مالی:** [تأیید دوطرفهٔ مرکز / HiFlow](delegated-payment-verification.md).
> scope جدید `billing.verify_payment` و grant صریح ادمین مالی لازم‌اند؛ `billing.write`
> مجوز تأیید واریز نیست. این قرارداد، محدودیت‌های تاریخیِ تأیید فقط از مرکز را جایگزین می‌کند.


بستهٔ تحویل به تیم محصول (نمونهٔ AMQP، digest و چک‌لیست staging):
[HiFlow integration handoff](hiflow-integration-handoff.md).

این راهنما مرجع تحویل فعلی است و بر بخش‌های تاریخی «هنوز وجود ندارد» در گزارش‌های قبلی مقدم است.
کد سمت پلتفرم، migrationها، OpenAPI و تست‌ها آماده‌اند؛ **استقرار production، تنظیم secrets،
اجرای migration عملیاتی، تغییر کد خود HiFlow و تأیید E2E دو سرویس انجام نشده‌اند**.
SSO و درگاه آنلاین عمداً در دامنه نیستند: انتخاب کاربر پرداخت دستی و ساخت هویت از طریق HiFlow است.

## ۱. رفتار نهایی و مرز اعتماد

- HiFlow همچنان با login مستقل خود کار می‌کند؛ رمز محلی به پلتفرم منتقل نمی‌شود.
- backend مورداعتماد محصول با credential به APIهای `/api/v1/service/` متصل می‌شود؛ secret در مرورگر نیست.
- subject واقعی و پایدار HiFlow در scope محصول به کاربر مرکزی جدید با UUID و **رمز غیرقابل استفاده** نگاشت می‌شود.
  این ساخت حساب، session مرکزی یا امکان login مستقیم username/password برای آن حساب ایجاد نمی‌کند.
- هویت مرکزی موجود با email/موبایل/نام مشابه claim نمی‌شود. اتصال حساب موجود فقط از فرایند
  اپراتوری تأییدشدهٔ قبلی است؛ merge و account linking خودکار اینجا وجود ندارد.
- سازمان جدید owner مرکزی مشخص و mapping واقعی دارد؛ owner از user قبلاً mapped می‌آید.
  این مالکیت مرکزی، permission یا نقش جدید در HiFlow نمی‌سازد.
- کاربر فقط اگر مالک فعال مرکزی سازمان باشد می‌تواند از مسیر delegated سفارش بسازد؛ backend
  HiFlow باید service_user_id را از نشست معتبر خودش تعیین کند، نه body دلخواه مرورگر.
- قیمت/ارز/پلن/دوره از سرور می‌آیند. ثبت سفارش یا ادعای پرداخت مرورگر، اشتراک فعال نمی‌کند.
- اپراتور مجاز پس از بررسی مستقل تسویهٔ واقعی، تأیید پایدار و رسید امضاشده ایجاد می‌کند.
- ثبت اشتراک/grantها **تراکنش دوم** است؛ شکست آن، رسید پرداخت تأییدشده را حذف نمی‌کند.
- HiFlow با رسید معتبر می‌تواند entitlement محلی را برای همان دوره برقرار کند و ثبت مرکزی را retry کند.
  permission، تخصیص کاربران و ظرفیت همچنان جداگانه داخل HiFlow کنترل می‌شوند.

### محدودیت دسترس‌پذیری را دقیق بفهمید

این طراحی دو commit مستقل دارد، نه دو دیتابیس یا payment service جدا با availability مستقل.
اگر کل پلتفرم/DB پیش از ذخیره یا دریافت مدرک معتبر قطع شده باشد، از هیچ نمی‌توان اثبات پرداخت ساخت.
HiFlow فقط پس از دریافت رسید معتبر، یا دریافت امن آن از مسیر مورداعتماد، می‌تواند مستقل verify کند.
timeout تأیید، رسید تصویری، callback مرورگر یا وجود سفارش pending کافی نیست.
کلیدهای عمومی باید پیشاپیش از مبدأ HTTPS مورداعتماد دریافت/نگهداری شده باشند.

## ۲. قراردادهای جدید API

تمام مسیرهای سرویس HTTPS + `Authorization: Bearer` با credential opaque دارند؛ نه JWT،
نه session و نه SSO. محصول از credential گرفته می‌شود. فهرست سازمان‌های مجاز همچنان صریح است.
تعریف `S = /api/v1/service/organizations/{organization_id}`.

| Method / مسیر | Scope | ورودی / خروجی |
| --- | --- | --- |
| POST `/api/v1/service/provision/users/` | provisioning.write | `{service_user_id}` → 201 `{platform_user_id, service_user_id, product_id}` |
| POST `/api/v1/service/provision/organizations/` | provisioning.write | `{service_organization_id, owner_service_user_id, name}` → 201 `{platform_organization_id, service_organization_id, product_id}` |
| POST `S/memberships/` | provisioning.write + org allowlist | `{service_user_id}` → 201 membership_id/platform_user_id/is_active |
| POST `S/member-snapshots/` | memberships.read | `{}` → immutable snapshot و اولین صفحه |
| GET `S/member-snapshots/{snapshot_id}/?offset=250` | memberships.read | صفحهٔ ثابت همان snapshot |
| GET `S/billing/plans/` | billing.read | آرایهٔ حداکثر ۱۰۰ پلن همین محصول، IRR |
| POST `S/billing/orders/` | billing.write | `{service_user_id, offer_id, idempotency_key}` → 201 `{order, payment}` |
| GET `S/billing/orders/{order_id}/` | billing.read | بازیابی سفارش و وضعیت/رسید تأیید |
| GET/POST `S/billing/orders/{order_id}/payment-verification/` | billing.verify_payment | بازیابی / ثبت تأیید با grant ادمین مالی؛ [جزئیات](delegated-payment-verification.md) |
| GET `S/billing/payment-verifications/?page=1` | billing.verify_payment | کشف صفحه‌بندی‌شدهٔ همهٔ تأییدهای مرکزی/محصولی |
| POST `S/billing/orders/{order_id}/register/` | billing.write | `{}` → ثبت idempotent پرداخت از قبل تأییدشده و `{order, payment}` |
| POST `S/usage/reservations/` | usage.write | `{amount, idempotency_key, expires_at}` → 201 Reservation |
| GET `S/usage/reservations/{reservation_id}/` | usage.write | بازیابی وضعیت رزرو |
| POST `S/usage/reservations/{reservation_id}/consume/` | usage.write | `{amount}` → Reservation |
| POST `S/usage/reservations/{reservation_id}/release/` | usage.write | `{}` → Reservation |
| GET `/api/v1/organizations/{organization_id}/billing/orders/{order_id}/payment/` | session مالک | وضعیت/رسید پرداخت برای خرید آغازشده در پلتفرم |
| GET `/api/v1/billing/payment-keys/` | عمومی | `{keys: [public JWK]}`؛ فقط کلید عمومی پرداخت، نه login OIDC |

چهار endpoint مرحلهٔ قبلی identity، user identity، entitlements و ack حفظ شده‌اند.
کل HTTP API اکنون **۸۳ مسیر / ۹۷ عملیات** دارد؛ شامل سه عملیات مالی تفویض‌شدهٔ جدید.
تمام عملیات در Swagger عمومی `/api/docs` و schema `/api/v1/schema/` مستندند.
فایل قرارداد قابل تحویل: `docs/contracts/hiflow-platform-openapi.yaml`.

### سازگاری APIهای قبلی

- route، input و output قبلی login، register، orders، subscriptions و grants تغییر نکرده‌اند.
- مسیر سفارش service، wrapper جدید `{order, payment}` دارد؛ این wrapper به API قبلی تحمیل نشده است.
- لغو سفارش قبلاً pending که اکنون تأیید پایدار دارد، به‌درستی `409 payment_already_verified` می‌دهد؛
  دیگر نباید صرف pending بودن status قدیمی، پرداخت واقعیِ هنوز ثبت‌نشده را cancel کرد.
- هنگام وجود پرداخت تأییدشده و ثبت‌نشده برای همان org/product، تأیید پرداخت بعدی با
  `payment_registration_pending` متوقف می‌شود؛ ابتدا دورهٔ قبلی ثبت شود تا هم‌پوشانی ساخته نشود.
- فرمان قدیمی `confirm_manual_payment` اتمیک و سازگار باقی است، اما برای مسیر جدید اتصال
  از `verify_manual_settlement` و reconciliation استفاده کنید. برای پرداخت‌های قدیمی رسید جعلی صادر نمی‌شود.
- فقط POSTهای backend جدید در تنظیمات مرکزی از CSRF معاف‌اند؛ authentication/permission
  فقط service credential است. خرید و mutationهای session-based قدیمی همچنان CSRF دارند.

### خطاها

401 credential/HTTPS، 403 scope یا مالک نبودن، 404 scope سازمان/محصول یا نگاشت ناموجود،
400 serializer/type/field ناشناخته، 409 تعارض دامنه و 429 بودجهٔ مشترک credential.
کدهای مهم جدید: `payment_not_verified`, `payment_registration_pending`, `payment_reference_used`,
`payment_already_verified`, `service_identity_conflict`, `organization_authorization_required`,
`invitation_required`, `snapshot_too_large`, `payment_signing_unavailable` (503).
خطاهای DomainError همان code/detail و خطاهای DRF همان قرارداد قبلی‌اند.

## ۳. provisioning و عضویت

- service_user_id و service_organization_id شناسهٔ واقعی/پایدار محصول، case-sensitive و ASCII
  با الگوی `[a-zA-Z0-9_.:-]{1,160}` هستند؛ email، URL یا credential قابل قبول نیستند.
- user provisioning با همان subject همان UUID را می‌دهد؛ حساب غیرفعال احیا نمی‌شود.
- org provisioning فقط سازمان **جدید** می‌سازد و همان سازمان را برای credential ایجادکننده
  allowlist می‌کند؛ هیچ ID مرکزی دلخواهی پذیرفته نمی‌شود.
- replay سازمان با owner/name متفاوت conflict است. credential دیگر حتی در همان محصول،
  سازمان موجود را خودکار claim نمی‌کند؛ اپراتور باید آن را صریحاً allowlist کند.
- bootstrap credential می‌تواند بدون org صادر شود **فقط اگر provisioning.write دارد**.
- هر credential حداکثر ۱۰۰ سازمان دارد؛ برای ظرفیت بیشتر partition/rotation عملیاتی لازم است.
- افزودن عضو فقط member می‌سازد؛ role ورودی رد می‌شود. replay نقش موجود را ارتقا/تنزل نمی‌دهد.
- عضویت تعلیق‌شده از این مسیر بازنمی‌گردد؛ دعوت معتبر جدید لازم است.
- این product credential عمداً یک trust boundary قدرتمند برای ساخت هویت جدید است؛ فقط در
  backend امن و با scope حداقلی نگهداری شود. ادعای user احراز‌شده باید از سرور HiFlow بیاید.

### snapshot اعضا

POST، عضویت/فعال‌بودن حساب/mapping را در یک SQL statement می‌خواند و آرایهٔ ثابت را ذخیره می‌کند.
حداکثر ۵۰۰۰ عضو، هر صفحه ۲۵۰، TTL پنج دقیقه؛ فراتر از آن 409 است، نه export ناقص.
کلیدها: snapshot_id، organization_version، digest، expires_at، count، offset، next_offset، members.
هر member: membership_id، platform_user_id، service_user_id قابل null، is_active مؤثر.
permission و role محصول در snapshot نیستند.

Digest = SHA-256 از JSON کل آرایهٔ members با sort_keys و separators فشرده (ensure_ascii پیش‌فرض).
صفحات را فقط از یک snapshot_id جمع کنید. organization_version شمارهٔ کل رویدادهای سازمان است،
نه cursor تغییرات حساب؛ تغییر مستقیم فعال‌بودن حساب می‌تواند digest را بدون تغییر آن version عوض کند.
بنابراین مقایسهٔ digest/snapshot کامل و polling دوره‌ای برای تشخیص تغییر ازدست‌رفته لازم است.
این قرارداد endpoint changes-since یا promise exactly-once ندارد.

## ۴. وضعیت پرداخت و ثبت مؤخر

`payment`:

```text
state: unverified | verified_pending_registration | registered
proof: null | {algorithm, key_id, claims, signature}
applied_at: null | timestamp
applied_revision: null | commercial revision
```

Order.status قدیمی تا ثبت تجاری pending می‌ماند؛ مصرف‌کنندهٔ جدید باید payment.state را نیز بخواند.
paidهای قدیمی می‌توانند registered با proof=null باشند؛ با snapshot مرکزی بررسی شوند، نه رسید ساختگی.

### محتوای رسید v1

claims دقیقاً شامل:

- schema_version=1، kind=manual_payment_authorization
- issuer پین‌شدهٔ همان محیط
- audience=`product:<platform product UUID>`
- payment_id، order_id، product_id، platform_organization_id، service_organization_id، offer_id
- amount_irr عدد صحیح و currency=IRR
- verified_at، period_start، period_end (aware)
- base_revision وضعیت تجاری پیش از اعمال این خرید
- features: platform_feature_id، service_feature_id، licensed_user_limit

هیچ شماره کارت/حساب، settlement reference، رمز یا اطلاعات شخصی کاربر در رسید نیست.
دوره یک ماه میلادی UTC با clamp آخر ماه است؛ در retry زمان شروع/پایان دوباره محاسبه نمی‌شود.
تمدید زودهنگام ممکن است period_start آینده داشته باشد؛ اعتبار امضا به معنی شروع فوری آن دوره نیست.

امضا Ed25519 است. پیام امضاشده:

```text
b"saas.manual-payment.v1\x00" + canonical({algorithm, key_id, claims})
```

در عبارت بالا `\x00` نمایش بایت NUL است، نه چهار کاراکتر چاپی.
canonical همان UTF-8 حاصل از
`json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)` است.
signature و JWK.x از نوع base64url بدون padding هستند. kid و algorithm نیز در امضا پوشش داده می‌شوند.

مرجع قابل حمل بدون Django/ORM: `integration_contracts/payment_proof.py` (وابسته به cryptography).
تیم HiFlow می‌تواند این ماژول قرارداد را به‌صورت فایل مستقل vendor کند؛ کل پلتفرم یا ORM را import نکند.
پارامترهای expected issuer/product/org/order و keys باید از تنظیمات/خرید محلی trusted بیایند، نه خود رسید.
علاوه بر verify، تطبیق service org ID، پلن، مبلغ و featureهای محلی، زمان، ظرفیت و permission الزامی است.
payment_id را در DB محلی unique کنید؛ receipt retry هرگز کاربر/نقش/ماه تازه نسازد.

### precedence با entitlement مرکزی

1. رسید معتبر pending به‌صورت رکورد جدا از snapshot مرکزی ذخیره شود؛ snapshot قدیمی با
   revision <= base_revision نباید آن را صرفاً به‌خاطر نبود این خرید پاک کند.
2. POST register یا worker مرکزی پرداخت را ثبت می‌کند؛ وضعیت registered، applied_revision می‌دهد.
3. وقتی snapshot با revision >= applied_revision رسید، overlay پرداخت در وضعیت مرکزی ادغام شود؛
   نبود قابلیت، revoke و انقضای وضعیت جدید دیگر با replay رسید قدیمی دور زده نشوند.
4. اگر قبل از روشن‌شدن registered بودن، revision جدیدتر از base_revision دیده شد، ممکن است
   تغییر تجاری/ابطال رخ داده باشد؛ overlay را کورکورانه غالب نکنید، وضعیت پرداخت و snapshot را reconcile کنید.
5. پرداخت‌های موفق مستقل با key/ref متفاوت، خرید مستقل‌اند و می‌توانند تمدید متوالی باشند؛
   برای retry یک قصد خرید از هر دو UI، همان idempotency_key مشترک را نگه دارید.

Polling وضعیت پرداخت و entitlement/membership را مثلاً هر ۶۰ ثانیه انجام دهید؛ هنگام خطای شبکه
backoff+jitter و grace محدود عملیاتی را در HiFlow تنظیم و تست کنید. receipt امضاشده proof
تسویهٔ تأییدشده در زمان صدور است، نه proof لحظه‌ای نبود revoke/refund. هنگام partition،
ابطال آنی در کنار فعالیت کاملاً offline تضمین‌پذیر نیست. local policy نامحدود/پنهان نسازید.

### retry و audit مالی

SettlementClaim یک namespace سراسری برای reference مسیر قدیمی و جدید است؛ migration
referenceهای قبلی را بدون ساخت receipt/اشتراک جدید backfill می‌کند.
تأیید تکراری همان reference، همان receipt؛ reference یا مبلغ/ارز متفاوت conflict است.
دو پرداخت تأییدشدهٔ هنوز ثبت‌نشده برای همان org/product ساخته نمی‌شوند.
Audit/Outbox `billing.payment_verified` در commit تأیید ذخیره می‌شود؛ product_id دارد ولی proof/ref ندارد.
ثبت تجاری، همان grantها، revision و eventهای قبلی را در تراکنش دوم ایجاد می‌کند.
worker attempts و فقط نام کلاس خطا را نگه می‌دارد؛ صفِ retry با attempts کمتر اولویت می‌گیرد.
این worker scheduler داخلی/درگاه/refund خودکار نصب نمی‌کند.

## ۵. RabbitMQ محصولی

stream عمومی `saas.events.v1` و queue با binding=# فقط برای مصرف‌کنندگان trusted مرکزی باقی است.
به HiFlow دسترسی آن stream را ندهید.

مسیر جدید:

- exchange durable topic: `saas.products.v1`
- routing key: `product.<product UUID>.org.<organization UUID>`
- queue durable: `saas.product.<product UUID>.<organization UUID>.v1`
- DLQ: همان queue + `.dead`
- binding دقیق همان routing key؛ هیچ wildcard چندمحصولی/چندسازمانی لازم نیست.

فرمان configure فقط topology می‌سازد؛ broker user/ACL جداگانه باید با حداقل read همان queue
و بدون publish روی exchange، بدون configure آزاد و بدون دسترسی به صف مرکزی تنظیم شود.
credential HTTP، credential RabbitMQ نیست؛ secretهای آن‌ها جدا هستند.

رویداد محصولی:

```text
{ event_id, type: product.state_changed, schema_version: 1,
  product_id, organization_id, organization_version, occurred_at }
```

این **invalidation** است، نه قرارداد envelope عمومی با payload/aggregate_version و نه snapshot.
برای تغییر تجاری/پرداخت تأییدشده فقط محصول مربوط، و برای تغییر عضویت محصولات mapped همان org
سیگنال ساخته می‌شود. body شامل متن اعلان، اعضا، مبلغ، ref یا proof نیست.
organization_version می‌تواند gap داشته باشد؛ consumer قدیمی contiguous را برای آن استفاده نکنید.
با دیدن سیگنال، وضعیت جاری را از HTTP بگیرید. polling/reconciliation شرط صحت است، نه دریافت همهٔ سیگنال‌ها.

ProductSignal در همان commit تغییر دامنه ذخیره می‌شود. publish persistent/mandatory/confirm است؛
پس از confirm، published_at ثبت می‌شود. crash میان آن‌ها duplicate ایجاد می‌کند: at-least-once.
HiFlow باید inbox/job resync پایدار را پیش از ACK محلی commit کند. کار طولانی را در job انجام دهد؛
retry محدود و سپس reject(requeue=false) برای انتقال به DLQ تنظیم شود. نصب consumer واقعی HiFlow
جزء مخزن این پلتفرم نیست و باید در آن محصول انجام شود.

retry ناشر سقف ۱۰ تلاش پیش‌فرض و backoff تا یک ساعت دارد؛ سپس failed_at و replay اپراتوری.
پیام ازدست‌رفته یا subscriber تازه با fetch snapshot/current status recover می‌شود.

## ۶. Usage

API جدید فقط adapter احرازشدهٔ reserve/consume/release موجود است؛ allocate اعتبار هنوز اپراتوری است.
مبلغ صحیح مثبت، حداکثر 2^63-1؛ موجودی بدون انقضا، deadline رزرو از ۱ ثانیه تا ۷ روز.
برای retry همان UUID/amount/expires_at را حفظ کنید. مصرف نهایی جزئی باقی‌مانده را آزاد می‌کند؛
release مصرف‌شده refund نیست. وضعیت منقضی بدون job نیز مؤثر است.
استفاده از credit جای entitlement/permission را نمی‌گیرد. اجرای عملیات واقعی و تسویه دو DB
اتمیک نیستند؛ operation/job receipt و saga محلی HiFlow لازم است. اعداد بزرگ در JS دقیق parse شوند.

## ۷. راه‌اندازی مرحله‌به‌مرحله برای اپراتور

### الف) پشتیبان و تنظیم محیط

از DB backup و restore تمرین‌شده تهیه کنید. PostgreSQL، HTTPS/ASGI، reverse proxy معتبر،
Host/Origin و redaction هدر Authorization در proxy/APM را تنظیم کنید. `.env` و کلید خصوصی وارد Git نشوند.
متغیرهای جدید در `.env.example` فقط نام/مقدار خالی دارند.

کلید Ed25519 را در secret manager یا مسیر امن **خارج از repository** بسازید/نگهداری کنید؛ مثلاً
ابزار استاندارد OpenSSL با permission محدود. برنامه خودش کلید production ایجاد نمی‌کند.

```text
BILLING_RECEIPT_PRIVATE_KEY_FILE = مسیر PEM خصوصی خارج از Git
BILLING_RECEIPT_KEY_ID = شناسه یکتای کلید همین محیط
BILLING_RECEIPT_ISSUER = شناسه ثابت و موردانتظار همین محیط
BILLING_RECEIPT_PUBLIC_KEYS = JSON نگاشت kid به raw Ed25519 public key با base64url
```

current public key از private file مشتق می‌شود؛ PUBLIC_KEYS برای نگه‌داشتن کلیدهای عمومی قدیمی است.
kid قدیمی را برای کلید جدید reuse نکنید. کلید عمومی را تا پایان عمر رسیدهای مربوط نگه دارید؛
کلید خصوصی قدیمی برای verify لازم نیست. در نشت کلید، rotation و reconciliation اضطراری لازم است.

```bash
python manage.py migrate
python manage.py check
python manage.py check --deploy --settings=config.settings.production
```

`billing.E001` در deploy check پیکربندی ناقص امضا را رد می‌کند؛ رفع هشدارهای دیگر نیز لازم است.
health/ready فقط DB SELECT را می‌سنجد و جای این gate نیست.

### ب) Catalog و پلن واقعی

manifest واقعی قابلیت‌های HiFlow را با ابزار `sync_catalog` ثبت کنید؛ هیچ remote ID حدسی نسازید.
با `publish_billing_plan` یک پلن معتبر IRR و ظرفیت واقعی بسازید. کد/feature/product IDهای واقعی را
از خروجی و APIهای موجود بگیرید؛ این سند ID نصب‌شده ارائه نمی‌دهد.

### ج) صدور credential backend

با staff فعال دارای `integrations.manage_service_credentials`:

```bash
python manage.py issue_service_credential \
  --operator "$OPERATOR_USERNAME" --product "$PRODUCT_ID" \
  --scope provisioning.write --scope identities.read --scope memberships.read \
  --scope billing.read --scope billing.write \
  --scope entitlements.read --scope entitlements.ack --scope usage.write
```

stdout فقط یک بار secret را نشان می‌دهد؛ در ترمینال امن به vault backend منتقل کنید، نه چت/CI log.
برای کاربران/سازمان‌های از قبل mapped، `--organization`های صریح را اضافه کنید.
scopes را برای workerهای جدا تا حد نیاز کاهش دهید. rotation با صدور credential جدید و revoke قبلی است.
هیچ token واقعی در تست‌ها یا این راهنما وجود ندارد.

بودجه DB-shared: provisioning برابر ۱۲۰ درخواست در ساعت به‌ازای credential؛ سایر درخواست‌ها
۶۰۰ در پنج دقیقه. خطای معتبرِ auth/scoping نیز بودجه مصرف می‌کند؛ 429/Retry-After بازمی‌گردد.
این کنترل جای rate limit لبه برای credential نامعتبر یا DDoS/handshake را نمی‌گیرد.

### د) اتصال محدود و پرداخت آزمایشی معتبر

1. تیم HiFlow user و org را provision کند و UUIDهای برگشتی را پایدار نگه دارد.
2. پلن بگیرد و از backend، با subject کاربرِ owner سفارش بسازد؛ key retry در DB محلی ذخیره شود.
3. اپراتور مالی **خارج از برنامه** تسویهٔ واقعی را بررسی کند، سپس:

```bash
python manage.py verify_manual_settlement \
  --operator "$FINANCE_OPERATOR" --organization "$ORGANIZATION_ID" \
  --order "$ORDER_ID" --amount-irr "$VERIFIED_AMOUNT_IRR"
```

settlement reference به‌صورت prompt مخفی گرفته می‌شود، نه CLI argument. این فرمان بانک را verify
نمی‌کند و صرف اجرای آن بدون بررسی واقعی، تأیید معتبر کسب‌وکار نیست. receipt در DB ذخیره و فقط ID چاپ می‌شود.
4. HiFlow GET سفارش کند، proof را verify کند و activation محلی را اتمیک/idempotent انجام دهد.
5. POST register یا worker زیر، ثبت مرکزی را انجام دهد؛ سپس snapshot جدید fetch و ack شود.

### هـ) jobها و broker

با scheduler/supervisor استقرار، نه درخواست مرورگر:

```bash
# مثلاً هر دقیقه، خروجی failed را alert کنید:
python manage.py reconcile_verified_payments --limit 100
python manage.py purge_member_snapshots --limit 1000
# publisher محصولی را به‌طور مکرر در worker اجرا کنید:
python manage.py publish_product_signals --limit 100
# publisher عمومی قبلی فقط در سمت مرکزی:
python manage.py publish_outbox
```

برای هر org mapped با اپراتور مجاز مدیریت identity:

```bash
python manage.py configure_product_queue \
  --operator "$OPERATOR_USERNAME" --product "$PRODUCT_ID" --organization "$ORGANIZATION_ID"
```

queue/ACL هر سازمان تازه باید با روند استقرار/اپراتوری provision شود؛ HTTP provisioning اتصال
شبکه به broker ندارد. تا آماده‌شدن queue، mandatory publish می‌تواند fail شود؛ data صحت خود را
از DB/HTTP حفظ می‌کند. پس از اصلاح و در صورت exhausted شدن، replay کنید:

```bash
python manage.py replay_product_signal --operator "$REPLAY_OPERATOR" --event "$EVENT_ID"
```

در HiFlow consumer/job resync و polling دوره‌ای را راه‌اندازی کنید. هر reconnect نیز resync کند.

### و) gate نهایی

```bash
python manage.py check_hiflow_connection --product "$PRODUCT_ID" --probe-broker
```

این فرمان read-only است؛ migrations، PostgreSQL، product/plan/mapping قابلیت، scope credentialها،
signing و پیکربندی/در صورت درخواست اتصال broker را بررسی می‌کند. pass آن تأیید UI، ACL واقعی
کاربر HiFlow، ظرفیت بار یا E2E دو سامانه نیست؛ این‌ها باید در staging اجرا شوند.

## ۸. تست پذیرش مشترک قبل از production

- خرید از UI مرکزی و HiFlow با همان key به یک سفارش برسد؛ خرید مستقل به‌اشتباه duplicate نشود.
- کاربر member نتواند به‌جای owner خرید کند؛ service_user_id از client جعل نشود.
- پرداخت unverified، amount/currency/order/org نامنطبق و signature دستکاری‌شده فعال نشوند.
- پس از verify، شکست عمدی business registration مدرک را حذف نکند؛ retry ماه اضافه نسازد.
- local overlay تا snapshot مناسب بماند؛ پس از revoke جدید، replay receipt قدیمی مجوز را برنگرداند.
- انقضا، ظرفیت و permission محلی در API/job/WS/file/export اعمال شوند.
- تعلیق عضو/حساب با snapshot/resync در سقف زمانی توافق‌شده اعمال شود؛ digest ثابت صرفاً از version فرض نشود.
- queue کاربر HiFlow نتواند محصول/سازمان دیگر یا exchange مرکزی را بخواند/در آن بنویسد.
- duplicate، out-of-order، قطع broker/DB، restore، key rotation و credential revoke تست شوند.
- reconnect storm، load، reverse proxy و مرورگر واقعی بررسی شوند.

## ۹. محدودیت‌های صریح این نسخه

- درگاه آنلاین، callback بانک، برداشت دوره‌ای، refund/chargeback خودکار و تغییر پلن/proration نداریم.
  refund واقعی نیازمند فرایند مالی و revoke مجاز جداست؛ API cancel سفارش جای refund نیست.
- هیچ تغییر به HiFlow موجود وارد نشده؛ تیم آن محصول باید adapter/local receipt ledger/consumer را اجرا کند.
- SSO، session مشترک، ادغام خودکار حساب مرکزی موجود و permission محصول مرکزی ساخته نشده‌اند.
- snapshot بیش از ۵۰۰۰ عضو و credential بیش از ۱۰۰ org پشتیبانی نمی‌شود؛ fail صریح است.
- API اعلان backend محصول در دامنه این تحویل نیست؛ اعلان‌های فعلی مرکزی بدون تغییر باقی‌اند.
- secrets، SMTP، ACL، scheduler، monitoring/alert و backup production باید توسط استقرار تنظیم شوند.
- rollback schema جدید، evidence/claimهای جدید را حذف می‌کند؛ با پرداخت verified pending، downgrade
  کورکورانه ممنوع است. ابتدا pendingها تعیین تکلیف، worker/client drain و backup کامل گرفته شود.
- schema PaymentAuthorization و SettlementClaim، FKهای PROTECT و history مالی را حفظ می‌کنند؛
  raw SQL/حذف مستقیم DB خارج از مرز امنیت و audit برنامه است.

## ۱۰. نتیجهٔ تست این تحویل

SQLite: **۱۰۴۷ passed / ۶۹ skipped**؛ PostgreSQL واقعی موقت: **۱۱۱۲ passed / ۴ skipped**.
چهار رقابت جدید مالی/federation و worker محصولی روی PostgreSQL اجرا شدند.
سه تست live RabbitMQ اجرا نشده‌اند؛ تست adapter مربوط به queue/route انجام شده ولی جای live broker نیست.
جزئیات [verification](verification.md). تغییرهای مخزن ذخیره‌اند؛ commit/push/merge/deploy در این مرحله انجام نشده است.
