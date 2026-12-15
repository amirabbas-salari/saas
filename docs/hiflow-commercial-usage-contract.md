# تحویل قرارداد قابلیت‌ها، ظرفیت و اعتبار ایجنت به HiFlow

این سند رفتار فعلی کد پلتفرم است، نه گزارش اتصال به محیط واقعی. تمام `<...>`ها جای‌نگهدارند.
مبالغ اعتبار در این سند واحد غیرپولی محصول‌اند؛ مبلغ ریالی سفارش با اعتبار ایجنت یکی نیست.

## ۱. service_feature_id و نگاشت بخش‌های HiFlow

**فهرست واقعی و تأییدشدهٔ نصب HiFlow در این جلسه در دسترس نیست.** شناسه‌های `demo.*` در seed
و `example.projects` در مثال کاتالوگ، آموزشی‌اند و نباید وارد adapter عملیاتی شوند.

شناسهٔ واقعی را محصول تعریف می‌کند و پلتفرم نگه می‌دارد. فیلدهای کاتالوگ:

| فیلد | معنی |
|---|---|
| `Feature.id` | UUID قابلیت در پلتفرم |
| `Feature.code` | کد کاتالوگ در scope محصول |
| `Feature.name` / `description` | نام و توضیح قابلیت تجاری |
| `Feature.service_feature_id` | شناسهٔ پایدار قابلیت در خود محصول؛ در همان محصول یکتا |

پلتفرم مدل مستقلی برای نگاشت قابلیت به route، ماژول یا permission داخلی HiFlow ندارد؛
این adapter/registry باید با تیم محصول تأیید و در HiFlow نگهداری شود. وجود description
به‌تنهایی قرارداد اجرایی permission نیست. قابلیت ناشناخته را بی‌قید فعال نکنید.

برای تحویل واقعی، دو تیم این ستون‌ها را تکمیل کنند:

```text
platform_feature_id | service_feature_id | نام قابلیت | ماژول/عملیات HiFlow | معیار شمارش کاربران مجاز
```

اپراتور می‌تواند اطلاعات کاتالوگ نصب‌شده را از فهرست قابلیت‌ها در `/admin/` یا با query
فقط‌خواندنی زیر روی محیط موردنظر بگیرد (کد واقعی محصول را جایگزین کند):

```bash
python manage.py shell -c 'import json; from apps.catalog.models import Feature; print(json.dumps(list(Feature.objects.filter(product__code="hiflow").order_by("code").values("id", "code", "name", "description", "service_feature_id")), default=str, ensure_ascii=False, indent=2))'
```

این query در این تحویل روی دیتابیس استقرار اجرا نشده؛ خروجی خالی یا `service_feature_id=null`
نیازمند تنظیم کاتالوگ است، نه ساختن شناسهٔ حدسی. همهٔ قابلیت‌های کاتالوگ هم لزوماً برای یک
سازمان خریداری نشده‌اند. وضعیت همان سازمان از این مسیر می‌آید:

```http
GET /api/v1/service/organizations/{organization_id}/entitlements/
Authorization: Bearer <BACKEND_SERVICE_TOKEN>
```

خروجی `snapshot.features[]` شامل `service_feature_id`، `licensed_user_limit`، زمان شروع/پایان
و `revoked` است. نبودن در snapshot، آینده/انقضا و ابطال باید مطابق حالت replace و قواعد
رسید موقت ارزیابی شوند؛ صرف وجود یک ردیف تاریخی به معنی فعال‌بودن نیست.

## ۲. ظرفیت برای کدام دامنه است؟

قرارداد فعلی **به‌ازای سازمان × قابلیت** است:

- `FeatureGrant` برای هر `(organization, feature)` یک ردیف دارد؛ ظرفیت داخلی `seat_limit`
  در قرارداد محصول با نام `licensed_user_limit` ارسال می‌شود.
- یک پلن `seat_limit` واحد دارد و هنگام خرید، همین عدد به تک‌تک قابلیت‌های پلن اعمال می‌شود.
- این فیلد سقف کلی تعداد `Membership`های سازمان نیست. پلتفرم تعداد کاربران واجد استفادهٔ
  هر قابلیت را در دیتابیس HiFlow نمی‌شمارد؛ انتخاب کاربران و اعمال ظرفیت مسئولیت محصول است.
- مثال آموزشی: دو قابلیت هرکدام با سقف ۵، مجوز استفادهٔ ۵ کاربر از هر قابلیت را بیان می‌کند؛
  **جمع آن‌ها ظرفیت سازمان ۱۰ نمی‌سازد**. کاربران مجاز دو قابلیت می‌توانند هم‌پوشانی داشته باشند.
- اینکه HiFlow برای کل محصول یک user pool مشترک داشته باشد، یک سیاست محصولی جداست؛ از
  روی `min`/`max`/جمع ظرفیت‌ها به‌صورت ضمنی استنباط نکنید. برای سقف سراسری مستقل، توافق
  قراردادی صریح لازم است؛ فیلد مستقل org-wide member cap در این export وجود ندارد.
- خرید یا افزایش ظرفیت، نقش/permission محلی کاربر را ارتقا نمی‌دهد. کنترل در همهٔ مسیرهای
  backend/job/file/export لازم است، نه فقط نمایش منو.

## ۳. API اعتبار ایجنت

مرجع کامل: [OpenAPI](contracts/hiflow-platform-openapi.yaml).

مسیرهای دقیق برای جست‌وجو در schema و Swagger `/api/docs/`:

```text
POST /api/v1/service/organizations/{organization_id}/usage/reservations/
GET  /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/
POST /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/consume/
POST /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/release/
```

schema پاسخ `#/components/schemas/Reservation` است. این‌ها endpointهای backend با
`Authorization: Bearer`، HTTPS و scope **`usage.write` برای هر چهار عملیات، حتی GET** هستند.
سازمان باید مجاز و mapped باشد؛ محصول از credential تعیین می‌شود، نه body درخواست.
به مرورگر credential ندهید و قبل از رزرو، entitlement و permission محلی عملیات ایجنت را بررسی کنید.

کیف `(organization, product)` باید قبلاً با تخصیص مجاز اپراتور ایجاد/شارژ شده باشد؛ رزرو
اعتبار ایجاد نمی‌کند. موجودی غیرمنقضی است ولی خود رزرو deadline دارد. واحد اعتبار، محاسبهٔ
هزینهٔ هر اجرای ایجنت و تسویهٔ کار محلی باید در HiFlow مشخص شوند؛ gateway خودکار مالی نداریم.

### ۳.۱ رزرو

```http
POST /api/v1/service/organizations/{organization_id}/usage/reservations/
Content-Type: application/json
```

```json
{
  "amount": 100,
  "idempotency_key": "<UUID_THIS_AGENT_OPERATION>",
  "expires_at": "<FIXED_FUTURE_ISO8601_DEADLINE>"
}
```

- `amount`: عدد صحیح JSON از ۱ تا `9223372036854775807`؛ نه رشته یا boolean.
- `expires_at`: زمان aware؛ در ایجاد اولیه حداقل ۱ ثانیه و حداکثر ۷ روز بعد از زمان بررسی سرور.
- UUID عملیات، amount و deadline را **قبل از ارسال در HiFlow ذخیره کنید**.

موفق و replay دقیق هر دو **HTTP 201** با همان reservation ID هستند؛ این وضعیت HTTP
به‌تنهایی به معنی «رزرو تازه» نیست. نمونهٔ ساختاری (زمان‌ها و شناسه جای‌نگهدارند):

```json
{
  "id": "<RESERVATION_UUID>",
  "amount": 100,
  "status": "held",
  "effective_status": "held",
  "consumed_amount": null,
  "expires_at": "<FIXED_FUTURE_ISO8601_DEADLINE>",
  "created_at": "<CREATED_AT>",
  "closed_at": null
}
```

کلید تکرار در scope همان کیف سازمان/محصول است. همان کلید با amount یا deadline متفاوت:

```http
HTTP/1.1 409 Conflict
```

```json
{
  "code": "reservation_key_conflict",
  "detail": "Reservation key has different parameters."
}
```

رزرو دوباره با همان پارامترها، وضعیت فعلی همان رکورد را برمی‌گرداند؛ حتی اگر consumed،
released یا expired شده باشد. این retry رزرو را احیا یا دوباره تمدید نمی‌کند. در timeout
رزرو که ID هنوز معلوم نیست، **همان درخواست با همان key/deadline** را بفرستید، نه کلید جدید.

### ۳.۲ مشاهدهٔ وضعیت

```http
GET /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/
```

HTTP **200**، همان schema کامل Reservation؛ هیچ body لازم نیست.
ممکن است پاک‌سازی دوره‌ای هنوز اجرا نشده باشد:

```json
{
  "id": "<RESERVATION_UUID>",
  "amount": 100,
  "status": "held",
  "effective_status": "expired",
  "consumed_amount": null,
  "expires_at": "<DEADLINE_ALREADY_PASSED>",
  "created_at": "<CREATED_AT>",
  "closed_at": null
}
```

برای تصمیم عملیاتی، `effective_status` را بخوانید؛ `status=held` به‌تنهایی مجوز مصرف نیست.
این endpoint ماندهٔ کیف را برنمی‌گرداند. GET تکراری همان رکورد و وضعیت جاری را می‌خواند.

### ۳.۳ مصرف نهایی

```http
POST /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/consume/
Content-Type: application/json
```

```json
{"amount": 70}
```

HTTP **200**:

```json
{
  "id": "<RESERVATION_UUID>",
  "amount": 100,
  "status": "consumed",
  "effective_status": "consumed",
  "consumed_amount": 70,
  "expires_at": "<ORIGINAL_DEADLINE>",
  "created_at": "<CREATED_AT>",
  "closed_at": "<CONSUMED_AT>"
}
```

این مصرف **یک تسویهٔ نهایی** است، نه مصرف افزایشی: فقط ۷۰ از مانده کم و ۳۰ باقی‌ماندهٔ hold
آزاد می‌شود. ارسال دوبارهٔ همان reservation و همان amount، HTTP 200 با همان نتیجه می‌دهد و
دوباره کم نمی‌کند. ارسال amount متفاوت پس از مصرف، 409 `reservation_closed` است.
مبلغ صفر مجاز نیست؛ اگر هیچ مصرفی ندارید release کنید. تمدید رزرو یا top-up آن نداریم.

### ۳.۴ آزادسازی

```http
POST /api/v1/service/organizations/{organization_id}/usage/reservations/{reservation_id}/release/
Content-Type: application/json
```

```json
{}
```

HTTP **200**، همان schema؛ برای hold هنوز معتبر:

```json
{
  "id": "<RESERVATION_UUID>",
  "amount": 100,
  "status": "released",
  "effective_status": "released",
  "consumed_amount": null,
  "expires_at": "<ORIGINAL_DEADLINE>",
  "created_at": "<CREATED_AT>",
  "closed_at": "<RELEASED_AT>"
}
```

اگر deadline گذشته باشد، status نهایی `expired` است. تکرار release روی released/expired،
HTTP 200 بدون اثر مالی تازه می‌دهد. release روی consumed، 409 `reservation_closed` می‌دهد؛
این عملیات **refund اعتبار مصرف‌شده نیست**. فیلد اضافی در body پذیرفته نمی‌شود.

### ۳.۵ خطاها

خطاهای دامنه با `{code, detail}` هستند؛ مثلاً کمبود موجودی:

```http
HTTP/1.1 409 Conflict
```

```json
{
  "code": "insufficient_credits",
  "detail": "Not enough available product credits."
}
```

| HTTP | code / علت | رفتار مصرف‌کننده |
|---|---|---|
| 400 | `invalid_usage_input` یا خطای serializer؛ مقدار/زمان نامعتبر یا فیلد اضافی | اصلاح ورودی؛ retry کور نکنید |
| 401 | credential/HTTPS نامعتبر | تنظیم امن اتصال را اصلاح کنید |
| 403 | scope/مجوز نامعتبر | scope لازم را بررسی کنید |
| 404 | کیف/رزرو/سازمان یا نگاشت مجاز پیدا نشد | ID، allowlist و تخصیص اولیه را بررسی کنید |
| 409 | `insufficient_credits` | کار را شروع نکنید؛ تخصیص جدید نیازمند اپراتور است |
| 409 | `reservation_key_conflict` | همان key را با پارامتر متفاوت مصرف نکنید |
| 409 | `reservation_amount_exceeded` | مصرف بیش از رزرو ممنوع؛ کار اضافه اجرا نکنید |
| 409 | `reservation_expired` | رزرو held از زمان مجاز گذشته؛ مصرف نکنید |
| 409 | `reservation_closed` | بسته/مصرف متفاوت/آزادشده؛ وضعیت را reconcile کنید |
| 409 | `credit_integrity_error` | توقف مصرف و ارجاع به اپراتور برای reconciliation دفتر |
| 429 | محدودیت مشترک credential، همراه `Retry-After` | backoff مطابق header؛ کلید عملیات را عوض نکنید |

خطاهای serializer/auth/404/429 الزاماً قالب `code/detail` خطای دامنه ندارند؛ معمولاً قالب DRF
با `detail` یا آرایهٔ خطای فیلد هستند. متن ترجمه‌شده را مبنای منطق برنامه قرار ندهید.
اگر پاک‌سازی، رزرو منقضی را قبلاً closed کرده باشد، مصرف می‌تواند به‌جای `reservation_expired`،
`reservation_closed` بدهد؛ تصمیم را با GET و `effective_status` کامل کنید.

### ۳.۶ الگوی قابل‌اعتماد اجرای ایجنت

1. HiFlow مجوز محلی، قابلیت و ظرفیت را بررسی کند.
2. رکورد عملیات محلی با UUID ثابت، بودجه و deadline بسازد؛ reserve کند.
3. فقط با hold معتبر کار را شروع کند؛ وضعیت/نتیجهٔ کار محلی را durable نگه دارد.
4. موفقیت با مصرف واقعی یک‌باره consume، و لغو پیش از مصرف release شود.
5. در timeout، همان عملیات را retry و با GET reconcile کند؛ کار ایجنت را کورکورانه دوباره اجرا نکند.

دو دیتابیس transaction مشترک ندارند؛ این یک saga با retry/reconciliation است، نه تضمین
exactly-once اجرای خود ایجنت. هایفلو باید سیاست هزینهٔ کار نیمه‌تمام، شکست، deadline و
ناهمخوانی «کار تمام شد ولی consume هنوز قطعی نیست» را صریح پیاده‌سازی کند.
