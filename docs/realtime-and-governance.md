# اعلان زنده، انتشار سرویس و حاکمیت مرکزی

این سند قرارداد فعلی افزوده‌شده بر Notifications/Organizations است؛ اجرای production یا اتصال
واقعی HiFlow را ادعا نمی‌کند. داده کاری و permissionهای داخلی محصول همچنان متعلق به محصول‌اند.

## ۱. WebSocket اعلان‌ها

مسیر غیر HTTP API:

```text
/ws/v1/organizations/{organization_id}/notifications/
```

- ASGI با Django Channels و Daphne؛ HTTP APIهای موجود حفظ شده‌اند.
- نشست Django موجود و عضویت فعال همان سازمان لازم است؛ اتصال فقط صندوق شخص جاری را دنبال می‌کند.
- Origin باید با Host هم‌مبدأ باشد و Host در ALLOWED_HOSTS مجاز باشد؛ نبود Origin، query string،
  Origin خارجی و HTTP ناامن در production رد می‌شوند. توکن، رمز و session ID در URL نفرستید.
- production باید WSS و کوکی Secure داشته باشد. خواندن نشست از backend دیتابیسی Django است.
- یک اتصال برای هر سازمان باز؛ ارسال محتوای دلخواه، تغییر اشتراک، read یا عضویت از روی پیام کلاینت نداریم.
- درخواست GET صندوق/دریافت سیگنال/رسیدن پیام به مرورگر هیچ‌کدام read محسوب نمی‌شوند.

پس از اتصال یک سیگنال بازیابی وضعیت ارسال می‌شود:

```json
{"type": "notifications.resync", "organization_id": "<UUID سازمان>"}
```

بعد از تغییر وضعیت قابل‌مشاهده صندوق:

```json
{"type": "notifications.changed", "organization_id": "<UUID سازمان>"}
```

مرورگر پس از هر دو، API صندوق/شمارنده را دوباره می‌خواند. محتوا، شناسه گیرندگان دیگر یا credential
داخل پیام زنده نیست. تغییرات ممکن است coalesce شوند؛ تضمین یک پیام WebSocket به‌ازای هر event نداریم.
این نسخه کانال زنده گزارش مدیریتی receipts ندارد؛ گزارش با GET صریح تازه می‌شود.

### انتخاب اجرایی این نسخه: DB-sampled WebSocket

سرور هر `NOTIFICATION_WS_INTERVAL_SECONDS=3` ثانیه وضعیت commitشده صندوق را با aggregate
شمارش/آخرین زمان ایجاد و خواندن/ترجیح کاربر بررسی می‌کند و فقط هنگام تغییر سیگنال می‌فرستد.
این **WebSocket واقعی با sampling سمت سرور** است، نه polling HTTP از مرورگر و نه push مستقیم
broker در لحظه commit. تأخیر معمول تا یک بازه بررسی به‌علاوه زمان پردازش/شبکه است.

علت انتخاب: بدون افزودن Redis و بدون رقابت روی صف مشترک RabbitMQ، تمام نمونه‌های ASGI
به داده مشترک دیتابیس دسترسی دارند. تغییر rollbackشده دیده نمی‌شود؛ کاربر آفلاین بعداً از API
بازیابی می‌کند. RabbitMQ و publisher برای این مسیر لازم نیستند و رفتار Outbox موجود تغییر نمی‌کند.
هیچ consumer خودکار notification.* که دوباره اعلان بسازد نصب نشده است.

هزینه مهم: بررسی دیتابیس به‌ازای هر اتصال؛ این طراحی بدون load-test ادعای ظرفیت بالا ندارد.
برای مقیاس بالا باید fan-out رویدادمحور مستقل، subscription/مسیر اتصال هر node، backpressure
و fallback/reconciliation طراحی شود؛ نباید چند node به یک صف work-queue مشترک وصل شوند
و انتظار داشت همه اتصال‌ها پیام بگیرند. افزودن backend channel layer به‌تنهایی این مسئله را حل نمی‌کند.

نشست، session_version و عضویت در هر بازه دوباره از DB کنترل می‌شوند؛ لغو/تعلیق حداکثر در
بازه بررسی بعدیِ موفق اتصال را می‌بندد، نه هم‌زمان با commit. تغییر رمز و انقضای نشست نیز اعمال می‌شوند.
DB error اتصال را با 1011 می‌بندد؛ داده حساس خطا به مرورگر فرستاده نمی‌شود.
اتصال پس از `NOTIFICATION_WS_MAX_SECONDS=3600` با کد 4000 برای reconnect می‌چرخد.
4403 یعنی احراز هویت/عضویت/Origin نامعتبر؛ 4400 یعنی پیام کلاینت پشتیبانی نمی‌شود.

### مسئولیت فرانت‌اند

1. با همان مبدأ HTTP و پس از login، WebSocket را باز کند؛ مرورگر cookie را ارسال می‌کند.
2. در resync/changed، درخواست‌ها را debounce/coalesce کرده و APIهای صندوق و شمارنده را بخواند.
3. در reconnect همیشه وضعیت فعلی را بازیابی کند؛ WebSocket آرشیو replay و Last-Event-ID ندارد.
4. reconnect خطاهای موقت با exponential backoff سقف‌دار و jitter؛ برای 4403 retry بی‌نهایت نکند.
5. هنگام logout یا تغییر سازمان، اتصال قبلی و timerها را ببندد؛ پاسخ API فاقد مجوز را نادیده نگیرد.
6. read همچنان POST جدا با CSRF است؛ متن پیام‌ها باید escaped رندر شود.

```javascript
const scheme = location.protocol === "https:" ? "wss:" : "ws:";
const socket = new WebSocket(
  `${scheme}//${location.host}/ws/v1/organizations/${organizationId}/notifications/`
);
socket.onmessage = ({data}) => {
  const event = JSON.parse(data);
  if (["notifications.resync", "notifications.changed"].includes(event.type)) {
    // refreshInboxAndCount باید debounce، کنترل خطا و کنترل مجوز داشته باشد.
    refreshInboxAndCount();
  }
};
// این قطعه فقط قرارداد اتصال است؛ چرخه reconnect/cleanup بالا باید در UI پیاده شود.
```

**فرانت‌اند هیچ کار مستقیمی با RabbitMQ ندارد**؛ نه اتصال AMQP، نه credential و نه مدیریت queue.
رابط HiFlow با مبدأ دیگر در این نسخه مجاز به مصرف مستقیم این cookie/WebSocket نیست؛ SSO/BFF
و اتصال واقعی سرویس خارج از این تغییرند. ارسال برای کاربران سرویس یعنی ورود پیام به صندوق مرکزی آنان.

### اجرا و reverse proxy

```bash
python manage.py migrate
# development: daphne در INSTALLED_APPS فرمان runserver را ASGI می‌کند.
python manage.py runserver 0.0.0.0:8000
# استقرار ASGI؛ تنظیمات production و TLS/proxy معتبر لازم‌اند.
daphne -b 0.0.0.0 -p 8000 config.asgi:application
```

Docker CMD به Daphne تغییر کرده است؛ اجرای gunicorn با config.wsgi، WebSocket را سرو نمی‌کند.
پراکسی باید Upgrade/Connection و Host معتبر را عبور دهد، timeout مناسب و محدودیت اتصال/نرخ
در هر IP/کاربر داشته باشد؛ backend نباید مستقیم در اینترنت قابل دورزدن باشد. TLS headerهای
HTTP را فقط پشت پراکسی مورداعتماد تنظیم کنید. load-test، reconnect storm، کندی کلاینت و پایش
تعداد اتصال/latency/بار DB پیش‌نیاز production است. UI جدید و آزمون واقعی مرورگر/پراکسی ساخته نشده‌اند.

## ۲. تفکیک ارسال اعلان عادی و ابلاغیه

فیلد `category` کافی است و Boolean تکراری is_official نداریم:

- activity: اعلان عادی؛ تنظیم activity_enabled گیرنده محترم است.
- official_notice: الزامی، high و تا اولین read پین؛ گزارش خواندن فقط برای این دسته.
- administrative: همچنان فقط trusted internal service، نه انتخاب در API انتشار کاربر.

مسیرهای قبلی notices و APIهای خصوصی صندوق بدون حذف حفظ شده‌اند. مسیر عمومی انتشار جدید:

```text
GET/POST /api/v1/organizations/{organization_id}/notification-dispatches/
```

```json
{
  "idempotency_key": "<UUID ثابت انتشار>",
  "category": "activity",
  "title": "عنوان",
  "body": "متن ساده",
  "recipient_ids": ["<UUID کاربر عضو>"]
}
```

recipient_ids اختیاری؛ حذف آن یعنی همه اعضای فعال همان سازمان. category پیش‌فرض activity؛
notifications.send برای عادی و notices.send برای رسمی لازم است؛ مالک/admin پیش‌فرض هر دو
را دارند و override طبق قواعد پلتفرم اعمال می‌شود. اعطای notifications.send به‌تنهایی اجازه
ارسال رسمی یا دیدن read دیگران را نمی‌دهد. عنوان ۱۶۰ و بدنه ۴۰۰۰ نویسه، کنترل‌کاراکتر نامجاز رد می‌شود.

## ۳. ارسال برای همه کاربران یک سرویس

```text
GET/POST /api/v1/platform/products/{product_id}/notification-dispatches/
GET/POST /api/v1/organizations/{organization_id}/products/{product_id}/notification-dispatches/
```

همان بدنه بالا با category عادی/رسمی، اما **بدون recipient_ids**. endpoint اول مخصوص مالک
پلتفرم/مدیر سراسری همان سرویس و دومی مخصوص مالک سازمان/مدیر همان سرویس در همان سازمان است.
نقش global حق تعیین مدیر سازمان یا دسترسی به عملیات نامرتبط سازمان نمی‌دهد.

مخاطب، تقاطع این داده‌های مرکزی است:

- حساب فعال + عضویت فعال در سازمان؛
- UserServiceIdentity برای همان محصول؛
- OrganizationServiceIdentity برای همان محصول؛
- در مسیر سازمانی، فقط همان سازمان.

این نگاشت‌ها مدرک وجود یا فعالیت فعلی کاربر در سرویس نیستند؛ فهرست کاربران remote که در
مرکز نگاشت نشده‌اند قابل ارسال نیست. هر کاربر عضو چند سازمان mapped، در هر صندوق سازمان
یک پیام دارد. هیچ credential، حساب یا شناسه remote ساخته نمی‌شود؛ HiFlow تغییری نکرده است.

سقف هم‌زمان هر انتشار **۵۰۰ تحویل user/org** است؛ بیشتر از آن بدون ارسال ناقص 400 می‌گیرد.
پس ارسال نامحدود برای سرویس بزرگ هنوز پشتیبانی نمی‌شود؛ لازم است worker و snapshot
صف‌بندی‌شدهٔ مقیاس‌پذیر جدا اضافه شود، نه دورزدن سقف با retry. درخواست‌ها بودجه مشترک کاربر
NOTICE_SEND_USER_LIMIT دارند؛ ورودی نامعتبر و replay هزینه دارند. GET محدودیت اختصاصی ندارد.

snapshot پس از قفل سازمان‌های منتخب ساخته می‌شود؛ در ارسال سراسری، مجموعه tenantهای اولیه
قبل از گرفتن قفل انتخاب می‌شود و tenantهای جدید متعلق به انتشار بعدی‌اند. نوشتن چند tenant
زیر قفل مرتب‌شده UUID و انتشار زیر قفل governance سریال می‌شود. هیچ I/O شبکه‌ای در آن نیست.
انتشار، تمام تحویل‌ها و Audit/Outbox اتمیک‌اند. replay دقیق، snapshot/read قبلی را حفظ می‌کند؛
تغییر sender/category/content/selector با همان کلید در scope یکسان، dispatch_key_conflict (409).

پاسخ 201 شامل id انتشار، category، organization_id/product_id، recipient_count، delivered_count
و created_at است. recipient_count تعداد تحویل‌های user/org است؛ suppressed عادی در delivered_count
نیست. product_id به پیام‌های صندوق هم اضافه شده و `?product_id=<UUID>` فقط صندوق خود را فیلتر می‌کند.

گزارش رسمیِ انتشار:

```text
GET /api/v1/notification-dispatches/{dispatch_id}/receipts/?read=false
```

همان مجوز فعلی scope انتشار لازم است؛ با لغو مدیریت، دسترسی گزارش نیز قطع می‌شود. گزارش عادی
403 است؛ رسمی شامل گیرنده، username، سازمان، delivered_at/read_at و is_read؛ صفحه‌بندی ۵۰تایی.
این اجازه، صندوق خصوصی عادی دیگران را باز نمی‌کند. GET read ثبت نمی‌کند و read اثبات حقوقی نیست.

رویداد notification.batch_sent فقط recipient_count دارد؛ برای رسمی notice.sent به ازای هر
سازمان ثبت می‌شود. متن، فهرست مخاطبان و کلید در Outbox نیستند. consumer allowlist باید پیش از rollout
به‌روز شود؛ تعریف action جدید به معنی handler خودکار یا پردازش واقعی محصول نیست.

## ۴. پرمیشن‌های me

هر دو alias `GET/PATCH /api/v1/me/` و `/api/v1/accounts/me/` فیلد read-only به نام access دارند:

- access.platform: is_owner، permissions حاکمیت، django_permissions اپراتوری و managed_service_ids.
- access.organizations: فقط عضویت‌های فعال خود کاربر؛ organization_id، role، permissions مؤثر
  پس از override، can_transfer_ownership، can_manage_service_managers و managed_service_ids.

managed_service_ids فقط تخصیص‌های صریح است؛ owner در scope خودش اختیار همه سرویس‌ها را دارد
و لازم نیست برای هر سرویس تخصیص صریح داشته باشد. مدیر هر سرویس در scope خودش می‌تواند اعلان
عادی/رسمی بفرستد و گزارش رسمی همان scope را ببیند؛ مجوز عام سازمانی یا Django دریافت نمی‌کند.
permissions پلتفرم برای non-owner ممکن است خالی باشد ولی managed_service_ids اختیار محدود
او را نشان دهد. مجوزهای داخلی محصول در این خروجی نیستند. access ورودی PATCH نیست؛ me فقط
برای نمایش UI است و تمام عملیات مجوز را مجدد سمت سرور کنترل می‌کنند. login response همچنان
UserSerializer قبلی را دارد؛ برای تصویر کامل دسترسی، me را بخوانید.

## ۵. انتقال مالکیت

مالک کل سامانه، یک رکورد singleton مستقل از staff/superuser است. مهاجرت مالک حدسی ایجاد نمی‌کند.
اپراتور مورداعتماد برای **اولین بار** باید حساب فعال موجود را معرفی کند:

```bash
python manage.py bootstrap_platform_owner --username existing-username
```

این فرمان قابل جایگزینی مالک نیست و پس از initialization خطا می‌دهد. مالکیت مرکزی، خودکار
مجوز staff/superuser یا مجوزهای مدیریت Catalog/Billing نمی‌دهد؛ آن‌ها همچنان مجوزهای اپراتوری
مستقل Django هستند. انتقال مالکیت credential زیرساخت، SMTP، RabbitMQ یا GitHub را تغییر نمی‌دهد.

```text
POST /api/v1/platform/ownership/transfer/
{"user_id": "<UUID کاربر فعال مقصد>", "current_password": "<رمز فعلی مالک>"}

POST /api/v1/organizations/{organization_id}/ownership/transfer/
{"membership_id": "<UUID عضویت فعال مقصد در همان سازمان>", "current_password": "<رمز فعلی مالک>"}
```

پاسخ 204؛ فقط مالک فعلی و رمز صحیح؛ CSRF و بودجه مستقل GOVERNANCE_USER_LIMIT=10 در پنجره
onboarding (یک ساعت پیش‌فرض). رمز نادرست هم بودجه مصرف می‌کند؛ فیلد ناشناخته رد می‌شود.
self-transfer no-op؛ مقصد غیرفعال رد می‌شود. ارسال مجدد توسط مالک قبلی پس از انتقال مجاز نیست.

در سطح سازمان، caller به member تنزل و مقصد owner می‌شود؛ overrideهای هر دو و مدیریت
سرویس سازمانی caller حذف می‌شوند. سایر co-ownerهای قبلی حفظ می‌شوند؛ این عملیات انتقال سهم
اختیار caller است نه حذف تمام مالک‌های سازمان. خرید همچنان فقط owner سازمان است.
در سطح پلتفرم، owner عوض و تخصیص‌های مدیر سراسری caller حذف می‌شود؛ مجوزهای اپراتوری Django
او خودکار حذف نمی‌شوند و باید در offboarding مستقل بازبینی شوند. حساب مقصد هم superuser نمی‌شود.
شکست audit کل انتقال را rollback می‌کند. بدون bypass برای staff/superuser.

## ۶. تعیین مدیر سرویس در دو سطح

```text
GET/PUT /api/v1/platform/products/{product_id}/managers/
GET/PUT /api/v1/organizations/{organization_id}/products/{product_id}/managers/
```

PUT با `{"user_id":"<UUID>","enabled":true}` برای اعطا و false برای لغو، پاسخ 204؛ تکرار no-op.
GET فهرست ۵۰تایی product_id/user_id؛ شامل تخصیص غیرفعال برای امکان لغو است.
مالک پلتفرم فقط سطح سراسری و مالک سازمان فقط سطح سازمان خودش را مدیریت می‌کند. مدیر سرویس
حق ساخت مدیر دیگر یا انتقال مالکیت ندارد. هدف اعطا باید فعال و در سطح سازمان عضو فعال باشد؛
لغو تخصیص غیرفعال هم ممکن است. تعلیق عضویت از service پلتفرم، تخصیص مدیریت سازمانی را پاک می‌کند.
کنترل فعال‌بودن در زمان استفاده هم تکرار می‌شود؛ بازفعال‌سازی حساب برای نقش global نیازمند بازبینی
اپراتوری است چون غیرفعال‌کردن حساب به‌تنهایی تخصیص global را حذف نمی‌کند.

## ۷. مهاجرت، امنیت و آزمون

- organizations/0008: notifications.send؛ rollback override این کد را حذف می‌کند.
- controlplane/0001: ownership، managerها و GovernanceEvent؛ بدون bootstrap خودکار.
- notifications/0004: انتشار و product/dispatch nullable؛ پیام‌ها/ترجیحات/read قبلی حفظ می‌شوند.
- backup و توقف نوشتن قبل rollback لازم است؛ rollback جدول‌های حاکمیت/انتشار سابقه را از بین
  می‌برد و FKهای پیام‌های منتشرشده ممکن است مانع downgrade ساده شوند. از restore آزموده استفاده کنید.
- audit سازمانی انتقال/تغییر مدیر و batch publication در تراکنش است؛ GovernanceEvent تاریخچه
  مرکزی بدون بدنه آزاد و بدون API ویرایش نگه می‌دارد. دسترسی مستقیم DB trusted است؛ tamper-proof نیست.
- همه پاسخ‌های این HTTP APIها no-store؛ session و CSRF مطابق بقیه پروژه. WebSocket مستقل از CSRF
  با Origin دقیق محافظت می‌شود و هیچ mutation را نمی‌پذیرد.
- کنترل اتصال فعال، rollback، چند اتصال و جداسازی گیرندگان با ASGI communicator تست شده؛
  این آزمون واقعی مرورگر/پراکسی و تست بار نیست. شش رقابت واقعی PostgreSQL برای انتقال‌ها،
  انتشار تکراری/متعارض، لغو مدیر و تعلیق گیرنده وجود دارد.

GET همان مسیرهای انتشار، فهرست ۵۰تایی metadata انتشار و شمار تحویل‌ها را برمی‌گرداند.
در scope سازمانی فقط دسته‌ای که مجوز فعلی ارسال آن را دارید دیده می‌شود؛ در scope سرویس
مدیر/مالک همان scope لازم است. read وضعیت اعلان عادی در این فهرست وجود ندارد.


## به‌روزرسانی: metadata دسته‌ها و ws-ticket

GET notifications/categories و POST notifications/ws-ticket زیر سازمان اضافه شده‌اند.
اتصال cookie قدیمی حفظ شده؛ حالت اختیاری notifications.ticket.v1 با اولین پیام احراز هویت
تیکت کوتاه‌عمر/یک‌بارمصرف استفاده می‌کند. تیکت در URL نیست و Origin هم‌مبدأ همچنان لازم است.
[قرارداد و نمونه فرانت‌اند](notification-metadata-and-tickets.md) بر توضیح قبلی «هیچ پیام
کلاینتی پذیرفته نمی‌شود» فقط در مرحله احراز هویت ticket-mode مقدم است. بعد از ورود، کانال
همچنان read-only است و APIهای قبلی مرجع داده‌اند.
