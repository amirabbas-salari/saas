# ترتیب تکمیل اپ‌ها

> نسخهٔ اتصال فعلی: [راهنمای نهایی HiFlow با پرداخت دستی و provisioning](hiflow-connection-runbook.md).
> بخش‌های تاریخی این سند دربارهٔ نبود provisioning، رسید یا adapter با این راهنما تکمیل می‌شوند.

> به‌روزرسانی: [مرحلهٔ اول اتصال سرویس](service-integration.md) پیاده شده است:
> احراز هویت opaque backend، allowlist سازمان/محصول و API خواندن mapping/export/ack.
> اشاره‌های تاریخی به نبود adapter مرکزی با این سند تکمیل می‌شوند؛ خود HiFlow، SSO،
> provisioning، پرداخت آنلاین و reconciliation خودکار هنوز پیاده نشده‌اند.

اصل کار: **هر مرحله یک اپ**؛ دامنه و موارد خارج از دامنه روشن، منطق نوشتن در service،
خواندن در selector، API و Swagger هم‌زمان با پیاده‌سازی، تست مجوز/tenant/rollback و در صورت
نیاز هم‌زمانی واقعی PostgreSQL، سپس مستندات و گزارش نتیجه. «تکمیل» برای قرارداد همان مرحله
است؛ معادل آماده‌بودن کل پلتفرم برای production نیست.

| ترتیب | اپ | وضعیت و شرط خروج |
| --- | --- | --- |
| ۱ | Accounts | قرارداد session/profile/password/revocation/security-events موجود و تست‌شده؛ OIDC/MFA/recovery مرحله جدا با انتخاب IdP است |
| ۲ | Organizations | قرارداد چندسازمانی، دعوت حساب موجود/جدید با لینک دستی یا صف ایمیل، signup+member اتمیک، نقش/override و حفاظت مالک؛ تعطیلی سازمان خارج از قرارداد است |
| ۳ | Catalog | تکمیل‌شده: خواندن محصول/قابلیت، مدیریت مرکزی با مجوز، تاریخچه اتمیک، idempotency، Swagger و تست‌های PostgreSQL؛ [قرارداد](catalog.md) |
| ۴ | Entitlements | تکمیل‌شده در دامنه فعلی: grant سازمان، وضعیت/ظرفیت تجاری، snapshot بدون مجوز فردی، ابزار مرکزی مجوزدار، اعتبارسنجی و replay، تست رقابت/ابطال و Swagger؛ کاربران/مجوزهای محصول در خود محصول؛ [قرارداد](entitlements.md) |
| ۵ | Audit | تکمیل‌شده در دامنه فعلی: فیلتر/جزئیات tenant-safe، allowlist متادیتا، index، تراکنش و Swagger؛ retention فعلاً بدون حذف خودکار و نیازمند تصمیم production؛ [قرارداد](audit.md) |
| ۶ | Integrations | RabbitMQ انتخاب و adapter/worker/confirm/retry/قرنطینه/replay و قرارداد/receipt/checkpoint پیاده شد؛ تست broker واقعی برای CI اضافه شده و هنوز محلی اجرا نشده؛ handler محصول و snapshot/reconciliation همچنان جدا؛ [قرارداد](integrations.md) |
| ۷ | Billing | پرداخت دستی/IRR/پلن محصول/تمدید ماهانه دستی با انتخاب کاربر؛ سفارش owner، تأیید اپراتور و grant اتمیک، تست رقابت و Swagger پیاده شد؛ مالیات قانونی/درگاه/refund جدا؛ [قرارداد](billing.md) |
| ۸ | Usage/Credits | با انتخاب کاربر: کیف سازمان/محصول، تخصیص دستی، موجودی بدون انقضا، رزرو/مصرف و مصرف‌کننده داخلی؛ ledger و بررسی سازگاری، Swagger و رقابت PostgreSQL پیاده شد؛ سرویس مستقل/اتصال Billing جدا؛ [قرارداد](usage.md) |
| ۹ | Notifications | با انتخاب کاربر فقط in-app/ایجاد داخلی/ترجیحات کاربر×سازمان؛ صندوق خصوصی، unread/read، suppression پایدار، dedupe، Swagger و رقابت PostgreSQL پیاده شد؛ کانال خارجی و اتصال خودکار جدا؛ [قرارداد](notifications.md) |
| ۱۰ | اتصال HiFlow | قرارداد سرویس مستقل، هویت سرویس، snapshot/reconciliation، gate تمام HTTP/WS و برنامه انتقال/rollback |

ترتیب وابستگی ممکن است برای تصمیمی مثل انتخاب IdP یا broker نیاز به توقف داشته باشد؛
به‌جای انتخاب حدسی سرویس خارجی، تصمیم لازم صریح مطرح می‌شود. endpoint یا اپ خالی به‌عنوان
قابلیت تکمیل‌شده شمرده نمی‌شود. Swagger و تست پوشش مسیرها برای **تمام APIهای بعدی** الزامی است.

درخواست جدید: ثبت‌نام username/password و ساخت سازمان آزاد به Accounts/Organizations اضافه شد؛
نگاشت شناسه زیرسرویس user/org در سمت مرکزی پیاده شد. [قرارداد](onboarding-and-identities.md).
اتصال واقعی HiFlow/SSO و نگهداری شناسه مرکزی در آن سرویس هنوز مرحله جداست.

به‌روزرسانی مرزبندی: [ADR تجاری و rollout](commercial-boundary.md) بر تمام اشاره‌های تاریخی seat/گیت فردی مقدم است. HiFlow و آداپتور واقعی هنوز خارج از دامنه‌اند.

## Commercial desired-state (سمت مرکزی، بدون اتصال واقعی HiFlow)

`ProductEntitlementSync` revision مستقل org/product دارد. mutation تجاری، signal
`commercial.entitlements_changed` را با `{product_id, revision}` در همان تراکنش audit/outbox
ثبت می‌کند. برای grantهای قدیمی migration فقط pending ایجاد می‌کند، نه پیام انتقال قدیمی یا
applied ساختگی. transport RabbitMQ همچنان عمومی است و handler HiFlow نصب نشده است.

توابع trusted export/ack، full replace snapshot با mappingهای واقعی و digest قطعی می‌سازند؛
فقط exact exported current revision پس از commit واقعی محصول قابل ack است. publish confirm،
InboxReceipt یا مصرف عمومی رویداد هرگز applied_revision را تغییر نمی‌دهد. owner از API
فقط وضعیت read-only می‌بیند. `blocked_mapping` یعنی رفع نگاشت لازم است؛ پس از رفع آن آداپتور
آینده باید pull/retry reconciliation کند (ایجاد mapping پیام انتقال/موفقیت جعل نمی‌کند).
قرارداد دقیق، نسخه‌بندی، مرز احراز هویت، rollout و الزامات HiFlow در
[commercial-boundary.md](commercial-boundary.md) است. رویدادهای تاریخی seat مجوز فعلی نیستند.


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
