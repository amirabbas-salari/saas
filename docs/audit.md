# Audit — تاریخچهٔ تغییرات سازمان

## دامنه و محدودیت اعتماد

Audit تاریخچهٔ **تغییرات موفق دامنهٔ سازمانی** است: چه عملیاتی، روی چه شناسه‌ای، توسط چه actor
و در چه زمانی رخ داده است. داده‌های کسب‌وکار، AuditEntry و OutboxEvent در یک تراکنش commit
می‌شوند؛ این گزارش جای لاگ امنیتی لبه، تاریخچه تلاش‌های ناموفق ورود، ابزار مالی یا backup نیست.
SecurityEvent حساب، CatalogChange سراسری و تاریخچهٔ tenant عمداً جدا هستند.

این مرحله قرارداد خواندن و فیلتر، دادهٔ مجاز متادیتا، ایندکس‌ها و سیاست نگهداری فعلی را تکمیل
می‌کند؛ ادعای آماده‌بودن کل پلتفرم برای production یا نگهداری قانونی تأییدشده ندارد.

## API خواندن

پیشوند: `/api/v1/organizations/{organization_id}`

| روش | مسیر | رفتار |
| --- | --- | --- |
| GET | `/audit/` | فهرست فیلترپذیر، صفحه‌بندی ۵۰تایی |
| GET | `/audit/{entry_id}/` | جزئیات یک رکورد همان سازمان |

هر دو نیازمند نشست، حساب فعال، عضویت فعال و **audit.view** در همین سازمان‌اند. owner/admin و
نقش auditor در presetها این مجوز را دارند؛ member عادی ندارد. override مجاز سازمانی می‌تواند
آن را اعطا/لغو کند. staff/superuser یا مجوز مدیریت مرکزی Catalog/Entitlements هیچ bypass ندارند.

- نبود نشست: 403؛ نبود عضویت فعال/سازمان نامعلوم: 404؛ عضو بدون audit.view: 403.
- رکورد ناشناخته یا متعلق به سازمان دیگر: 404.
- **قبل از** اعتبارسنجی فیلتر یا جست‌وجوی entry، مجوز همان سازمان بررسی می‌شود. فیلتر خراب
  راه تشخیص داده‌های tenant دیگر نیست. فیلتر actor یا target lookup حساب/منبع انجام نمی‌دهد.
- داده فقط UUID actor را برمی‌گرداند؛ ایمیل، username، پروفایل زنده یا اطلاعات outbox افشا نمی‌شود.
  خروج actor از سازمان تاریخچه را پاک نمی‌کند. actor تهی، یعنی actor ثبت نشده است، نه اثبات
  اینکه عملیات حتماً خودکار بوده؛ رویدادهای داخلی قدیمی یا trusted writer بدون actor نیز تهی‌اند.
- تمام پاسخ‌ها از جمله خطاها `no-store` هستند؛ مجوز در هر درخواست دوباره از DB بررسی می‌شود.
- POST/PUT/PATCH/DELETE نداریم؛ مدل در Django Admin هم ثبت نشده است.

ساختار خروجی هر رکورد همان قرارداد قبلی است:

```json
{
  "id": "entry-uuid",
  "actor_id": null,
  "action": "entitlement.revoked",
  "target_id": "grant-uuid",
  "metadata": {},
  "created_at": "2026-11-30T12:00:00Z"
}
```

شناسه‌های متن بالا صرفاً نام جایگزین‌اند؛ در درخواست واقعی UUID معتبر استفاده کنید.
فهرست envelope استاندارد `{count, next, previous, results}` دارد.

### فیلترهای فهرست

همه اختیاری‌اند و با **AND** ترکیب می‌شوند؛ هر پارامتر فقط یک بار مجاز است.

| پارامتر | قرارداد |
| --- | --- |
| `action` | تطبیق دقیق case-sensitive با کد نقطه‌دار، حداکثر ۱۰۰ نویسه، مثل `seat.assigned`؛ بدون فاصله ابتدا/انتها |
| `actor_id` | UUID دقیق actor؛ نه ایمیل/نام حساب |
| `target_id` | UUID دقیق شیء هدف؛ نوع هدف از action فهمیده می‌شود |
| `system_only` | فقط `true` یا `false`؛ true یعنی actor تهی و false یعنی actor غیرتهی |
| `created_after` | حد پایین **شامل**، ISO-8601 با offset صریح، مانند `2026-11-30T00:00:00Z` |
| `created_before` | حد بالا **غیرشامل**، ISO-8601 با offset صریح |
| `page` | صفحه‌بندی استاندارد قبلی؛ پیش‌فرض ۱ و اندازه ثابت ۵۰، `last` نیز قابل استفاده است |

`system_only=true` با actor_id تناقض دارد و 400 می‌گیرد؛ false با actor_id مجاز است.
اگر هر دو زمان ارسال شوند باید `created_after < created_before` باشد. تاریخ بدون ساعت، ساعت
بدون offset، UUID خراب، action ناسالم، فیلتر خالی، کلید ناشناخته یا تکراری (حتی page) 400 با
خطای serializer می‌گیرند. UUID/action معتبر ولی بدون نتیجه، 200 با فهرست خالی است؛ هیچ حساب
یا منبعی صرفاً به‌خاطر فیلتر وجودسنجی نمی‌شود. صفحه نامعتبر یا خارج از محدوده 404 است.

```text
GET /api/v1/organizations/{org}/audit/?action=seat.assigned&system_only=false&page=1
GET /api/v1/organizations/{org}/audit/?created_after=2026-11-01T00%3A00%3A00Z&created_before=2026-12-01T00%3A00%3A00Z
```

در offsetهای مثبت، علامت `+` را `%2B` encode کنید یا از Z استفاده کنید. Swagger این کار را
انجام می‌دهد. metadata search، raw lookup مثل `actor__email`، organization override، ordering
دلخواه، search آزاد، page_size دلخواه یا خروجی CSV/دانلود bulk اضافه نشده‌اند. رکورد جزئیات
فیلترپذیر نیست؛ شناسه مسیر مشخص‌کنندهٔ آن است.

ترتیب ثابت `-created_at, id` است؛ UUID ascending شکستن تساوی timestamp را قطعی می‌کند، نه ترتیب
علّی تغییرات. شماره صفحه یک مشاهده زنده است؛ درج هم‌زمان می‌تواند offset صفحات بعد را جابه‌جا
کند. از آن به‌عنوان export ثابت، snapshot تراکنشی یا stream دقیقاً یک‌بار استفاده نکنید.
`created_before` بازه را محدود می‌کند اما قرارداد snapshot تضمین نمی‌کند. ترتیب علّی tenant در
aggregate_version رویدادهای Outbox است؛ AuditEntry فعلی این فیلد را اضافه/بازسازی نکرده است.

## قرارداد متادیتای مجاز

`apps/audit/policy.py` فهرست صریح action و فیلدهای مجاز آن است:

| action | کلیدهای مجاز metadata |
| --- | --- |
| `billing.order_created` / `billing.order_cancelled` / `billing.payment_confirmed` | بدون متادیتا مالی؛ فقط target_id در envelope |
| `entitlement.extended` | starts_at، ends_at |
| `usage.allocation` / `usage.reservation` / `usage.consumption` / `usage.release` / `usage.expiration` | product_id؛ target_id شناسه ledger entry، بدون reference خصوصی |
| `notification.created` / `notification.read` / `notification.preference_changed` | بدون متادیتا یا محتوای خصوصی اعلان؛ target_id شناسه Delivery یا Preference |
| `organization.created` | بدون متادیتا |
| `membership.changed` | user_id، role، is_active |
| `membership.access_changed` | user_id، role، overrides |
| `invitation.created` | user_id |
| `invitation.accepted` | user_id، membership_id |
| `entitlement.provisioned` | feature_id، seat_limit، starts_at، ends_at |
| `entitlement.revoked` | بدون متادیتا |
| `seat.assigned` / `seat.released` | grant_id، user_id |

مقادیر نیز نوع محدود دارند: UUID رشته‌ای، role شناخته‌شده، bool واقعی، override شامل فقط کدهای
شناخته‌شده با مقدار bool، ظرفیت int مثبت و timestamp آگاه از timezone. برای سازگاری با
رویدادهای قدیمی کم‌متادیتا، نبود بعضی کلیدهای مجاز پذیرفته می‌شود؛ کلید اضافه پذیرفته نمی‌شود.

`record_change` قبل از افزایش version یا ذخیره در **Audit و Outbox** این قرارداد را بررسی
می‌کند. action ثبت‌نشده، payload غیرobject، کلید اضافی یا مقدار نامعتبر با ValueError رد می‌شود؛
این خطای برنامه‌نویسی است، نه خطای قابل اصلاح کاربر در یک endpoint نوشتن Audit. writer جدید
باید هم‌زمان action و قرارداد کوچک و تایپ‌شده‌اش را به policy و تست اضافه کند. target_id
رزروشده را نمی‌توان داخل payload تزریق و هدف envelope را override کرد.

هرگز request.body، header، password/hash، session/CSRF، access token، invitation token/digest،
reference حساس، متن خطای خام درگاه یا arbitrary JSON را به audit ندهید. این allowlist حداقل‌سازی
داده است، نه ابزار DLP یا مرز امنیتی در برابر کدی که عمداً اطلاعات را در فیلدهای دیگر پنهان کند.

### سازگاری و دفاع هنگام خواندن

در پاسخ API فقط کلیدها و مقادیر مجاز نمایش داده می‌شوند. action قدیمی/ناشناخته metadata برابر
`{}` می‌دهد؛ کلید یا مقدار نامعتبر حذف می‌شود و اگر overrides ناسالم باشد کل آن dictionary
نمایش داده نمی‌شود. این تغییر امنیتی عمدی نسبت به نمایش خام JSON است؛ قرارداد فیلدهای بالایی
ثابت مانده است. **رکورد DB یا رویداد تاریخی Outbox بازنویسی نمی‌شود** و اگر قبلاً داده حساس
ذخیره شده باشد، برای بررسی incident/پاک‌سازی مصوب باید فرایند جدا اجرا شود. این projection
اطلاعات آلوده DB را خودکار پاک نمی‌کند و بر خروجی raw SQL/shell یا مصرف‌کنندهٔ قدیمی اثر ندارد.

برای حفظ نمایش تاریخچه هنگام بازنشسته‌کردن role/permission/action، سازگاری policy تاریخی را
صریح بررسی کنید؛ حذف آن از allowlist می‌تواند فیلدهای قدیمی را در API پنهان کند.

## ثبت، اتمیک بودن و توسعه

ثبت از coordinator موجود `apps.integrations.services.record_change` انجام می‌شود؛ API و selector
هیچ write ندارند. caller باید در business transaction و با قفل Organization باشد. actor_id
باید از هویت تأییدشده service بیاید، نه از دادهٔ کاربر. عملیات دامنه، افزایش version سازمان،
AuditEntry و OutboxEvent یک تراکنش‌اند؛ شکست Audit یا Outbox همه را rollback می‌کند.
خطا را در همان تراکنش گرفته و نادیده نگیرید؛ برای بازیابی جزئی، savepoint صریح لازم است.

خواندن Audit خودش رویداد Audit نمی‌سازد؛ این جدول audit دسترسی خواندن یا درخواست‌های ناموفق
نیست. آن نیاز باید جدا با حریم خصوصی، نرخ و retention لاگ امنیتی طراحی شود. انتقال خارجی
Outbox هنوز at-least-once است؛ این مرحله worker/broker واقعی اضافه نمی‌کند.

این جدول از API append-only است، **نه** WORM، امضاشده یا tamper-proof. مالک DB، shell یا ORM
خام می‌تواند آن را تغییر دهد. ثبت فقط‌خواندنی در admin و PROTECT روی actor/organization جلوی همه
دستکاری‌ها را نمی‌گیرد. نیاز به عدم‌انکار/الزام حقوقی، طراحی ذخیره مستقل و بازبینی امنیتی می‌خواهد.

## ایندکس و نگهداری

migration جدید چهار ایندکس ترکیبی سازمان‌محور اضافه می‌کند: زمان/UUID، action/زمان،
actor/زمان و target/زمان. هیچ index روی arbitrary JSON و هیچ جست‌وجوی سراسری میان tenantها
نداریم. این‌ها مسیرهای فیلتر رایج را پشتیبانی می‌کنند، نه تضمین SLA برای هر ترکیب فیلتر/حجم.

در جدول بزرگ، migration معمولی ایجاد index می‌تواند lock بگیرد؛ قبل از production حجم،
پنجره نگهداری و نیاز به ساخت concurrent مخصوص PostgreSQL را ارزیابی کنید. تست‌ها وجود index
را در SQLite و PostgreSQL بررسی می‌کنند؛ آزمون بار production انجام نشده است.

**سیاست فعلی: هیچ حذف/انقضای خودکار نداریم.** مدت نگهداری تجاری/حقوقی مشخص نشده است؛ عمداً
عدد حدسی یا purge command اضافه نشده است. این رفتار فعلی به معنی تأیید نگهداری نامحدود برای
production نیست. پیش از production باید مدت نگهداری بر اساس کشور/قرارداد، حذف/ناشناس‌سازی
داده شخصی، legal hold، دسترسی اپراتور، archive امن، backup و چرخه حذف backup تعیین شوند.
UUID کاربر و اطلاعات عضویت هم می‌توانند داده شخصی باشند. شمار ردیف/حجم جدول و latency
صفحه‌بندی باید در زیرساخت پایش شوند؛ پایش/archival خودکار در این مرحله ساخته نشده است.

migration فقط index اضافه می‌کند؛ تاریخچه پاک یا backfill نمی‌شود. برای اعمال:

```bash
python manage.py migrate
pytest tests/test_audit.py tests/test_openapi.py -q
python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml
```

هر دو API و تمام query parameterها/خطاهای 400/403/404 در Swagger `/api/docs` مستندند.

ابطال دعوت با `invitation.revoked` ثبت می‌شود؛ metadata آن خالی است. دعوت ایمیلی جدید ممکن است
در invitation.created هنوز user_id نداشته باشد؛ ایمیل، لینک و secret هرگز در audit/outbox نوشته نمی‌شوند.


## به‌روزرسانی ابلاغیه رسمی

Notifications اکنون `official_notice` الزامی با اولویت بالا و پین تا خواندن دارد. مجوز
`notices.send` برای owner/admin پیش‌فرض و برای سایر اعضا قابل اعطا با override است؛ همان مجوز
فقط گزارش خواندن ابلاغیه‌های سازمان را باز می‌کند، نه صندوق خصوصی دیگران. API انتشار و
گزارش زیر `/api/v1/organizations/{organization_id}/notices/` است؛ جزئیات، حدود audience،
idempotency و rollback در [قرارداد Notifications](notifications.md). رویداد `notice.sent`
فقط recipient_count دارد؛ consumer allowlist باید به‌روز باشد. read اثبات حقوقی نیست.


مشاهدهٔ مرکزی staff با مجوزهای صریح Django و عملیات کنترل‌شده: [پنل مدیریت](admin-and-demo.md).
