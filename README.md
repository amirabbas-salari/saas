# SaaS Platform — Django backend

**اتصال HiFlow (پرداخت دستی + هویت فدره‌شده):** [قرارداد، استقرار و قدم‌های بعد](docs/hiflow-connection-runbook.md).

[مرحلهٔ اول اتصال امن سرویس‌ها و APIهای جدید](docs/service-integration.md)

هسته اولیه یک پلتفرم چندمحصولی و چندسازمانی با معماری **Modular Monolith**.
این نسخه شروع پیاده‌سازی است، نه محصول کامل یا آماده production.

- [مرز تجاری، قرارداد آیندهٔ HiFlow و مهاجرت](docs/commercial-boundary.md)
- [معماری، فرض‌ها، محدودیت‌ها و مراحل بعد](docs/architecture.md)
- [قرارداد API و رویدادها](docs/api.md)
- [ماژول Accounts: API، امنیت و راهنمای استفاده](docs/accounts.md)
- [دعوت ایمیلی/لینک دستی و ثبت‌نام همراه عضویت](docs/invitation-onboarding.md)
- [عضویت دعوت‌محور، مجوزهای سازمانی و سکشن‌ها](docs/organization-access.md)
- [Catalog: کاتالوگ، API و مدیریت مرکزی متادیتا](docs/catalog.md)
- [Entitlements: حق استفادهٔ تجاری سازمان و عملیات مرکزی](docs/entitlements.md)
- [Audit: تاریخچه سازمان، فیلترها و سیاست نگهداری](docs/audit.md)
- [Integrations: RabbitMQ، worker، retry، قرنطینه و replay](docs/integrations.md)
- [Billing: پلن ماهانه و پرداخت دستی ریالی](docs/billing.md)
- [Usage/Credits: کیف محصولی، رزرو، مصرف و دفترکل](docs/usage.md)
- [Notifications: صندوق خصوصی و ترجیحات سازمانی](docs/notifications.md)
- [ثبت‌نام، ساخت سازمان و نگاشت شناسهٔ زیرسرویس‌ها](docs/onboarding-and-identities.md)
- [ترتیب تکمیل اپ‌ها و شرط خروج هر مرحله](docs/implementation-plan.md)

## پیاده‌سازی‌شده

- Django 5.2 LTS + DRF، User سفارشی UUID، session و CSRF.
- Accounts: API ورود/خروج، پروفایل، تغییر رمز، ابطال همه نشست‌ها، تاریخچه امنیتی و محدودیت ورود مشترک در DB.
- عضویت چندسازمانی دعوت‌محور؛ نقش‌های آماده + مجوزهای جزئی مختص هر عضویت؛ محافظت از آخرین مالک.
- ثبت‌نام فعال username/password و ساخت سازمان توسط خود کاربر؛ provisioning مرکزی نیز مجاز است.
- فهرست سازمان‌ها/مجوزهای پلتفرم و سکشن‌های محصول با وضعیت تجاری سازمان، نه permission کاربران محصول.
- دعوت حساب موجود یا فرد جدید با لینک دستی یا صف ایمیل؛ ثبت‌نام+عضویت member اتمیک و صفحهٔ پذیرش `/join/`.
- خرید/سفارش سازمان فقط توسط owner؛ نقش admin یا override مجوزها این شرط را دور نمی‌زند.
- Catalog: فهرست/جزئیات محصول و قابلیت، مدیریت مرکزی idempotent با مجوز صریح و تاریخچه اتمیک.
- Catalog نمای فروش قابلیت تعریف‌شده در محصول: نام، توضیح و شناسهٔ ارتباط پایدار واقعی.
- Entitlements: provisioning/ابطال/تمدید تجاری سازمان؛ ظرفیت خریداری‌شده را محصول اعمال می‌کند.
- بازنشستگی API تخصیص فردی مرکزی با حفظ داده‌های legacy؛ کاربران/نقش‌ها/permissionهای محصول در خود محصول.
- desired-state نسخه‌دار و پیگیری sync؛ بدون آداپتور واقعی HiFlow، وضعیت applied ادعا نمی‌شود.
- Audit سازمانی فیلترپذیر و جزئیات فقط‌خواندنی، متادیتای allowlistشده و ثبت اتمیک با Outbox.
- adapter RabbitMQ با confirm، worker انتشار/مصرف، retry محدود، قرنطینه و replay اپراتوری.
- Inbox/checkpoint برای dedupe و کنترل ترتیب DB؛ consumer بدون handler واقعی شروع نمی‌شود.
- Swagger UI برای تمام APIهای موجود، شامل health؛ قرارداد OpenAPI و تست خودکار پوشش مسیرها.
- Billing دستی ریالی: پلن immutable چندقابلیتی، سفارش مالک، تأیید اپراتور و تمدید ماهانه اتمیک.
- Usage/Credits: کیف مستقل محصول/سازمان، تخصیص مرکزی، رزرو/مصرف، انقضای رزرو و بررسی دفترکل.
- Notifications: صندوق خصوصی in-app، ابلاغیهٔ پین‌شده/اولویت‌بالا، مجوز ارسال و گزارش خواندن؛ ترجیحات مستقل کاربر/سازمان.
- ثبت‌نام عمومی نام کاربری/رمز، ساخت سازمان توسط کاربر و نگاشت مرکزی شناسه کاربران/سازمان‌ها به محصولات.
- migration، تست API/دامنه/CSRF/هم‌زمانی و CI با PostgreSQL.

**هنوز انجام نشده:** OIDC/SSO، درگاه پرداخت/تمدید خودکار/صورتحساب مالیاتی، خرید بسته اعتبار، اتصال HiFlow،
تأیید ایمیل عمومی، راه‌اندازی SMTP واقعی دعوت، کانال‌های ایمیل/SMS/push اعلان، handler واقعی HiFlow، reconciliation و مهاجرت legacy.
آزمون واقعی RabbitMQ برای CI تنظیم شده ولی در محیط محلی این مرحله اجرا نشده است؛ [محدودیت‌ها](docs/integrations.md).

## دعوت و خرید

برای دعوت کاربر موجود، `user_id` بدهید؛ برای لینک ثبت‌نام قابل ارسال دستی،
`delivery=link` بدون user_id؛ و برای ارسال ایمیل، `delivery=email` همراه email.
دریافت‌کننده با ساخت حساب از دعوت معتبر، مستقیماً member همان سازمان می‌شود؛ نقش owner،
اختیار خرید یا permission محصول نمی‌گیرد. حساب موجود باید وارد شود و دعوت را بپذیرد.

ارسال واقعی ایمیل نیازمند تنظیم origin مطلق و SMTP در `.env` و اجرای دوره‌ای
`python manage.py send_invitation_emails --limit 100` است؛ در حالت تنظیم‌نشده 503 است،
نه ارسال موفق ساختگی. لینک دستی بدون SMTP کار می‌کند. [جزئیات و ملاحظات امنیتی](docs/invitation-onboarding.md).

## اجرای محلی با Docker (پیشنهادی)

```bash
cp .env.example .env
# پیش از Compose، در .env مقدارهای POSTGRES_DB/USER/PASSWORD را پر کنید و POSTGRES_HOST=db بگذارید.
# نمونه توسعه: DB=saas، USER=saas، PASSWORD=local-development-only
docker compose up --build
# در ترمینال دیگر؛ یک اپراتور مرکزی بسازید (مثلاً با username=central-admin):
docker compose exec web python manage.py createsuperuser
# برای داده نمایشی؛ رمز حساب‌های demo به‌صورت تعاملی پرسیده می‌شود:
docker compose exec web python manage.py bootstrap_demo --operator central-admin --service-feature-id "$HIFLOW_PROJECTS_FEATURE_ID"
```

Swagger: `http://localhost:8000/api/docs` (بدون نیاز به ورود).
Schema: `http://localhost:8000/api/v1/schema/` (بدون نیاز به ورود).
API: `http://localhost:8000/api/v1/organizations/`.
ورود با حساب demo: `http://localhost:8000/api-auth/login/`.
برای مدیریت متادیتا توسط اپراتور مرکزی، [فرمان sync_catalog](docs/catalog.md#مدیریت-مرکزی-از-فرمان-عملیاتی) موجود است.
برای ایجاد projection نمایشی نیز `HIFLOW_PROJECTS_FEATURE_ID` را از شناسهٔ واقعی قابلیت محصول تنظیم کنید؛ مقدار ساختگی پیش‌فرض نداریم.
کاربر demo دسترسی ادمین ندارد. به‌جز login/register عمومی، برای POST/PUT/PATCH/DELETE از session + CSRF استفاده کنید؛
نشست ایجادشده از صفحه ورود قابل استفاده در frontend هم‌مبدأ است.
Compose فقط برای توسعه است و PostgreSQL را روی میزبان publish نمی‌کند.

### فعال‌کردن RabbitMQ اختیاری

در `.env`، RABBITMQ_USER/PASSWORD و INTEGRATIONS_RABBITMQ_URL را با اطلاعات خود پر کنید؛
PostgreSQL نیز باید کامل تنظیم باشد. URL در شبکه Compose از host برابر rabbitmq استفاده می‌کند.

```bash
docker compose --profile messaging up --build
docker compose exec web python manage.py outbox_status
```

این profile سرویس RabbitMQ و publisher را اضافه می‌کند؛ consumer پیش‌فرض فعال نیست تا handler
واقعی ثبت شود. replay و تنظیمات TLS/ACL و محدودیت تست واقعی در [راهنمای Integrations](docs/integrations.md) است.

## اجرای سریع بدون Docker (SQLite؛ فقط بررسی محلی)

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
# بدون .env هم SQLite انتخاب می‌شود؛ در صورت نیاز:
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser  # مثال: central-admin
python manage.py bootstrap_demo --operator central-admin --service-feature-id "$HIFLOW_PROJECTS_FEATURE_ID"
python manage.py runserver 0.0.0.0:8000
```

### استفاده از Swagger

آدرس `/api/docs` را روی همان دامنه و پورت برنامه باز کنید؛ مشاهدهٔ Swagger و schema
بدون ورود آزاد است. فقط اجرای APIهای محافظت‌شده نیازمند نشست و مجوز مربوطه است.
برای ساخت حساب محلی از `createsuperuser` بالا استفاده کنید؛ برای دیدن داده سازمانی،
`bootstrap_demo` را اجرا و با کاربر demo وارد شوید. superuser به‌تنهایی مجوز سازمان ندارد.

در Swagger، **Try it out → Execute** از نشست مرورگر استفاده می‌کند و CSRF را برای
درخواست‌های تغییردهنده خودکار از کوکی جاری می‌خواند، حتی بعد از چرخش توکن هنگام login.
نیازی به چسباندن session cookie یا Bearer token در **Authorize** نیست. logout و revoke-all
دسترسی نشست به APIهای محافظت‌شده را می‌بندند، اما مستندات همچنان قابل مشاهده‌اند.
فایل‌های Swagger از خود برنامه و بدون CDN هستند؛ تنظیمات production به سرویس static
نیاز دارد (جزئیات در [راهنمای API](docs/api.md#swagger-ui)).
هر API جدید باید schema کامل داشته باشد؛ تست پوشش مسیرها و اعتبارسنجی CI این قرارداد را کنترل می‌کنند.

### انتخاب خودکار دیتابیس و خواندن .env

فایل `.env` ریشه پروژه خودکار خوانده می‌شود؛ نیازی به `source .env` نیست. متغیرهای محیط
سیستم/کانتینر اولویت دارند، حتی اگر خالی باشند. مقادیر رمز به‌صورت literal خوانده می‌شوند
و عبارت‌هایی مثل `${VALUE}` داخل رمز جایگزین نمی‌شوند.

در تنظیمات local، نبودن فایل یا خالی/ناقص بودن هرکدام از چهار متغیر ضروری زیر، SQLite
را در مسیر `db.sqlite3` ریشه پروژه انتخاب می‌کند:

```dotenv
POSTGRES_DB=saas
POSTGRES_USER=saas
POSTGRES_PASSWORD=your-local-password
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

با پرکردن هر چهار مقدار و راه‌اندازی مجدد، PostgreSQL انتخاب می‌شود؛ پورت اختیاری است
و مقدار پیش‌فرض آن 5432 است. برای Compose از `POSTGRES_HOST=db` استفاده کنید.
`USE_SQLITE=1` برای سازگاری هنوز در local قابل استفاده است؛ اگر قبلاً آن را تنظیم کرده‌اید،
برای انتخاب خودکار PostgreSQL حذفش کنید یا صفر بگذارید.

این fallback **فقط انتخاب تنظیمات در شروع توسعه** است؛ خطای اتصال، رمز اشتباه یا پورت
نامعتبر پس از تنظیم کامل، باعث جابه‌جایی به SQLite نمی‌شود. در production، اطلاعات
PostgreSQL باید کامل باشد و SQLite یا تنظیم ناقص با خطای صریح رد می‌شود. حالت
`TEST_POSTGRES=1` هم به همین شکل PostgreSQL واقعی و تنظیم کامل می‌خواهد.

پس از تعویض backend، `python manage.py migrate` را برای دیتابیس مقصد اجرا کنید.
داده‌های SQLite خودکار به PostgreSQL منتقل نمی‌شوند؛ انتقال داده نیازمند فرایند جداگانه است.

SQLite تضمین قفل سطر/کنترل رقابت ندارد؛ برای استقرار یا آزمون نهایی استفاده نشود.
تحویل outbox روی SQLite عمداً خطا می‌دهد. هیچ رمز یا کاربر پیش‌فرض خودکار ساخته نمی‌شود.
در preview از نشانی همان preview استفاده کنید؛ frontend نباید localhost کاربر را برای API صدا بزند.

## تست و بررسی کیفیت

```bash
. .venv/bin/activate
ruff check .
ruff format --check .
pytest -q  # SQLite: تست‌های مختص PostgreSQL skip می‌شوند
python manage.py makemigrations --check --dry-run
python manage.py spectacular --file /tmp/openapi.yaml --validate --fail-on-warn
```

برای همه تست‌های هم‌زمانی با PostgreSQL:

```bash
# DB role باید مجوز ساخت test database داشته باشد؛ هرگز DB production را هدف نگیرید.
export TEST_POSTGRES=1 POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5432
export POSTGRES_DB=saas POSTGRES_USER=saas POSTGRES_PASSWORD='your-local-password'
pytest -q
```

یا در محیط Compose (متغیرهای DB از .env خوانده می‌شوند):

```bash
docker compose exec -e TEST_POSTGRES=1 web pytest -q
```

CI همین تست‌ها، migration و اعتبارسنجی schema را روی PostgreSQL 16 اجرا می‌کند.
تست‌ها شامل tenant isolation، نقش‌ها، دعوت منقضی/تکراری، اتمیک بودن outbox/audit،
ظرفیت تجاری، CSRF، retry، dedupe، حفظ آخرین مالک و رقابت revision/ack/ابطال هستند.
`requirements.txt` قفل وابستگی‌هاست؛ هنگام ارتقا، `requirements.in` را هم حفظ و CI را اجرا کنید.

## استقرار

`config.settings.production` secret قوی و hostهای صریح می‌خواهد و HTTPS/secure cookie فعال دارد.
متغیرهای اصلی: `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` (comma-separated),
`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`.

```bash
export DJANGO_SETTINGS_MODULE=config.settings.production
python manage.py check --deploy
python manage.py migrate --noinput  # release job، نه در شروع هر worker
python manage.py collectstatic --noinput
daphne -b 0.0.0.0 -p 8000 config.asgi:application
```

staticfiles باید توسط reverse proxy/storage سرو شود؛ Gunicorn فایل ادمین را سرو نمی‌کند.
TLS باید جلوی سرویس باشد؛ تنظیم proxy header فقط پس از مشخص‌شدن proxy قابل اعتماد.
ایمیج با کاربر non-root اجرا می‌شود. محدودیت ورود محلی در DB اضافه شده است؛ rate limit لبه و
تنظیم امن IP پشت proxy همچنان لازم‌اند. OIDC، broker، مانیتورینگ، backup/restore، سیاست داده
و بازبینی امنیتی پیش‌نیاز انتشار عمومی‌اند؛ این مخزن فعلاً آن‌ها را کامل نمی‌کند.

برای تغییرات accounts، `migrate` را اجرا کنید؛ کاربران نسخه قبلی باید دوباره وارد شوند.
پس از accounts، سیاست تأییدشده عضویت دعوت‌محور و مجوزهای پلتفرم نیز متصل شده است.
جزئیات در [راهنمای accounts](docs/accounts.md) و [مجوزهای سازمانی](docs/organization-access.md) آمده است.


## اعلان زنده و مدیریت مرکزی

WebSocket احرازهویت‌شدهٔ اعلان‌ها با ASGI/Daphne اضافه شد؛ کانال فقط سیگنال بازیابی صندوق
است و مرجع داده HTTP API می‌ماند. انتشار اعلان عادی/ابلاغیه و مخاطبان mapped یک سرویس،
مجوزهای scoped در me، انتقال مالکیت سازمان/پلتفرم و مدیر سرویس در هر دو سطح افزوده شده‌اند.
[قرارداد، APIها، راه‌اندازی و محدودیت‌ها](docs/realtime-and-governance.md).
اجرای WSGI به‌تنهایی WebSocket ندارد؛ RabbitMQ هیچ اتصال یا credential فرانت‌اندی ندارد.


ورود و ثبت‌نام عمومی `/api/v1/accounts/login/` و `/api/v1/accounts/register/` طبق تصمیم
محصول بدون CSRF هستند؛ login برای عملیات بعدی csrf_token می‌دهد. این استثنا شامل
ثبت‌نام از دعوت، logout یا سایر mutationها نیست و خطر login CSRF را می‌پذیرد.


سیاست CSRF اکنون فقط در settings و `config.csrf.PlatformCsrfViewMiddleware` متمرکز است؛
APIها decorator محافظت جدا ندارند. استثناهای فعلی login/register در API_CSRF_EXEMPT_VIEWS
قرار دارند؛ mapping خالی حتی آن دو را محافظت می‌کند. فرانت‌اند همچنان باید برای عملیات
محافظت‌شده هدر CSRF بفرستد؛ [پیکربندی](docs/accounts.md).


## دسته‌های اعلان و تیکت WebSocket

`GET /api/v1/organizations/{organization_id}/notifications/categories/` برای metadata دسته‌ها
و `POST /api/v1/organizations/{organization_id}/notifications/ws-ticket/` برای تیکت
یک‌بارمصرف مقید به نشست/کاربر/سازمان/Origin اضافه شدند. صدور با session+CSRF و handshake
با subprotocol notifications.ticket.v1 و اولین پیام authenticate انجام می‌شود؛ URL تیکت ندارد.
قرارداد، نمونه پاسخ و اتصال فرانت‌اند، حدود و migration در [مستندات تیکت](docs/notification-metadata-and-tickets.md).


## پنل مدیریت و دادهٔ دمو

پنل `/admin/` اکنون داشبورد فارسی، مشاهدهٔ امن سوابق همهٔ دامنه‌ها و مرکز عملیات
`/admin/operations/` دارد. تغییرات مالی، عضویت و اعتبار از سرویس‌های دامنه می‌گذرند؛
ویرایش مستقیم و حذف سوابق بسته است. staff بودن معادل مالکیت سازمان یا محصول نیست.

برای ساخت دادهٔ نمایشی در **دیتابیس محلی جداگانه** و پس از migration:

```bash
python manage.py seed_demo_data
```

مدیر فعال موجود خودکار انتخاب می‌شود؛ اگر مدیری نباشد، فقط در محیط محلی حساب
`demo-showcase-operator` با رمز نمایشی ثابت `DemoPass!123` ساخته و مشخصات ورود پس از
موفقیت در کنسول چاپ می‌شود. رمز شش کاربر مشتری با prompt مخفی گرفته می‌شود؛ رمز یا دسترسی مدیر
موجود تغییر نمی‌کند و حساب موجودی ارتقا نمی‌یابد. دادهٔ واقعی هایفلو یا secret اتصال ساخته
نمی‌شود. فرمان فقط با DEBUG=True اجرا می‌شود و اجرای مجدد همان namespace داده/مدیر/اعتبار
تکراری نمی‌سازد. برای دیتابیس خام ابتدا migrationهای پروژه را اعمال کنید.
[راهنمای کامل پنل، مجوزها و ورود دمو](docs/admin-and-demo.md).
