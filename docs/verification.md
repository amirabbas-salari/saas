# گزارش بررسی‌ها

این گزارش مربوط به اجراهای محلی است؛ اجراشدن CI روی GitHub یا build شدن Docker را نتیجه نمی‌گیرد.

## Swagger و پوشش تمام APIها — آخرین اجرا

- PostgreSQL واقعی موقت: **۲۰۲ تست موفق، ۱ skip** (guard مخصوص SQLite).
- SQLite: **۱۹۷ تست موفق، ۶ skip** (تست‌های مختص PostgreSQL).
- ۱۰ تست جدید برای اعتبارسنجی schema و برابری مسیر/متدهای URL resolver با OpenAPI،
  خلاصه/شرح/tag، یکتایی operationId، UUID، صفحه‌بندی، فیلدهای اجباری PATCH، aliasها،
  پاسخ‌های بدون بدنه، خطاهای دامنه و session/CSRF اضافه شد.
- **۲۵ مسیر / ۲۹ عملیات** مستند است؛ هر API جدید زیر api/health باید از تست پوشش عبور کند.
- دسترسی UI با نشست واقعی، redirect ورود، محافظت schema، no-store، وجود assetهای محلی،
  چرخش CSRF بعد از login، رد توکن قبلی و بسته‌شدن نشست پس از logout آزموده شد.
- JavaScript رندرشده interceptor با Node.js اجرا شد: خواندن توکن جدید در هر mutation،
  حذف header قدیمی با حروف متفاوت، و نفرستادن CSRF/credentials به origin خارجی.
  این آزمون جای آزمون E2E مرورگر واقعی را نمی‌گیرد؛ CI اکنون Node.js را صریح نصب می‌کند.
- lint/format، system check، نبود migration جاافتاده و OpenAPI با validate/fail-on-warn موفق‌اند.
- assetها با sidecar pin شده و بدون CDN هستند. production همچنان به collectstatic و static server نیاز دارد.
- pgserver فقط ابزار موقت تست بود؛ وابستگی runtime نیست. Docker و مرورگر واقعی اجرا نشده‌اند.

## انتخاب خودکار دیتابیس — گزارش اجرای قبلی

- PostgreSQL واقعی موقت: **۱۹۲ تست موفق، ۱ skip** (guard مخصوص SQLite).
- SQLite: **۱۸۷ تست موفق، ۶ skip** (تست‌های مختص PostgreSQL).
- ۳۶ تست تنظیمات اضافه شد: نبود/ناقص/خالی بودن متغیرها، انتخاب PostgreSQL با اطلاعات کامل،
  پورت اختیاری و پورت نامعتبر، خواندن .env بدون export، اولویت محیط سیستم، حفظ رمز literal،
  عدم جست‌وجوی .env والد، انتخاب settings از فایل و جلوگیری از SQLite در production/TEST_POSTGRES.
- lint/format، system check بدون USE_SQLITE، نبود migration جاافتاده و اعتبارسنجی OpenAPI موفق بودند.
- وابستگی python-dotenv اضافه شده؛ pgserver صرفاً ابزار PostgreSQL موقت آزمون بود و وابستگی برنامه نیست.
- Docker در این مرحله اجرا نشده است؛ پیش از اجرای Compose باید اطلاعات PostgreSQL در .env کامل شود.

## عضویت دعوت‌محور و مجوزهای پلتفرم — گزارش اجرای قبلی

- PostgreSQL واقعی موقت: **۱۵۶ تست موفق، ۱ skip** (guard مخصوص SQLite).
- SQLite: **۱۵۱ تست موفق، ۶ skip** (تست‌های نیازمند قفل/تحویل PostgreSQL).
- موارد جدید: provisioning مرکزی با مجوز صریح، بسته‌بودن POST سازمان، ورود عضو فقط با دعوت،
  نقش‌های آماده و allow/deny، تفکیک مجوز یک کاربر در دو سازمان، نبود bypass برای staff،
  جلوگیری از self-escalation و اعطای مجوز نداشته، پاک‌شدن مجوزها/صندلی‌ها پس از تعلیق،
  اتمیک بودن تغییر دسترسی و event، و تفکیک مدیریت صندلی از استفاده محصول.
- رقابت لغو مجوز seats.manage با تخصیص صندلی روی PostgreSQL آزموده شد؛ عمل فقط زمانی
  موفق است که پیش از لغو مجوز، زیر همان قفل سازمان commit شود.
- command داده demo با اپراتور مرکزی و پذیرش دعوت هم آزموده شد.
- lint/format، system check، نبود migration جاافتاده و اعتبارسنجی OpenAPI همگی موفق بودند.
- از pgserver صرفاً برای PostgreSQL موقت آزمایش استفاده شد؛ Docker و یکپارچه‌سازی واقعی HiFlow
  در این مرحله اجرا نشده‌اند. تست‌های این گزارش محلی‌اند، نه نتیجه اجرای GitHub Actions.

## مرحله accounts — گزارش اجرای قبلی

- PostgreSQL واقعی موقت: **۱۲۱ تست موفق، ۱ skip** (guard مخصوص SQLite).
- SQLite: **۱۱۷ تست موفق، ۵ skip** (تست‌های هم‌زمانی/تحویل نیازمند PostgreSQL).
- ۷۰ تست accounts به مجموعه اولیه اضافه شده است؛ تست‌های قبلی هم همچنان موفق‌اند.
- تست‌های accounts شامل CSRF ورود ناشناس، Origin غیرمجاز، چرخش session/CSRF، محدودیت
  ورود مشترک API و فرم‌های admin، جعل XFF، افشانشدن وجود حساب، منع mass assignment،
  validatorهای رمز، حفظ نشست فعلی و ابطال نشست‌های دیگر، تکرار خروج، cookie کپی‌شده،
  محدودسازی تاریخچه امنیتی به صاحب حساب، پشتیبانی key rotation و rollback تغییر رمز هستند.
- دو تست جدید رقابت PostgreSQL: حفظ سقف تلاش ورود و جلوگیری از گم‌شدن افزایش نسخه ابطال نشست.
- یک تست ورود با PBKDF2 واقعی هم اجرا شده است؛ تست‌های عادی از hasher سریع مخصوص تست استفاده می‌کنند.
- lint/format، system check، بررسی نبود migration جاافتاده و اعتبارسنجی OpenAPI اجرا می‌شوند.
- ابزار `pgserver` صرفاً برای PostgreSQL موقت محیط آزمون نصب شد؛ به dependencies برنامه اضافه نشده است.
- Docker، IdP، SMTP و استقرار عمومی در این مرحله اجرا/تست نشده‌اند.

## گزارش اولیه — پیش از توسعه accounts

- `ruff check .` و `ruff format --check .`: موفق.
- `manage.py check` با تنظیمات توسعه: بدون issue.
- `makemigrations --check --dry-run`: بدون تغییر مدل ثبت‌نشده.
- تولید OpenAPI با `--validate --fail-on-warn`: موفق.
- pytest روی SQLite: ۴۹ تست موفق؛ ۳ تست وابسته به PostgreSQL ردشده از اجرا (skip).
- pytest روی PostgreSQL واقعی موقت: ۵۱ تست موفق؛ فقط guard مخصوص SQLite اجرا نشده است.
  در این محیط Docker موجود نبود؛ برای اجرای PostgreSQL موقت از بسته ابزار `pgserver`
  خارج از وابستگی‌های پروژه استفاده شد. داده‌های سرور آزمایشی حذف شده‌اند.
- رقابت هم‌زمان آخرین صندلی و حفظ آخرین مالک روی PostgreSQL آزموده شد.
- `check --deploy` با تنظیمات production و secret/host آزمایشی: دو هشدار مربوط به
  `SECURE_HSTS_INCLUDE_SUBDOMAINS` و `SECURE_HSTS_PRELOAD`. این دو عمداً بدون تصمیم دامنه
  و زیرساخت فعال نشده‌اند؛ فعال‌سازی بی‌بررسی روی همه زیردامنه‌ها مناسب نیست.
- Dockerfile و Compose نوشته شده‌اند اما در این محیط build/run نشده‌اند.
- integration با IdP، درگاه، broker و HiFlow وجود ندارد و آزموده نشده است.

در CI از سرویس PostgreSQL 16 و Python 3.12 استفاده می‌شود؛ برای راه‌اندازی محلی و اجرای
همین بررسی‌ها به README مراجعه کنید. تست‌های موفق جای بازبینی امنیتی و آزمون بار production نیستند.
