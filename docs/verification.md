# بررسی اجرای مرحله اولیه

این گزارش مربوط به اجرای محلی همین نسخه است؛ اجراشدن CI روی GitHub یا build شدن
Docker را نتیجه نمی‌گیرد. کد commit/push نشده است.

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
