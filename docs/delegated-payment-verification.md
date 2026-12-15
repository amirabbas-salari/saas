# تأیید پرداخت در مرکز یا HiFlow — قرارداد مالی تفویض‌شده v1

این سند رفتار جدید و مرجع فعلی تأیید پرداخت است؛ توضیح‌های تاریخی «API تأیید از محصول وجود
ندارد» را جایگزین می‌کند. تغییرهای سمت پلتفرم انجام شده‌اند؛ backend خود HiFlow، محیط استقرار،
credential/ACL/worker واقعی و آزمون مشترک هنوز باید توسط تیم‌ها پیاده/تنظیم شوند.

## ۱. تصمیم معماری و تضمین‌ها

ادمین مالی مجاز می‌تواند واریز را **در هرکدام از دو پنل** بررسی و تأیید کند؛ لازم نیست انسانی
دوباره همان پرداخت را در پنل دیگر تأیید کند. ولی یک مرجع مالی مرکزی مشترک داریم:

```text
پنل مالی مرکزی ─────────────┐
                           ├→ ثبت پایدار یک پرداخت در پلتفرم → رسید مرکزی
پنل مالی HiFlow → backend ──┘                  ↓
                                     ثبت اشتراک + همگام‌سازی
```

- هر دو مسیر از همان `SettlementClaim` و نویسندهٔ مشترک رسید استفاده می‌کنند.
- مرجع تسویه در کل پلتفرم، شامل مسیر قدیمی، یکتا است؛ یک سفارش یک claim و یک مدرک تأیید دارد.
- یک پرداخت، یک رسید مرکزی و یک دورهٔ تجاری دارد؛ retry یا تأیید از پنل دوم ماه اضافه نمی‌سازد.
- منشأ نخستین تأیید، ادمین تأییدکننده و credential محصول حفظ می‌شوند؛ تأیید دوم آن‌ها را بازنویسی نمی‌کند.
- دریافت درخواست‌های محصول در `PaymentVerificationSubmission` با UUID عملیات، محصول، سفارش،
  credential و grant ادمین مالی ثبت می‌شود؛ این رکورد پرداخت یا اشتراک دوم نیست.
- بانک توسط API بررسی نمی‌شود؛ backend مالیِ مورداعتماد صریحاً گواهی می‌دهد که ادمین مجاز
  تسویه را بررسی کرده است. تصویر فیش یا checkbox مرورگر جای این اختیار نیست.
- خرید حق استفادهٔ تجاری ایجاد می‌کند؛ نقش و permission محلی کاربران را ارتقا نمی‌دهد.

### محدودیت شبکه

ثبت در دو دیتابیس، transaction توزیع‌شده یا هم‌زمانی آنی ندارد. هدف **همگرایی پایدار** با
outbox/inbox، retry و reconciliation است. هنگام قطع شبکه، هایفلو درخواست تأیید را محلی و
پایدار با وضعیت «در انتظار پذیرش مرکزی» نگه دارد؛ تا رسید معتبر یا وضعیت معتبر مرکزی دریافت
نشده، صرف تأیید محلی را مجوز فعال‌سازی نهایی نداند. اگر پاسخ timeout شد، ممکن است مرکز
commit کرده باشد؛ GET یا همان POST ثابت را تکرار کنید، نه پرداخت جدید.

## ۲. تفویض مالی؛ دو شرط مستقل

`billing.write` قدیمی اجازهٔ تأیید واریز ندارد. برای مسیر جدید، هر دو شرط لازم‌اند:

1. credential backend با scope جدید **`billing.verify_payment`** و allowlist صریح سازمان.
2. `PaymentVerifierGrant` فعال برای ادمین mapped همان محصول و همان سازمان؛ حساب و عضویت
   مرکزی او نیز باید فعال باشند. مالک/عضو بودن به‌تنهایی اختیار تأیید مالی ایجاد نمی‌کند.

backend هایفلو باید نشست ادمین مالی و اختیار محلی او را خودش بررسی و `service_user_id` را از
همان هویت تعیین کند؛ آن را از ورودی دلخواه مرورگر نگیرد. credential مالی یک مرز اعتماد قوی
است؛ سازوکار آن اثبات رمزنگاری‌شدهٔ اقدام انسان یا استعلام بانک نیست.

### اعطا/لغو از مرکز

در `/admin/operations/` فرم «تفویض تأیید پرداخت به ادمین محصول» اضافه شده است. اپراتور به
`billing.manage_billing` و `billing.delegate_payment_verification` نیاز دارد. مدل‌های grant،
تاریخچه و submission فقط‌خواندنی‌اند و ویرایش مستقیم ندارند.

معادل CLI، پس از نگاشت واقعی کاربر/سازمان و عضویت فعال:

```bash
python manage.py set_payment_verifier \
  --operator "$FINANCE_OPERATOR" \
  --product "$PRODUCT_ID" --organization "$ORGANIZATION_ID" \
  --service-user "$HIFLOW_FINANCE_USER_ID" --enabled true
```

برای لغو، `--enabled false`. تاریخچهٔ اعطا/لغو جداگانه ثبت می‌شود؛ تکرار همان وضعیت رویداد
تکراری نمی‌سازد. لغو اختیار پرداخت‌های قبلی را باطل نمی‌کند، ولی تأیید جدید و POST تکراری
با آن approver رد می‌شوند؛ وضعیت مالی پذیرفته‌شده را با GET بازیابی کنید.

### صدور credential مالی جداگانه

صادرکننده باید علاوه بر `integrations.manage_service_credentials`، مجوز مالی
`billing.manage_billing` هم داشته باشد. credential مالی بدون سازمان صریح صادر نمی‌شود،
حتی اگر `provisioning.write` نیز داشته باشد. credentialهای قبلی خودکار scope جدید نمی‌گیرند.

```bash
python manage.py issue_service_credential \
  --operator "$FINANCE_CREDENTIAL_OPERATOR" --product "$PRODUCT_ID" \
  --organization "$ORGANIZATION_ID" --scope billing.verify_payment
```

توکن فقط از مسیر امن به backend منتقل شود. برای دریافت وضعیت/ثبت تجاری می‌توان از
credentialهای قبلی دارای `billing.read`/`billing.write` استفاده کرد؛ scope مالی به‌تنهایی
اجازهٔ register یا ساخت سفارش نمی‌دهد. read مالی زیر خود scope مالی را لازم دارد.

## ۳. قرارداد API

HTTPS + `Authorization: Bearer <FINANCIAL_BACKEND_TOKEN>`؛ cookie/session پذیرفته نیست.
مبدأ محصول از credential و سازمان از allowlist تعیین می‌شود. همهٔ مسیرها در Swagger عمومی
`/api/docs/` و `docs/contracts/hiflow-platform-openapi.yaml` هستند.

### ۳.۱ ثبت تأیید ادمین HiFlow

```http
POST /api/v1/service/organizations/{organization_id}/billing/orders/{order_id}/payment-verification/
Content-Type: application/json
```

نمونهٔ زیر قالب است؛ `<...>` شناسه/اطلاعات واقعی نیست:

```json
{
  "service_user_id": "<HIFLOW_FINANCIAL_APPROVER_ID>",
  "verification_id": "<STABLE_UUID_FOR_THIS_APPROVAL>",
  "settlement_reference": "<CANONICAL_BANK_SETTLEMENT_REFERENCE>",
  "amount_irr": 100000,
  "currency": "IRR",
  "bank_verified": true
}
```

- `verification_id` را قبل از ارسال در هایفلو ذخیره کنید؛ در scope محصول و مستقل از rotation
  credential یکتا است. در retry همان UUID، approver، سفارش، مبلغ و مرجع را بفرستید.
- مبلغ باید عدد صحیح JSON و دقیقاً برابر سفارش باشد؛ `bank_verified` باید boolean واقعی true باشد.
- مرجع opaque، case-sensitive، بدون کنترل‌کاراکتر یا فاصلهٔ ابتدا/انتها و حداکثر ۱۶۰ کاراکتر است.
- **هر دو تیم باید قالب مرجع مشترک داشته باشند.** کد پیگیری بانک ممکن است به‌تنهایی در همهٔ
  حساب‌ها/بانک‌ها یکتا نباشد؛ بر شناسهٔ تراکنش بانکی معتبر و دامنهٔ بانک/حسابِ کدگذاری‌شده توافق
  کنید. به مرجع پیشوند متفاوت `central`/`hiflow` نزنید. این نسخه normalization حدسی یا
  تشخیص یک واریز با دو رشتهٔ متفاوت ندارد؛ دادهٔ legacy هم خودکار بازنویسی نمی‌شود.

پاسخ **HTTP 200** برای ثبت نخست و retry معتبر:

```json
{
  "order": "<ORDER_OBJECT_SAME_AS_EXISTING_API>",
  "payment": {
    "state": "verified_pending_registration",
    "proof": "<SIGNED_PROOF_OBJECT>",
    "applied_at": null,
    "applied_revision": null
  },
  "verification": {
    "payment_id": "<AUTHORITATIVE_PAYMENT_UUID>",
    "source": "service",
    "confirmed_by_platform_user_id": "<MAPPED_APPROVER_PLATFORM_UUID>",
    "source_service_user_id": "<HIFLOW_FINANCIAL_APPROVER_ID>",
    "settlement_reference": "<CANONICAL_BANK_SETTLEMENT_REFERENCE>",
    "amount_irr": 100000,
    "currency": "IRR",
    "verified_at": "<SERVER_ACCEPTANCE_TIMESTAMP>"
  }
}
```

`order` و `proof` در پاسخ واقعی object هستند، نه رشتهٔ نمونه. امضای رسید همان قرارداد v1
قبلی است؛ کد `integration_contracts/payment_proof.py` تغییر نکرده. دادهٔ اضافی مالی خارج از
proof است و فقط با scope مالی افشا می‌شود. `payment_id` را در دفتر محلی HiFlow unique کنید.

اگر مرکز زودتر تأیید کرده باشد، همان رسید با `source=central` برمی‌گردد. اگر HiFlow زودتر
تأیید کرده باشد، فرم تأیید مرکزی با همان مبلغ/مرجع همان مدرک را بازیابی می‌کند؛ منشأ و دوره
بازنویسی نمی‌شوند. `source_service_user_id` برای تأیید مرکزی null است.

پرداخت paid قدیمی، `source=legacy` و `proof=null` دارد؛ همان پرداخت قبلی بازگردانده می‌شود،
نه رسید ساختگی یا دورهٔ جدید. فعال‌سازی آن باید با snapshot مرکزی معتبر انجام شود.

### ۳.۲ بازیابی دقیق وضعیت مالی یک سفارش

```http
GET /api/v1/service/organizations/{organization_id}/billing/orders/{order_id}/payment-verification/
```

HTTP 200 با همان ساختار بالا. برای سفارش تأییدنشده، `verification=null` و وضعیت پرداخت
`unverified` است. GET نیاز به grant فعال آن انسان ندارد تا پس از تعویض/لغو approver هم
reconciliation ممکن باشد؛ credential مالیِ مجاز و معتبر همچنان لازم است.

### ۳.۳ کشف تأییدهای مرکزی، حتی سفارش‌های ناشناخته برای HiFlow

```http
GET /api/v1/service/organizations/{organization_id}/billing/payment-verifications/?page=1
```

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": ["<FINANCIAL_PURCHASE_OBJECT>"]
}
```

`results` در پاسخ واقعی آرایهٔ objectهای بالا است. صفحه‌ها ۵۰تایی، ترتیب `created_at,id` و
scope همان org/product دارند. تأییدهای مرکزی، محصولی، pending-registration و paid قدیمی
قابل کشف‌اند. این full scan است، نه changes-since یا snapshot ثابت؛ پذیرش پرداخت‌های جدید
در حین پیمایش ممکن است یک دور بعد دیده شود. periodic full reconciliation لازم است.

همهٔ پاسخ‌های این API مالی no-cache هستند. **مرجع تسویه در این مسیر عمداً برای هماهنگی مالی
برمی‌گردد؛ body آن را در proxy/APM/analytics، log یا فرانت‌اند عمومی ثبت نکنید.** endpointهای
عادی سفارش و payment بدون این فیلد اضافی باقی مانده‌اند و broker مرجع/رسید را حمل نمی‌کند.

### ۳.۴ ثبت اشتراک، همچنان مرحلهٔ مستقل

```http
POST /api/v1/service/organizations/{organization_id}/billing/orders/{order_id}/register/
Content-Type: application/json

{}
```

با scope قدیمی `billing.write`؛ یا اپراتور مرکزی/worker `reconcile_verified_payments`.
تأیید از HiFlow فقط evidence پایدار را commit می‌کند؛ ثبت تجاری در transaction بعد انجام
می‌شود. اگر ثبت شکست بخورد، مدرک تأیید از بین نمی‌رود. scheduler باید توسط استقرار نصب شود.

## ۴. خطا، retry و رقابت

| وضعیت | معنی / رفتار |
|---|---|
| 400 | نوع/فیلد/مرجع نامعتبر یا `bank_verified` غیر true؛ اصلاح ورودی |
| 401 | credential نامعتبر/منقضی/باطل یا نبود HTTPS |
| 403 | scope مالی یا grant/عضویت/حساب فعال ادمین وجود ندارد |
| 404 | سفارش/نگاشت/سازمان خارج از scope یا ناموجود |
| 409 `verification_key_conflict` | UUID درخواست برای سفارش یا approver دیگری استفاده شده |
| 409 `payment_reference_used` | مرجع تسویه قبلاً متعلق به سفارش دیگری است |
| 409 `payment_conflict` | همان سفارش با مرجع دیگری تأیید شده |
| 409 `payment_mismatch` | مبلغ با سفارش نمی‌خواند |
| 409 `payment_registration_pending` | ابتدا ثبت تجاری پرداخت قبلی همان org/product کامل شود |
| 409 `order_not_pending` | سفارش لغوشده یا وضعیت ناسازگار برای تأیید تازه |
| 429 | `Retry-After` رعایت شود؛ UUID درخواست و مرجع عوض نشوند |
| 503 `payment_signing_unavailable` | رسید/claim/submission تازه commit نشده؛ تنظیم امضا اصلاح و retry شود |

خطاهای دامنه `code/detail` و خطاهای serializer/auth قرارداد DRF دارند. برای conflict،
پرداخت/مرجع/سفارش جدید نسازید تا سیستم را دور بزنید؛ وضعیت معتبر را GET و مغایرت را رفع کنید.
مرجع و UUID هر دو در DB کنترل می‌شوند؛ قفل مشترک سازمان + unique constraintهای سراسری
جلوی رقابت تأیید هم‌زمان در مرکز و محصول یا مصرف دوبارهٔ مرجع در دو سازمان را می‌گیرند.

## ۵. کار لازم در backend HiFlow

1. هویت ادمین مالی و اختیار محلی او را بررسی کند؛ grant مرکزی باید از قبل تنظیم شده باشد.
2. بعد از بررسی تسویه، درخواست تأیید را با UUID ثابت، پارامترهای canonical و وضعیت
   `pending_central_confirmation` در یک outbox محلی durable ذخیره کند.
3. worker همان POST را ارسال کند. timeout/قطع شبکه باعث تولید UUID یا دورهٔ جدید نشود.
4. پاسخ را با ID سفارش/سازمان/مبلغ تطبیق و proof را با کلید عمومی trusted بررسی کند؛ نتیجه و
   payment_id در transaction محلی و با unique constraint ذخیره شوند.
5. register را retry کند یا از worker مرکزی استفاده کند؛ سپس entitlement را اعمال و بعد از
   commit محلی ACK کند. overlay رسید pending طبق قواعد revision در runbook حفظ شود.
6. سیگنال `product.state_changed` از RabbitMQ، فقط job resync بسازد؛ از مسیر list مالی یا GET
   سفارش، تأییدهای مرکز کشف شوند. دریافت/اعمال دوباره، job یا ماه تازه ایجاد نکند.
7. polling، rescan کامل و resync پس از reconnect حتی بدون پیام انجام شوند؛ تا این بخش‌ها در
   HiFlow پیاده نشوند، ثبت خودکار در دیتابیس آن محصول انجام نشده است.

## ۶. استقرار و پذیرش

```bash
python manage.py migrate
python manage.py check
```

migration جدید: `billing.0006_paymentauthorization_source_credential_and_more`.
پس از migration، به اپراتور غیرsuperuser مجوز جدید delegation را صریح بدهید؛ هیچ کاربر،
credential یا approver موجود خودکار اختیار مالی نمی‌گیرد. کلید امضا/نگاشت واقعی را آماده کنید،
grant بدهید، credential مالی با org صریح صادر و worker/reconciliation دو طرف را راه‌اندازی کنید.

rollback کور با تأییدهای محصولی pending مجاز نیست؛ اول backup، تعیین تکلیف pendingها و drain
مصرف‌کنندگان انجام شود. migration سابقهٔ مالی قدیمی را دوباره تأیید نمی‌کند.

آزمون مشترک: تأیید از مرکز → کشف در HiFlow، تأیید از HiFlow → مشاهده در مرکز، قطع شبکه
پس از commit، retry/rotation، دو تأیید هم‌زمان، مرجع تکراری در دو سفارش، مبلغ ناسازگار، لغو
credential/grant، شکست ثبت تجاری، و منع دورزدن permission محلی. نتایج واقعی استقرار و broker
باید جداگانه ثبت شوند؛ تست‌های کد جای آزمون E2E و بانک واقعی نیستند.

### اعتبارسنجی انجام‌شده در این checkout

- کل suite روی PostgreSQL موقت: **۱۱۷۲ passed / ۴ skipped**؛ شامل ۳ تست رقابتی مالی جدید
  و ۲۸ تست جدید قرارداد/مجوز/دو مسیر تأیید/دوام داده. skippedها سه تست broker واقعی و یک
  guard مخصوص SQLite هستند.
- کل suite روی SQLite: **۱۱۰۴ passed / ۷۲ skipped**؛ تست‌های row-lock روی این DB اجرا نمی‌شوند.
- Django system check، نبود migration تولیدنشده، Ruff و تولید/اعتبارسنجی OpenAPI موفق‌اند.
- RabbitMQ واقعی، بانک، backend HiFlow و محیط عملیاتی در این جلسه تست نشده‌اند.
