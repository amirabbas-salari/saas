# بستهٔ تحویل اتصال پلتفرم به HiFlow

> **تکمیل قرارداد مالی:** [تأیید دوطرفهٔ مرکز / HiFlow](delegated-payment-verification.md).
> scope جدید `billing.verify_payment` و grant صریح ادمین مالی لازم‌اند؛ `billing.write`
> مجوز تأیید واریز نیست. این قرارداد، محدودیت‌های تاریخیِ تأیید فقط از مرکز را جایگزین می‌کند.


قرارداد تکمیلی قابلیت‌ها، دامنهٔ ظرفیت و چهار API اعتبار ایجنت:
[Commercial and agent usage contract](hiflow-commercial-usage-contract.md).

مرجع این سند، کد فعلی پلتفرم است. نمونه‌های `<...>` جای‌نگهدارند، نه شناسه یا آدرس واقعی.
هیچ credential، private key یا اطلاعات کاربر واقعی در این سند وجود ندارد.

**وضعیت تحویل:** قرارداد، runbook، schema و verifier موجودند. محیط staging آماده و قابل‌دسترسی
در این جلسه تأیید نشده؛ مشخصات استقرار باید توسط مسئول محیط تکمیل و با تیم HiFlow تست شوند.

## ۱. پیام RabbitMQ محصولی

مرجع: `apps/integrations/product_signals.py`، توابع `configure_queue`، `_publish` و
`deliver_product_signal`. این پیام با envelope عمومی پلتفرم متفاوت است.

### نمونهٔ body (قالب بدون اطلاعات واقعی)

```json
{
  "event_id": "<EVENT_UUID>",
  "type": "product.state_changed",
  "schema_version": 1,
  "product_id": "<PLATFORM_PRODUCT_UUID>",
  "organization_id": "<PLATFORM_ORGANIZATION_UUID>",
  "organization_version": 42,
  "occurred_at": "<ISO8601_TIMESTAMP_WITH_TIMEZONE>"
}
```

`event_id`، product/org UUID و زمان باید از پیام واقعی گرفته شوند؛ مقدار ۴۲ فقط عدد آموزشی است.
این پیام فقط **سیگنال بازیابی وضعیت جاری** است؛ شامل اعضا، متن اعلان، مبلغ یا رسید پرداخت نیست.

### properties در برابر headers

| جزء AMQP | مقدار ارسال‌شده توسط کد |
|---|---|
| application headers | هیچ header سفارشی تنظیم نمی‌شود؛ مصرف‌کننده absent یا `{}` را بپذیرد |
| `content_type` | `application/json` |
| `delivery_mode` | `2`؛ persistent |
| `message_id` | همان `event_id` داخل body |
| `type` | `product.state_changed` |
| بدنه | JSON با کلیدهای مرتب و separators فشرده، bytes با UTF-8 |
| `content_encoding`، `correlation_id`، `expiration`، property مربوط به `timestamp` | توسط این publisher تنظیم نمی‌شوند؛ زمان رویداد در body است |

`message_id` و `type`، **AMQP properties** هستند، نه application header. روی پیام اولیه
`x-death` یا retry header قراردادی نداریم. در dead-letter شدن ممکن است broker headerهای
تشخیصی مثل `x-death` اضافه کند؛ این‌ها بخشی از payload یا مبنای احراز هویت محصول نیستند.

### exchange، routing و queue

تعریف:

```text
P = UUID واقعی محصول در پلتفرم
O = UUID واقعی سازمان در پلتفرم
Q = saas.product.<P>.<O>.v1
```

| جزء | قرارداد فعلی |
|---|---|
| Exchange | `saas.products.v1` |
| Exchange type | `topic` |
| Exchange durable | `true` |
| Routing key | `product.<P>.org.<O>` |
| Queue | `saas.product.<P>.<O>.v1` |
| Queue durable / exclusive / auto-delete | `true` / `false` / `false` |
| Binding | دقیقاً همان routing key؛ بدون `#` یا `*` |
| Queue arguments | `{"x-dead-letter-exchange":"","x-dead-letter-routing-key":"saas.product.<P>.<O>.v1.dead"}` |
| DLQ | `saas.product.<P>.<O>.v1.dead` |
| DLQ durable / exclusive / auto-delete | `true` / `false` / `false` |
| مسیر DLQ | exchange پیش‌فرض RabbitMQ با نام خالی، route برابر نام کامل DLQ |
| TTL / max-length / queue type | در کد صریحاً تنظیم نشده؛ policy/default محیط باید قبل از اتصال ثبت شود |

DLX اختصاصی نام‌دار دیگری اعلام نمی‌شود. queue type را classic یا quorum فرض نکنید؛ نتیجهٔ
واقعی به default/policy همان broker بستگی دارد. consumer نباید صف را با arguments ناسازگار
دوباره declare کند؛ ترجیحاً topology توسط اپراتور پلتفرم ساخته شود و consumer صف موجود را بخواند.

### انتشار، خطا و مصرف

- publisher confirms فعال، `mandatory=True`، returnهای ناموفق خطا محسوب می‌شوند.
- زمان انتظار publish پنج ثانیه و سقف wrapper انتشار دوازده ثانیه است؛ این‌ها SLA انتهابه‌انتها نیستند.
- delivery حداقل یک بار است؛ duplicate و out-of-order را بپذیرید. retry/replay همان event ID را حفظ می‌کند.
- publisher در DB retry می‌کند: backoff نمایی با سقف ۳۶۰۰ ثانیه و در تنظیم فعلی ۱۰ تلاش.
- **شکست publish پس از سقف تلاش، رکورد DB را failed می‌کند، نه اینکه حتماً پیام وارد DLQ شود.**
  DLQ برای پیام پذیرفته‌شده در صف و سپس dead-letterشده است؛ مثلاً `reject/nack(requeue=false)`.
- consumer هایفلو باید ابتدا inbox/event ID و job بازیابی را durable ثبت کند، بعد ACK بدهد.
  خطای موقت را بی‌نهایت با requeue فوری تکرار نکنید؛ retry/DLQ و alert مشخص داشته باشید.
- `organization_version` می‌تواند gap داشته باشد؛ consumer contiguous stream قبلی را برای این
  قرارداد استفاده نکنید. پیام فقط trigger خواندن وضعیت است، نه دلتا یا snapshot کامل.
- polling و resync پس از reconnect لازم‌اند. publisher confirm معادل اعمال تغییر در HiFlow نیست.

### topology و ACL

با شناسه‌های واقعی و اپراتور مجاز:

```bash
python manage.py configure_product_queue \
  --operator "$OPERATOR_USERNAME" \
  --product "$PRODUCT_ID" \
  --organization "$ORGANIZATION_ID"
```

این فرمان topology می‌سازد، **نه user و ACL broker**. مسئول استقرار باید دسترسی HiFlow را به
read صف(های) همین محصول/سازمان محدود کند؛ بدون دسترسی به stream عمومی `saas.events.v1`،
بدون publish و configure آزاد. اگر ابزار consumer به declare نیاز دارد، حقوق محدود لازم را
جداگانه بررسی کنید. دسترسی اپراتور DLQ برای تشخیص/بازیابی نیز صریحاً تعیین شود.
credential HTTP با credential AMQP متفاوت است. اسرار هر دو از مسیر امن سرور تحویل شوند.

## ۲. runbook، قرارداد API و verifier رسمی

فایل‌های اصلی همین مخزن:

- [Integration runbook](hiflow-connection-runbook.md)
- [OpenAPI قرارداد سرویس](contracts/hiflow-platform-openapi.yaml)
- کد رسمی verifier مستقل: `integration_contracts/payment_proof.py`
- پیاده‌سازی سمت Django/امضاکننده: `apps/billing/payment_proofs.py`

برای HiFlow فقط ماژول portable را vendor یا از مسیر انتشار کنترل‌شده دریافت کنید؛ کل ORM یا
تنظیمات Django پلتفرم را import نکنید. وابستگی آن `cryptography` است. نسخه/commit تحویل‌شده
باید در هر دو تیم ثبت شود؛ کد verifier را از مسیر شبکهٔ نامطمئن به‌صورت runtime اجرا نکنید.

### استفادهٔ سمت HiFlow

```python
from integration_contracts.payment_proof import InvalidPaymentProof, verify_payment_proof

# trusted_jwks از endpoint HTTPS ازپیش‌پیکربندی‌شده، نه URL موجود در proof، آمده است.
keys = {jwk["kid"]: jwk["x"] for jwk in trusted_jwks["keys"]}
try:
    claims = verify_payment_proof(
        proof,
        keys=keys,
        issuer=configured_platform_issuer,
        product_id=str(configured_platform_product_id),
        organization_id=str(local_purchase.platform_organization_id),
        order_id=str(local_purchase.platform_order_id),
    )
except InvalidPaymentProof:
    # رد خرید/رسید؛ هیچ فعال‌سازی انجام نشود.
    raise
```

متغیرهای مثال از تنظیمات و رکورد خرید **مورداعتماد محلی** گرفته می‌شوند، نه از ادعای خود proof.
کلید عمومی از `GET /api/v1/billing/payment-keys/` روی مبدأ HTTPS مورداعتماد دریافت و برای
قطعی موقت cache/pin شود. issuer و kidهای معتبر staging و production باید جداگانه مدیریت شوند.

پس از verify، هنوز تطبیق `service_organization_id`، مبلغ، پلن، قابلیت‌ها، ظرفیت و permission محلی
لازم است. معتبر بودن امضا به معنی شروع فوری دوره نیست؛ `period_start` ممکن است آینده باشد.
`payment_id` محلی unique باشد. رسیدِ تأییدشدهٔ ثبت‌نشده باید overlay جدا داشته باشد؛ قواعد
`base_revision` و `applied_revision` در runbook را رعایت کنید تا snapshot قدیمی خرید را حذف نکند
و replay رسید قدیمی، revoke جدید را دور نزند. رسید تاریخی، اثبات لحظه‌ای نبود ابطال نیست.

## ۳. محاسبهٔ digest برای snapshot اعضا

مرجع: `apps/integrations/federation.py::capture_members`.

1. با `POST /api/v1/service/organizations/{organization_id}/member-snapshots/` snapshot بسازید.
2. همهٔ صفحات **همان snapshot_id** را تا `next_offset=null` بخوانید؛ هر صفحه حداکثر ۲۵۰ عضو.
3. `members` صفحات را به همان ترتیب پاسخ به هم متصل کنید؛ آرایه را دوباره sort نکنید.
   پلتفرم رکوردها را برحسب UUID عضویت (`pk`) مرتب می‌کند.
4. digest فقط از **کل آرایهٔ members** محاسبه می‌شود، نه wrapper صفحه، نه snapshot/version/count.
5. کلیدها و مقادیر هر عضو دقیقاً حفظ شوند:
   `membership_id`, `platform_user_id`, `service_user_id`, `is_active`.
   `service_user_id` می‌تواند null باشد؛ اعضای غیرفعال یا unmapped را قبل از hash حذف نکنید.

مرجع Python:

```python
import hashlib
import hmac
import json


def member_snapshot_digest(all_members):
    canonical_bytes = json.dumps(
        all_members,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical_bytes).hexdigest()


# پس از بررسی snapshot_id، count، کامل‌بودن و ترتیب صفحات:
if not hmac.compare_digest(member_snapshot_digest(all_members), expected_digest):
    raise ValueError("Member snapshot digest mismatch")
```

JSON باید بدون فاصله/خط جدید و BOM باشد؛ booleanها `true/false` و مقدار تهی `null` هستند،
نه رشته. در زبان دیگر serialization باید همین bytes را تولید کند؛ ترتیب کلیدهای هر object
مرتب است ولی ترتیب آرایه ثابت می‌ماند. الگوریتمی مثل JCS را بدون اثبات برابری جایگزین نکنید.

بردار تست بدون هیچ شناسه یا کاربر:

```text
members = []
canonical UTF-8 = []
SHA-256 = 4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945
```

snapshot پنج دقیقه اعتبار و سقف ۵۰۰۰ عضو دارد. در انقضا یا ناقص‌ماندن صفحات، snapshot تازه بگیرید؛
دو snapshot را مخلوط نکنید. این digest مربوط به اعضاست و با digest تجاری entitlements متفاوت است.
`organization_version` cursor کامل تغییرات حساب نیست؛ reconciliation کامل دوره‌ای لازم است،
حتی اگر version تغییر نکرده باشد. snapshot اعضا permission محصول را export نمی‌کند.

## ۴. مشخصات محیط آزمایشی — در انتظار تکمیل مسئول استقرار

**هیچ URL، host، شناسهٔ نصب‌شده، زمان تست یا ACL تأییدشده‌ای در این جلسه ارائه نشده است.**
ردیف‌های زیر قرارداد اطلاعات موردنیازند، نه ادعای موجودبودن محیط.

| مشخصهٔ غیرمحرمانه | وضعیت / مسئول |
|---|---|
| Base URL HTTPS پلتفرم staging و دسترسی شبکه از backend هایفلو | نیازمند اعلام مسئول استقرار |
| Base URL هایفلو staging و مسیر callback داخلی در صورت نیاز خود هایفلو | نیازمند اعلام تیم HiFlow؛ قرارداد فعلی callback بانکی ندارد |
| release/commit هر دو سرویس و نسخهٔ OpenAPI/verifier | نیازمند ثبت مشترک |
| وضعیت migration، PostgreSQL، HTTPS/زمان UTC و backup | نیازمند تأیید مسئول استقرار |
| UUID محصول، قابلیت‌های واقعی، پلن و مبلغ IRR | نیازمند خروجی نصب واقعی کاتالوگ |
| سازمان/کاربر آزمایشی، نگاشت‌های دو طرف و مالک مجاز خرید | نیازمند provision/اتصال تأییدشده؛ بدون ایمیل/رمز واقعی در سند |
| issuer رسید، kidهای عمومی معتبر و endpoint کلید عمومی | issuer/kid نیازمند تنظیم؛ مسیر عمومی `/api/v1/billing/payment-keys/` است |
| credential HTTP: scope، سازمان‌های allowlisted و تاریخ انقضا | مشخصات غیرمحرمانه پس از صدور ثبت شود؛ token فقط secret store |
| RabbitMQ host، TLS port، vhost، CA trust، queue type و policies | نیازمند اعلام/تأیید مسئول broker؛ URI دارای password در سند نباشد |
| exchange، routing key و صف‌های نصب‌شدهٔ P/O آزمایشی | طبق بخش ۱؛ نیازمند ایجاد و تست ACL واقعی |
| روش تحویل credential HTTP و AMQP | فقط secret manager/مسیر امن سرور؛ credentialها مستقل |
| workerهای پرداخت، publisher، consumer هایفلو و polling | نیازمند استقرار و مشاهدهٔ اجرای موفق |
| اپراتور مالی، تماس رفع خطا و بازهٔ زمانی آزمون مشترک | نیازمند توافق دو تیم |

**این موارد هرگز در چت/Git تحویل نشوند:** توکن سرویس، رمز AMQP، private key، رمز کاربر،
اطلاعات واقعی بانکی. public key محرمانه نیست ولی باید از مبدأ تأییدشده دریافت شود.
از رمزها/محصول `seed_demo_data` به‌عنوان تنظیم عملیاتی staging عمومی یا production استفاده نکنید.

### gate و سناریوی مشترک

پس از تکمیل تنظیمات، اپراتور پلتفرم اجرا کند:

```bash
python manage.py check_hiflow_connection --product "$PRODUCT_ID" --probe-broker
```

pass این فرمان، تست ACL مصرف‌کننده یا E2E هایفلو نیست. سپس دو تیم این سناریو را ثبت کنند:

1. هویت و سازمان آزمایشی را provision و نگاشت‌ها را ذخیره کنند.
2. سفارش owner را از backend هایفلو بسازند؛ member حق جعل owner نداشته باشد.
3. بدون تأیید معتبر، هیچ فعال‌سازی رخ ندهد. receipt دستکاری‌شده یا نامنطبق رد شود.
4. اپراتور مالی در محیط آزمون کنترل‌شده مرحلهٔ تأیید را انجام دهد؛ این فراخوانی خودش بانک را بررسی نمی‌کند.
5. شکست ثبت مرکزی پس از تأیید، مدرک را حذف نکند؛ retry دورهٔ تازه نسازد.
6. snapshot تجاری در HiFlow commit و سپس ack شود؛ snapshot اعضا با digest کامل تطبیق کند.
7. duplicate/out-of-order، قطع broker و reconnect/polling آزمایش شوند.
8. دسترسی به صف محصول/سازمان دیگر و stream مرکزی رد شود؛ DLQ/alert مسیر واقعی داشته باشد.

تا تکمیل این ردیف‌ها، وضعیت درست **«قرارداد آماده؛ محیط و E2E در انتظار تأیید»** است.
