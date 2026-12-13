# گزارش بررسی‌ها

## seed غیرتعاملی با رمز یکسان — آخرین اجرا

- `python manage.py seed_demo_data` دیگر هیچ prompt/input ندارد؛ رمز شش کاربر مشتری و
  مدیر محلی تازه، همان رمز عمومی دموی درخواست‌شده است. متغیر قبلی رمز خوانده نمی‌شود.
- رمز مشترک پس از ساخت موفق در stderr نمایش داده می‌شود؛ stdout/manifest بدون رمزند.
  حساب‌های قبلی، privilegeها و رمزهای تغییرکرده در retry بازنویسی نمی‌شوند؛ DEBUG guard پابرجاست.
- **۲۹ تست پنل/دمو** و کل SQLite: **۱۰۷۶ موفق، ۶۹ skip**. تست بدون environment و با
  ممنوع‌کردن `input/getpass`، یکسان‌بودن رمز هر هفت حساب تازه را بررسی می‌کند؛ reuse مدیر
  موجود نیز با environment قدیمی، رمز ثابت کاربران و دست‌نخوردن مدیر را بررسی می‌کند.
- Ruff lint/format، Django check، migration drift و diff whitespace موفق‌اند.
  PostgreSQL/broker برای این تغییر مجدداً اجرا نشدند؛ migration تازه‌ای لازم نیست.


## رمز ثابت مدیر دموی جدید — اجرای مرحلهٔ قبل

- فقط مدیر محلی تازه‌ساخته‌شده، رمز نمایشی درخواست‌شده را دریافت می‌کند؛ مشخصات پس از
  موفقیت seed در stderr چاپ می‌شوند. stdout همچنان JSON معتبر و manifest بدون رمز است.
- رمز مدیر موجود تغییر/افشا نمی‌شود؛ اجرای مجدد رمز تغییرکرده را reset نمی‌کند و رمز قدیمی
  را به‌اشتباه چاپ نمی‌کند. خطای ساخت، مدیر جدید را rollback می‌کند و مشخصات چاپ نمی‌شوند.
- **۲۹ تست اختصاصی پنل/دمو** موفق؛ کل SQLite: **۱۰۷۶ موفق، ۶۹ skip**.
- Ruff lint/format، system check، migration drift و diff whitespace موفق‌اند.
- PostgreSQL و broker زنده برای این اصلاح کوچک مجدداً اجرا نشدند؛ نتایج PostgreSQL بخش
  بعدی مربوط به مرحلهٔ قبل‌اند. migration تازه و تغییر سیاست رمز عمومی نداریم.


## اجرای بدون آرگومان seed دمو — اجرای مرحلهٔ قبل

- `python manage.py seed_demo_data` بدون `--operator` اجرا می‌شود: مدیر فعال موجود را با
  ترتیب ثابت انتخاب می‌کند؛ در نبود آن، فقط با DEBUG=True مدیر محلی جدید می‌سازد.
- حساب موجود ارتقا/فعال نمی‌شود، رمز مدیر موجود تغییر نمی‌کند و مدیر تازه نیز همراه کل
  seed در صورت خطا rollback می‌شود. `--operator` صریحِ نامعتبر همچنان خطاست، نه fallback.
- ۸ تست جدید موفق؛ مجموع تست‌های اختصاصی پنل/دمو **۲۶** است. parser بدون آرگومان، مسیر
  prompt، انتخاب مدیر موجود، ساخت مدیر جدید، تکرار بدون prompt، برخورد نام، منع production
  و rollback مدیر جدید پوشش داده شدند.
- کل مجموعه: SQLite **۱۰۷۳ موفق، ۶۹ skip**؛ PostgreSQL واقعی موقت **۱۱۳۸ موفق، ۴ skip**.
  همان guard SQLite و سه تست live RabbitMQ skip هستند؛ سرور/دیتابیس موقت پاک شدند.
- Ruff lint/format **۲۵۹ فایل**، Django check، migration drift و diff whitespace موفق‌اند؛
  migration تازه‌ای لازم نیست. داده‌ای در دیتابیس کاری یا production وارد نشده است.


## پنل مدیریت و بستهٔ دمو — اجرای مرحلهٔ قبل

- کل مجموعه با SQLite: **۱۰۶۵ موفق، ۶۹ skip**.
- کل مجموعه با PostgreSQL واقعی موقت: **۱۱۳۰ موفق، ۴ skip**؛ فقط guard SQLite و سه تست
  RabbitMQ زنده skip شدند. دیتابیس و سرور موقت پس از اجرا پاک شدند.
- **۱۸ تست اختصاصی جدید** برای پنل و دمو موفق‌اند: فهرست/جزئیات همهٔ مدل‌های ثبت‌شده،
  فرم عملیات، جست‌وجو و فیلتر، لینک و UUID اولیه، confirmation و CSRF، منع CRUD مستقیم
  حتی برای superuser، مجوز staff و جلوگیری از reset رمز/خودارتقایی، نگهداری مرز مالکیت،
  پنهان‌ماندن digest/proof/مرجع تسویه، تأیید و ثبت جداگانهٔ پرداخت و retry، replay رویداد و
  سیگنال، seed تکرارپذیر/rollback/ممانعت در production و منع ورود کاربران دمو به admin.
- تست‌های قبلی «عدم ثبت مدل در admin» به قرارداد جدید **ثبت فقط‌خواندنی** ارتقا یافتند؛
  تست HTTP مستقل، add/change/delete تمام مدل‌های دامنه را همچنان مسدود بررسی می‌کند.
- Ruff check/format **۲۵۹ فایل**، `pip check`، Django check، migration drift، `git diff --check`
  و OpenAPI validate/fail-on-warn موفق‌اند. collectstatic با **۱۷۹ فایل** موفق است و CSS جدید
  توسط staticfiles finder پیدا می‌شود.
- schema عمومی همان **۸۱ مسیر / ۹۴ عملیات HTTP** باقی مانده؛ این مرحله UI ادمین اضافه می‌کند،
  نه API عمومی جدید. migration تازه: `controlplane.0002_demodataset`.
- هیچ بانک/SMTP/broker واقعی فراخوانی نشد؛ تست مرورگر بصری/تعاملی و تست بار اجرا نشده‌اند.
  دادهٔ دمو فقط در دیتابیس‌های موقت تست ساخته شد، نه دیتابیس کاری/production.
- راهنما: [پنل مدیریت و دادهٔ دمو](admin-and-demo.md).


## نسخهٔ اتصال HiFlow — پرداخت دستی و provisioning — اجرای مرحلهٔ قبل

- SQLite: **۱۰۴۷ موفق، ۶۹ skip**؛ PostgreSQL واقعی موقت: **۱۱۱۲ موفق، ۴ skip**.
  skipهای PostgreSQL فقط guard مربوط به SQLite و سه تست live RabbitMQ هستند.
- جریان کامل backend: provisioning user با رمز غیرقابل استفاده، سازمان، سفارش delegated،
  تأیید دستی پایدار، رسید Ed25519، شکست ثبت تجاری، بازیابی receipt، ثبت دوباره بدون تمدید اضافی،
  snapshot و ack آزموده شد. تست tamper/binding/rotation و مرجع verifier قابل حمل موفق است.
- چهار رقابت PostgreSQL جدید: تأیید هم‌زمان همان پرداخت، ثبت دوبارهٔ همان receipt، رقابت
  تأیید دو سفارش برای یک دوره و provisioning هم‌زمان یک subject موفق شدند.
- topology محصول با binding دقیق در تست adapter بررسی شد؛ outbox scoped روی PostgreSQL
  برای failure/retry/replay و عدم تغییر event ID/body تست شد. تست شبکهٔ broker واقعی این
  تحویل اجرا نشده است؛ mock transport را جای broker واقعی معرفی نمی‌کنیم.
- migration یک دیتابیس legacy واقعی SQLite با پرداخت قبلی، reference را به namespace مشترک
  منتقل کرد؛ receipt یا credential جعلی ایجاد نکرد و دادهٔ مالی قبلی حفظ شد.
- Ruff check/format **۲۴۱ فایل**، system check، migration drift، pip check، whitespace diff و
  OpenAPI validate/fail-on-warn موفق؛ **۸۱ مسیر / ۹۴ عملیات HTTP**.
- دیتابیس PostgreSQL موقت پس از هر اجرا پاک شد؛ migration/صدور credential/کلید واقعی در
  محیط عملیاتی انجام نشده است. private key تست فقط در tmp_path موقت بود؛ کلید production تولید نشده.
- فایل schema تحویلی: docs/contracts/hiflow-platform-openapi.yaml؛ راهنمای پیکربندی، محدودیت‌ها
  و آزمون مشترک: [runbook](hiflow-connection-runbook.md).
- این نتیجه، گواه production یا اتصال واقعی HiFlow نیست؛ load، مرورگر، TLS proxy، broker ACL،
  restore عملیاتی و local activation/saga داخل مخزن HiFlow باید در staging بررسی شوند.


این گزارش مربوط به اجراهای محلی است؛ اجراشدن CI روی GitHub یا build شدن Docker را نتیجه نمی‌گیرد.

## آداپتور امن سرویس — اجرای پیش از نسخهٔ کامل اتصال

- SQLite: **۱۰۲۰ موفق، ۶۴ skip**؛ PostgreSQL واقعی موقت: **۱۰۸۰ موفق، ۴ skip**.
  skipهای PostgreSQL فقط guard مخصوص SQLite و سه تست broker زنده‌اند؛ RabbitMQ زنده
  در این مرحله اجرا نشده است. دیتابیس موقت پس از اجرا پاک شد؛ داده عملیاتی تغییر نکرد.
- ۳۵ تست جدید غیررقابتی و دو رقابت PostgreSQL برای credential حداقلی، hash-only، scope،
  allowlist محصول/سازمان، HTTPS، منع fallback نشست، expiry/revoke، CSRF، lookup عضویت فعال،
  canonical wire digest، export/ack، revision ناسازگار، rollback audit و ابزار اپراتوری موفق‌اند.
- دو رقابت PostgreSQL: ack شبکه‌ای تکراری idempotent است؛ revoke و ack serialize می‌شوند
  و درخواست بعد از revoke حتماً 401 می‌گیرد. هیچ ادعای دیدن commit دیتابیس remote نداریم.
- Ruff check/format **۲۱۸ فایل**، system check، migration drift، schema validate/fail-on-warn،
  pip check و whitespace diff موفق؛ **۶۶ مسیر / ۷۹ عملیات HTTP**. امنیت OpenAPI مسیرهای
  سرویس serviceBearer است و قرارداد/CSRF مسیرهای قدیمی حفظ شده است.
- ابزار pgserver صرفاً داخل venv برای تست دیتابیس موقت نصب شد؛ dependency runtime اضافه نشد.
- استقرار، صدور credential واقعی، اتصال به HiFlow، تست load/proxy/browser، پرداخت آنلاین،
  SSO و ثبت مؤخر انجام نشده‌اند. [قرارداد و rollout](service-integration.md).

## دسته‌های اعلان و تیکت WebSocket — اجرای پیش از آداپتور سرویس

- SQLite **۹۸۵ موفق، ۶۲ skip**؛ PostgreSQL واقعی موقت **۱۰۴۳ موفق، ۴ skip**.
  skipهای PostgreSQL فقط guard مخصوص SQLite و سه تست live RabbitMQ هستند.
- ۲۰ تست metadata/ticket برای دسته‌ها و نقش/override، عضویت/tenant، CSRF و نشست واقعی،
  secret digest و عدم افشای session، expiry/replay/binding، logout/password/session_version،
  تعلیق/غیرفعال‌سازی، budget، purge و system checks موفق شدند.
- کل WebSocket: ۳۷ تست ASGI، شامل ۱۳ تست جدید ticket-mode، بدون نیاز به کوکی در WS،
  عدم fallback به کوکی، منع replay، tenant اشتباه، auth timeout، شکل/اندازه پیام و logout.
- سه رقابت PostgreSQL جدید: مصرف هم‌زمان فقط یک برنده؛ Origin نامعتبر نمی‌تواند تیکت صحیح
  را بسوزاند؛ logout/claim بدون بازیابی نشست یا deadlock. legacy cookie WebSocket حفظ شد.
- migrationهای قدیمی همچنان با داده قبلی ارتقا/برگشت آزموده شدند؛ جدول تیکت خالی است و
  پیام/read قبلی تغییر نکرد. migration جدید notifications/0005 برای محیط عملیاتی لازم است.
- Ruff check/format **۲۱۰ فایل**، system check، migration drift، pip check، diff whitespace و
  OpenAPI validate/fail-on-warn موفق؛ **۶۲ مسیر / ۷۵ عملیات HTTP**. WebSocket در سند جداست.
- تست واقعی مرورگر/شبکه/proxy و load-test، RabbitMQ زنده، UI، migration عملیاتی، commit/push
  و به‌روزرسانی PR انجام نشده‌اند. Origin هم‌مبدأ حفظ شده؛ تیکت CORS/SSO ایجاد نمی‌کند.

## متمرکزسازی CSRF در middleware/settings — اجرای پیش از تیکت

- SQLite **۹۵۱ موفق، ۵۹ skip**؛ PostgreSQL واقعی موقت **۱۰۰۶ موفق، ۴ skip**.
  skipهای PostgreSQL فقط guard مخصوص SQLite و سه تست live RabbitMQ هستند.
- ۱۵ آزمون جدید برای DRF ناشناس بدون decorator، SessionAuthentication، HTML معمولی، Origin،
  روش‌های safe، استثنای settings با نشست موجود، هم‌خوانی OpenAPI، mapping خالی (حفاظت از
  login/register هم)، system check برای middleware گم‌شده/بدترتیب و استثناهای نامعتبر موفق شدند.
- csrf_protectهای API و csrf_exempt_methods حذف شدند. middleware سفارشی فقط callbackهای DRF
  را به بررسی رسمی Django برمی‌گرداند و callback مشترک URL را mutate نمی‌کند. رد CSRF پیش
  از view روی APIها no-store است؛ استثناهای فعلی login/register حفظ شده‌اند. CSRF در سایر
  mutationها، از جمله دعوت ناشناس، حفظ شده؛ فرانت‌اند همچنان باید token بفرستد.
- Ruff check/format **۲۰۱ فایل**، Django check، migration drift، pip check، git diff --check
  و OpenAPI validate/fail-on-warn موفق؛ schema همچنان **۶۰ مسیر / ۷۳ عملیات HTTP** است.
- migration جدید، commit/push، تغییر PR یا استقرار در این مرحله انجام نشده است.

## حذف الزام CSRF از login/register عمومی — اجرای پیش از متمرکزسازی

- SQLite **۹۳۶ موفق، ۵۹ skip**؛ PostgreSQL واقعی موقت **۹۹۱ موفق، ۴ skip**. skipهای PostgreSQL
  همان guard مخصوص SQLite و سه تست live RabbitMQ هستند.
- ورود بدون token، با token نامعتبر و با نشست موجود؛ ثبت‌نام بدون CSRF و با Origin خارجی،
  حفظ نشست کاربر قبلی/عدم auto-login، دریافت token جدید ورود و تداوم CSRF در logout/profile
  آزموده شدند. invalid signup همچنان بودجه IP مصرف می‌کند؛ مسیرهای دعوت همچنان CSRF دارند.
- OpenAPI برای همین دو endpoint فاقد csrfAuth و 403 جعلی CSRF است؛ سایر عملیات محافظت‌شده‌اند.
  bootstrap و چرخش توکن حفظ شده؛ CORS تغییری نکرده است. کاهش حفاظت login CSRF صریحاً مستند شد.
- بررسی Ruff، format، Django check، migration drift، dependency و schema validation اجرا شدند؛
  schema همچنان ۶۰ مسیر و ۷۳ عملیات HTTP دارد. نیازی به migration جدید نیست.
- commit/push/deploy در این مرحله انجام نشده است.

## WebSocket، انتشار سرویس و حاکمیت — اجرای پیش از تغییر CSRF

- کل مجموعه: SQLite **۹۳۰ موفق، ۵۹ skip**؛ PostgreSQL واقعی موقت **۹۸۵ موفق، ۴ skip**.
  skipهای PostgreSQL فقط guard مخصوص SQLite و سه تست live RabbitMQ هستند.
- ۲۴ تست ASGI WebSocket: نشست واقعی cookie، Origin/Host/query سخت‌گیرانه، منع ناشناس و staff
  bypass، تغییر commitشده، rollback، read صریح، preferences/suppression، جداسازی گیرندگان،
  چند اتصال، reconnect/resync، logout/session_version/تعلیق/غیرفعال‌سازی و TLS-terminating proxy.
- شش رقابت PostgreSQL جدید: دو انتقال مالکیت پلتفرم، دو انتقال سازمان، انتشار تکراری، تعارض
  انتشار، ارسال در برابر لغو مدیر سراسری و ارسال در برابر تعلیق گیرنده موفق شدند.
- آزمون‌های governance و dispatch برای password/CSRF/budget، rollback نقش‌ها/مالکیت، bootstrap
  یک‌باره، عدم staff escalation، مدیران دو سطح، لغو نقش غیرفعال، me و override، عادی/رسمی،
  حریم خصوصی read، چندtenant، mapping، idempotency و سقف ۵۰۰ موفق شدند.
- migration قدیمی با داده اعلان/ترجیح/read ارتقا یافت: product/dispatch برای داده قبلی null،
  مالک مرکزی خودکار ساخته نشد و reverse permissionهای جدید بدون نقض constraint آزموده شد.
- Ruff check/format: **۱۹۸ فایل**؛ Django check، migration drift، dependency check و git diff
  whitespace check موفق. OpenAPI validate/fail-on-warn: **۶۰ مسیر / ۷۳ عملیات HTTP**.
  مسیر WebSocket در سند قرارداد جداست، نه operation جعلی HTTP در OpenAPI.
- کانال WebSocket این نسخه از sampling دیتابیس با فاصله پیش‌فرض ۳ ثانیه استفاده می‌کند؛
  broker-driven push نیست. ارسال سرویس فقط مخاطبان mapped مرکزی و حداکثر ۵۰۰ تحویل user/org
  در هر انتشار را پوشش می‌دهد؛ کاربران remote ناشناخته یا اتصال داخل UI واقعی HiFlow ادعا نمی‌شوند.
- UI جدید، تست مرورگر و شبکه/proxy واقعی، load-test، Docker build، live RabbitMQ، استقرار و
  migration عملیاتی انجام نشده‌اند. هیچ commit/push یا تغییر وضعیت PR در این مرحله انجام نشد.

## ابلاغیه رسمی — اجرای پیش از WebSocket

- کل مجموعه همراه با تغییرات دعوت قبلی: SQLite **۸۷۲ موفق، ۵۳ skip**؛ PostgreSQL واقعی موقت
  **۹۲۱ موفق، ۴ skip**. چهار skip PostgreSQL: guard مخصوص SQLite و سه تست live RabbitMQ.
- ۴۵ تست جدیدِ غیررقابتی شامل schema و migration، و پنج رقابت PostgreSQL برای ارسال تکراری،
  تعارض کلید، تعلیق گیرنده، لغو مجوز فرستنده و ثبت هم‌زمان اولین read موفق شدند.
- مجوز پیش‌فرض owner/admin، اعطا/لغو جزئی، منع staff bypass، scope سازمان، خصوصی‌ماندن صندوق
  معمولی، audience انتخابی/همه فعال‌ها و سقف ۵۰۰، snapshot ثابت، pin/priority، اولین read،
  pagination، plain-text، CSRF و بودجه ورودی نامعتبر آزموده شدند.
- مهاجرت SQLite از schema قبلی با پیام/ترجیح/read/override موجود و برگشت بدون انتشار رسمی
  آزموده شد؛ PostgreSQL مجموعه کامل را از migrationها ساخت. downgrade بعد از انتشار رسمی
  نیازمند برنامه داده/بکاپ است، نه حذف خودکار ابلاغیه‌ها.
- Ruff check/format: **۱۸۱ فایل**؛ system check، migration drift، pip check، git diff --check
  و OpenAPI با validate/fail-on-warn موفق: **۵۲ مسیر / ۶۰ عملیات**.
- UI جدید صندوق/گزارش، SMTP واقعی، RabbitMQ زنده، deploy و migrate دیتابیس عملیاتی انجام نشده‌اند.
  read صرفاً ثبت اقدام کاربر است و اثبات حقوقی نیست. هیچ commit یا push جدیدی انجام نشده است.

## دعوت ایمیلی/لینک دستی، signup+member و خرید owner-only — اجرای پیش از ابلاغیه

- SQLite: **۸۲۷ موفق، ۴۸ skip**؛ PostgreSQL واقعی موقت: **۸۷۱ موفق، ۴ skip**.
  چهار skip روی PostgreSQL فقط guard مخصوص SQLite و سه تست live RabbitMQ هستند.
- خرید فقط owner: همه نقش‌های غیرمالک حتی با تمام overrideها و نیز admin دارای staff/superuser
  در POST سفارش 403 می‌گیرند؛ service هم آن را رد می‌کند. دعوت‌شدهٔ جدید member است و خرید نمی‌تواند.
- دعوت قدیمی user_id حفظ؛ open link یک‌بارمصرف برای signup یا حساب موجود؛ ایمیل queued بدون
  افشای secret به دعوت‌کننده؛ هیچ تطبیق خودکاری با User.email تأییدنشده وجود ندارد.
- ثبت‌نام+عضویت+مصرف دعوت+مدرک ایمیل+audit/outbox اتمیک؛ رمز خراب، username تکراری، شکست
  رویداد یا دعوت نامعتبر هیچ حساب/عضویت ناقصی نمی‌گذارد. نقش/override قبلی احیا نمی‌شود.
- مدرک ایمیل فقط از token ایمیلی و یکتا میان حساب‌ها؛ مقصد ازقبل تأییدشده نیازمند login است.
  resend، revoke تکراری، revoke بعد از accept، انقضا، فهرست tenant-safe بدون secret، no-store،
  عدم bypass و درخواست‌های CSRF/Origin نامعتبر و budget ورودی خراب آزموده شدند.
- worker با backend حافظه‌ای، backoff/حد تلاش، خطای sanitizeشده، عدم ارسال دعوت نامعتبر،
  چرخش کلید، queue اتمیک و عدم ارسال تکراری job موفق تست شد؛ هیچ SMTP بیرونی یا تحویل inbox
  در این محیط آزموده نشده. sent صرفاً پذیرش mail backend است و queued موفقیت ارسال نیست.
- پنج رقابت PostgreSQL: دو signup یک token؛ revoke/signup؛ accept/signup؛ دو org و یک ایمیل؛
  دو worker و یک job. در رقابت claim ایمیل، بازنده هیچ حساب نیمه‌کاره‌ای باقی نمی‌گذارد.
- migration smoke جداگانه SQLite از org0005 به latest، دعوت قبلی را با همان user/digest/time
  و kind=user حفظ می‌کند و mail/verified identity جعلی نمی‌سازد. migrationها در تست کامل PG
  از صفر اجرا شدند؛ DB توسعه با migrate دست‌کاری نشد.
- صفحهٔ عمومی `/join/` با fragment token، حذف URL از history، no-referrer، بدون منبع ثالث و
  بدون تغییر عضویت در GET آزموده شد. اسکریپت **واقعی renderشده** با Node harness اجرا شد:
  inspect، signup، login+accept، CSRF چرخیده و secret فقط در POST body. این تست browser E2E نیست.
- OpenAPI: **۴۹ مسیر / ۵۶ عملیات**؛ سه مسیر تازه و GET invitations با success/error/permissions
  مستند؛ schema generation با validate/fail-on-warn، پوشش resolver/method و secret writeOnly موفق.
- Ruff lint/format **۱۷۶ فایل**، system check، migration drift، dependency check و diff check موفق.
- قرارداد، مقایسه با Auth0/GitHub و راه‌اندازی SMTP/worker در [invitation-onboarding.md](invitation-onboarding.md).
  ساختار SMTP در env نمونه بدون credential واقعی است؛ ارسال پیش‌فرض غیرفعال و حالت تنظیم‌نشده 503 است.
- HiFlow/SSO تغییر نکرد؛ Notifications همچنان in-app است. CI، Docker، مرورگر واقعی، SMTP واقعی،
  deliverability، تست بار یا آماده‌بودن production از این نتایج استنتاج نمی‌شود.

## دسترسی عمومی Swagger — آخرین تغییر

- UI در `/api/docs` و OpenAPI در `/api/v1/schema/` بدون نشست 200 می‌دهند؛ redirect ورود حذف شد.
- هر دو همچنان no-store؛ کوکی CSRF عمومی برای اجرای login از Swagger حفظ شد.
- APIهای محافظت‌شده، permissionهای سازمان و CSRF تغییری نکردند؛ گردش واقعی از مشاهدهٔ ناشناس
  به login، چرخش CSRF، عملیات مجاز و logout تست شد. پس از logout مستندات 200 ولی API خصوصی 403 است.
- کل مجموعه SQLite: **۷۶۵ موفق، ۴۳ skip**؛ ۱۶ تست OpenAPI، lint/format و اعتبارسنجی schema موفق.
  تست PostgreSQL مجدد برای این تغییر اجرا نشده؛ گزارش PostgreSQL زیر مربوط به تغییر مرزبندی قبلی است.

## مرز تجاری و مجوزهای محصول — آخرین اجرا

این بخش وضعیت فعلی را ثبت می‌کند؛ اعداد و ادعاهای seat در بخش‌های بعد، گزارش تاریخی
نسخه‌های قبلی‌اند و قرارداد فعلی نیستند. مرجع: [ADR و rollout](commercial-boundary.md).

- SQLite: **۷۶۴ موفق، ۴۳ skip**؛ PostgreSQL واقعی موقت: **۸۰۳ موفق، ۴ skip**.
  ۴ skip در PostgreSQL: guard مخصوص SQLite و ۳ تست نیازمند RabbitMQ زنده؛ هیچ تست
  مجوز قدیمی صرفاً برای سبزشدن skip نشده، قراردادهای آن‌ها به مرزبندی جدید بازنویسی شده‌اند.
- Catalog: نمایش description/شناسهٔ واقعی، الزام ID برای projection جدید، immutable binding،
  replay بدون history اضافی، duplicate mapping و rollback کل manifest، رد permissionهای محصول.
- تأیید پرداخت چندقابلیتی: همان رکوردهای Catalog حفظ، grantهای سازمان ساخته، ظرفیت مصوب حفظ،
  هیچ کاربر/permission/seat ایجاد نشده و applied_revision همچنان صفر است. تمدید snapshot و
  revision را تغییر می‌دهد، نه authorization کاربران را.
- APIهای seat حذف، helperهای قدیمی 410 و fail-closed؛ seats.view با حفظ deny/allow مهاجرت،
  seats.manage تاریخی بی‌اثر و در ورودی جدید رد؛ overrideها و نقش‌های پلتفرم مستقل باقی‌اند.
- snapshot کامل deterministic، نگاشت مفقود fail-closed، revoked و زمان پایان صریح، export بدون
  ack، ack فقط exact exported current revision/digest، replay ack بدون تغییر زمان، reject
  stale/future/malformed ack، rollback grant/audit/outbox در شکست sync تست شدند.
- وضعیت‌های blocked_mapping/pending/acknowledged، مالک‌بودن برای خواندن sync، no-store،
  ممنوعیت POST/ack عمومی و عدم bypass اپراتور بررسی شدند. bootstrap_demo نیز شناسهٔ remote
  اختراع نمی‌کند؛ برای projection جدید شناسهٔ واقعی صریح می‌خواهد.
- رقابت PostgreSQL revoke/ack و دو revoke، علاوه بر رقابت‌های provision/reference و Billing،
  اجرا شدند؛ نسخهٔ جدید با ack نسخهٔ قدیمی applied نمی‌شود و ابطال تکراری revision اضافه نمی‌سازد.
- migration smoke خودکار در SQLite ایزوله با دادهٔ واقعی pre-boundary: User/org/grant/legacy seat
  و allow/deny حفظ؛ mapping ساختگی ایجاد نشد؛ sync موجود pending با revision=1/applied=0؛
  عقب‌گرد rename مجوز نیز بدون نقض constraint آزموده شد. تست در
  `tests/test_commercial_migrations.py` قابل تکرار است. تست کامل PostgreSQL همه migrationها را
  از ابتدا اجرا می‌کند. DB توسعهٔ فعلی با migrate دست‌کاری نشد.
- Swagger با `spectacular --validate --fail-on-warn`: **۴۶ مسیر / ۵۲ عملیات**؛ enum وضعیت sync
  و قرارداد commercial جدید مستندند؛ پوشش مستقل URL/method، session/CSRF همچنان موفق است.
- `ruff check .` و `ruff format --check .` (۱۶۷ فایل)، `manage.py check`، نبود migration drift،
  `pip check` و `git diff --check`: موفق.
- `pgserver` فقط ابزار محلی موقت آزمایش بود، dependency برنامه نیست؛ سرور موقت پاک شد.
- HiFlow، consumer/adapter واقعی، transport/auth service-to-service، SSO، reconciliation و تست
  واقعی RabbitMQ در این مرحله پیاده/اجرا نشده‌اند؛ publish confirm معادل فعال‌شدن محصول نیست.
  CI، Docker، آزمون بار/مرورگر و استقرار production از این نتایج استنتاج نمی‌شوند.

## Onboarding و نگاشت هویت — گزارش نسخهٔ قبلی

- انتخاب جدید کاربر: ثبت‌نام username/password با فعال‌سازی فوری، ساخت سازمان توسط خود کاربر؛
  نگاشت زیرسرویس فعلاً فقط در سمت مرکزی، بدون تغییر کد یا ادعای اتصال HiFlow.
- SQLite: **۷۴۱ تست موفق، ۴۱ skip**؛ PostgreSQL واقعی موقت: **۷۷۸ تست موفق، ۴ skip**.
- ثبت‌نام ordinary active بدون تزریق staff/id/email، NFKC/یکتایی نام، رمز و hash، CSRF واقعی،
  budget پایدار ورودی نامعتبر و rollback حساب در شکست تاریخچه بررسی شد. ثبت‌نام login خودکار ندارد.
- جریان واقعی session/CSRF از ثبت‌نام و login تا ساخت سازمان owner، انتخاب پلن، سفارش pending
  و تأیید دستی اپراتور/ساخت grant موفق است؛ هیچ HiFlow ID ساختگی تولید نمی‌شود.
- receipt ساخت سازمان، جداسازی key بین کاربران، تضاد پارامتر، عدم احیای عضویت در replay،
  عدم تعیین owner توسط client و rollback org/membership/receipt/outbox آزموده شد.
- نگاشت user/org برای هر product، یکتایی remote ID، تفکیک محصولات، ممنوعیت reassign، مجوز
  مرکزی binding، عدم نشت لینک دیگران، no-store/read-only، خطای DB غیرمرتبط و rollback history تست شد.
- چهار رقابت PostgreSQL: ثبت‌نام نام یکسان، ساخت سازمان با key تکراری، رقابت دو کاربر برای
  یک remote ID و binding تکراری همان کاربر؛ همه موفق‌اند.
- migration smoke جداگانه SQLite ایزوله از وضعیت قدیمی accounts0003/org0003/integrations0002
  به آخرین: User، Organization و owner قبلی حفظ شدند؛ mapping یا receipt جعلی ساخته نشد.
- Swagger **۴۷ مسیر / ۵۴ عملیات HTTP**؛ lint/format، dependency check، system check، نبود
  migration جاافتاده و schema validate/fail-on-warn موفق‌اند. DB توسعه migrate نشده است.
- پرداخت همچنان دستی ریالی، بدون درگاه/مالیات خودکار است. ایمیل تأییدشده، CAPTCHA، SSO،
  ایجاد remote account و sync دوطرفه واقعی HiFlow ساخته نشده‌اند؛ به قرارداد سرویس نیاز دارند.
- سه تست RabbitMQ واقعی همچنان skip هستند؛ skip چهارم PG guard مخصوص SQLite است.
  موفقیت CI، Docker، مرورگر واقعی، بار production یا اجرای کد HiFlow ادعا نمی‌شود.

## Notifications داخل برنامه — گزارش اجرای قبلی

- تصمیم‌های کاربر: فقط in-app، فراخوان داخلی صریح، ترجیحات مستقل کاربر/سازمان.
- SQLite: **۷۰۰ تست موفق، ۳۷ skip**؛ PostgreSQL واقعی موقت: **۷۳۳ تست موفق، ۴ skip**.
- ۷۹ مورد تست جدید: ۷۳ تست contract/service/API/DB، پنج رقابت PostgreSQL و یک guard Swagger.
- صندوق خصوصی بدون bypass مالک/staff، عضویت غیرفعال، scope سازمان/گیرنده، suppression پایدار
  در replay، دسته الزامی، ترجیح پیش‌فرض بدون write و جداسازی تنظیمات کاربر/سازمان بررسی شدند.
- ورودی متن/سقف/کنترل‌کاراکتر، idempotency/conflict، شمارش و فیلتر unread، پارامتر ناشناخته/
  تکراری، pagination با timestamp یکسان، no-store، عدم افشای recipient/key و نبود write محتوا تست شد.
- CSRF session واقعی برای read/PUT، Boolean دقیق JSON و رد فیلدهای اضافی، read بدون تغییر در GET،
  حفظ نخستین timestamp، عقب‌رفتن ساعت و no duplicate audit/outbox بررسی شدند.
- شکست Outbox در create/suppressed/read/preference و rollback تراکنش والد داده نیمه‌کاره نمی‌گذارد.
  تعداد query صندوق با افزایش تعداد نتایج ثابت ماند؛ load-test production انجام نشده است.
- پنج رقابت PostgreSQL: duplicate emit، دو محتوای متفاوت برای یک key، read هم‌زمان، ایجاد ترجیح
  هم‌زمان و رقابت preference/emit با یکی از دو نتیجه سریالی صحیح؛ همه موفق‌اند.
- افزایش SQL نسخهٔ tenant و refresh آن، مشکل آبجکت stale در سرویس nested را رفع می‌کند؛ تست
  بازگشتی آن و تمام تست‌های مالی/اعتبار/رویداد قبلی روی PostgreSQL موفق‌اند. قفل org همچنان لازم است.
- **۴۴ مسیر / ۵۰ عملیات HTTP** در Swagger؛ ۵ مسیر/۶ عملیات جدید. lint/format، system check،
  نبود migration جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند. content به Audit/Outbox نمی‌رود.
- migrationهای Notifications در DB آزمون هر دو backend اجرا شدند؛ smoke SQLite ایزوله برای
  reverse/forward migration index 0002 محتوای موجود، read_at و ترجیح را حفظ کرد.
- DB توسعه migrate نشده است. in-app worker خارجی/secret نمی‌خواهد؛ ایمیل/SMS/push، اتصال
  خودکار به رویدادها، WebSocket، retention و حذف خودکار خارج از دامنه‌اند و ادعای ارسال ندارند.
- سه تست RabbitMQ واقعی همچنان محلی اجرا نشده‌اند؛ skip چهارم PostgreSQL guard SQLite است.
  نتیجهٔ CI، Docker، مرورگر واقعی، آزمون بار یا آماده‌بودن production ادعا نمی‌شود.

## Usage/Credits محصولی — گزارش اجرای قبلی

- تصمیم‌های کاربر: کیف مستقل سازمان/محصول، تخصیص دستی، موجودی بدون انقضا، رزرو/مصرف/آزادسازی
  و مصرف‌کنندهٔ داخلی مورداعتماد؛ نه سرویس مستقل با credential حدسی یا اتصال خودکار Billing.
- SQLite: **۶۲۶ تست موفق، ۳۲ skip**؛ PostgreSQL واقعی موقت: **۶۵۴ تست موفق، ۴ skip**.
- ۷۹ مورد تست جدید: ۷۰ تست دامنه/API/DB/CLI، هشت تست رقابت PostgreSQL و یک guard قرارداد Swagger.
- واحد صحیح int64، رد bool/float/string/overflow، سقف sequence، replay تخصیص/رزرو/مصرف/release،
  مهلت یک ثانیه تا هفت روز، expiry دقیق و عدم وابستگی available به cleanup آزموده شد.
- مصرف کمتر و آزادسازی باقی‌مانده، عدم refund از release، جداسازی محصول/tenant، owner/staff/
  عضویت غیرفعال، نبود write API، عدم افشای reference/actor/key، pagination ترتیبی و no-store بررسی شد.
- شکست Outbox در هر پنج عملیات، balance/sequence/ledger/reservation/Audit را rollback می‌کند.
  ابزار verify ناسازگاری موجودی، prefix تاریخچه و terminal رزرو را تشخیص می‌دهد و اصلاح نمی‌کند.
- هشت تست PostgreSQL واقعی: reserve رقابتی بدون overdraft، رزرو تکراری، consume تکراری،
  مصرف/آزادسازی رقابتی، دو تخصیص مستقل، یک reference بین tenantها با barrier اجباری پیش از insert،
  دو cleanup هم‌زمان و تخصیص تکراری هم‌زمان؛ همه موفق‌اند.
- migrationهای Usage در DB آزمون هر دو backend اجرا شدند. smoke جداگانهٔ SQLite ایزوله:
  index migration 0002 reverse/forward با دادهٔ موجود، wallet/ledger/account را حفظ کرد.
- **۳۹ مسیر / ۴۴ عملیات HTTP** در Swagger؛ ۳ مسیر/۳ GET جدید. lint/format، system check،
  نبود migration جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند. گزارش‌ها owner-only هستند.
- سه تست RabbitMQ واقعی همچنان محلی اجرا نشده‌اند؛ skip چهارم PostgreSQL guard مخصوص SQLite است.
  نتیجهٔ CI، بار production، سرویس خارجی، clock skew/NTP و امنیت زیرساخت ادعا نمی‌شود.
- DB این محیط برای توسعه migrate نشده؛ فقط DBهای ایزوله تست. scheduler cleanup نصب نشده؛
  فرمان آماده است و زمان‌بندی بر عهده استقرار است. auto-repair، retention و حذف تاریخچه نداریم.

## Billing دستی ریالی — گزارش اجرای قبلی

- تصمیم‌های کاربر: پرداخت دستی، ایران/ریال، پلن محصول چندقابلیتی و تمدید ماهانه دستی.
- SQLite: **۵۵۵ تست موفق، ۲۴ skip**؛ PostgreSQL واقعی موقت: **۵۷۵ تست موفق، ۴ skip**.
- ۷۷ مورد تست جدید شامل ورودی مبلغ/ظرفیت/قابلیت ناسالم، نسخه immutable، مجوز مالی مرکزی
  مستقل از owner، حفاظت tenant، CSRF واقعی، snapshot مبلغ، no payment-success input و Swagger.
- خرید اولیه بدون صندلی، فعال‌سازی چندقابلیتی اتمیک، replay بدون ماه اضافه، یکتایی reference
  سراسری، لغو pending، عدم لغو paid، عدم تأیید cancelled، ماه کوتاه/کبیسه و تمدید زود/دیر آزموده شد.
- adopt نشدن grant دستی، revive نشدن grant باطل، رد تغییر پلن و rollback تاریخچه انتشار، لغو،
  تأیید چندقابلیتی و تمدید، بدون باقی‌ماندن پرداخت/دوره/grant نیمه‌کاره آزموده شد.
- پنج تست PostgreSQL برای رقابت duplicate-confirm، دو پرداخت/دو ماه بدون lost update،
  یک settlement reference بین دو سازمان (barrier اجباری پیش از insert)، cancel/confirm و کلید سفارش.
- قید سازگاری وضعیت سفارش در DB آزموده شد؛ migrationهای Billing در ساخت DB آزمون PostgreSQL
  و SQLite اجرا شدند؛ دادهٔ اپ‌های قبلی backfill/تبدیل نشده و grant دستی adopt نمی‌شود.
- **۳۶ مسیر / ۴۱ عملیات HTTP** در Swagger؛ ۵ مسیر/۶ عملیات جدید. lint/format، system check،
  نبود migration جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند.
- ماه اجرایی: Gregorian calendar month در UTC با clamp پایان ماه؛ نه ماه شمسی/۳۰ روز ثابت.
  قیمت IRR مبلغ نهایی مصوب اپراتور است، نه محاسبهٔ خودکار مالیات یا صورتحساب قانونی.
- پرداخت واقعی بانک/درگاه، refund، محاسبه مالیات، بار production، Docker/مرورگر واقعی اجرا نشده‌اند.
  سه تست RabbitMQ واقعی همچنان skip هستند و نتیجه CI ادعا نمی‌شود؛ skip چهارم PG guard SQLite است.
- قبل از فروش واقعی تأیید واحد مالی درباره مبلغ نهایی، مالیات، ماه قراردادی، retention و اصلاح
  خطای تسویه ضروری است؛ این تحویل سیستم حسابداری یا تضمین آمادگی production نیست.

## Integrations / RabbitMQ — گزارش اجرای قبلی

- انتخاب transport توسط کاربر: **RabbitMQ**؛ adapter و workerها، publisher confirms، retry محدود،
  قرنطینهٔ confirm-before-ACK، replay مجوزدار و تاریخچهٔ مرکزی پیاده شده‌اند.
- SQLite: **۴۸۳ تست موفق، ۱۹ skip**؛ PostgreSQL واقعی موقت: **۴۹۸ تست موفق، ۴ skip**.
- ۵۷ مورد تست جدید: ۵۴ تست contract/transport/permission/DB و ۳ تست سرویس RabbitMQ واقعی.
  سه تست broker واقعی **محلی اجرا نشده‌اند**؛ باقی skipهای PostgreSQL فقط guard مخصوص SQLite است.
- contract v1 سخت‌گیرانه، UTF-8/JSON تکراری/شناسه/نوع/زمان ناسالم، TLS/config و redaction URL،
  persistent/mandatory/confirm در adapter با mock، retry/قرنطینه/عدم ACK هنگام شکست quarantine،
  replay HEAD اشتباه/poison و cleanup شکست انتشار بررسی شدند.
- PostgreSQL: اتمام بودجه تلاش و replay بدون تغییر هویت، dedupe/digest/version gap/conflict،
  rollback handler و checkpoint، رد handler async و رقابت دو consumer تکراری با یک اثر DB موفق‌اند.
- outbox_status فقط aggregate JSON می‌دهد؛ تغییر وضعیت و replay تاریخچه دارند. worker بدون
  handler واقعی یا با SQLite شروع نمی‌شود. تست‌های عمومی HTTP و Swagger همچنان موفق‌اند.
- lint/format، system check، نبود migration جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند؛
  مسیر HTTP جدید اضافه نشده و **۳۱ مسیر / ۳۵ عملیات** قبلی پوشش دارند.
- CI به RabbitMQ 4.4.1 و TEST_RABBITMQ=1 مجهز شده: publish/consume/duplicate، poison→DLQ و
  gap→رسیدن نسخه مفقود→replay. این گزارش نتیجه موفق CI را ادعا نمی‌کند.
- Docker/Erlang محلی موجود نبود. دریافت باینری RabbitMQ/Erlang از GitHub release به میزبان فایل
  خارج از allowlist هدایت و مسدود شد؛ تلاش ادامه داده نشد. در نتیجه تست broker واقعی، Compose،
  TLS، خرابی node و آزمون بار محلی تأیید نشده‌اند و قبل از پذیرش استقرار باید اجرا شوند.
- pgserver فقط ابزار موقت تست PostgreSQL است و وابستگی runtime نیست. HiFlow واقعی، snapshot،
  reconciliation، handler تجاری، HA و metrics/alert دائمی همچنان خارج از این تحویل‌اند.

## Audit — گزارش اجرای قبلی

- SQLite: **۴۳۳ تست موفق، ۱۲ skip**؛ PostgreSQL واقعی موقت: **۴۴۴ تست موفق، ۱ skip**.
- ۸۵ مورد تست جدید (شامل قرارداد Swagger) برای قرارداد فهرست/جزئیات، ترکیب فیلترها، مرز زمان و timezone،
  ورودی ناشناخته/تکراری/ناسالم، صفحه‌بندی با timestamp برابر و query count ثابت اضافه شد.
- کنترل tenant قبل از validation، نبود bypass برای staff مرکزی، نقش‌ها و لغو override بدون cache،
  جداسازی entry/actor/target، no-store و نبود write API بررسی شد.
- allowlist تایپ‌شده قبل از write در Audit و Outbox، projection امن داده قدیمی بدون بازنویسی DB،
  نبود توکن/digest دعوت واقعی، snapshot مستقل metadata و rollback هنگام شکست audit آزموده شد.
- وجود چهار index ترکیبی در DB و ثبت‌نبودن مدل در admin تست شد؛ migration forward/reverse
  با داده موجود روی SQLite ایزوله نیز جدا اجرا شد و داده را حفظ کرد.
- **۳۱ مسیر / ۳۵ عملیات API** در Swagger؛ تمام فیلترهای جدید مستندند. lint/format، system check،
  نبود migration جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند.
- retention خودکار/purge، آزمون بار production، Docker و broker/مرورگر واقعی در این مرحله اجرا نشده‌اند.
- PostgreSQL با ابزار موقت pgserver خارج از dependencies برنامه اجرا شد؛ نتایج محلی‌اند، نه نتیجه CI.

## Entitlements — گزارش اجرای قبلی

- SQLite: **۳۴۸ تست موفق، ۱۲ skip**؛ PostgreSQL واقعی موقت: **۳۵۹ تست موفق، ۱ skip**.
- ۶۸ مورد تست جدید شامل ورودی‌های ناسالم، اختیار اپراتور مستقل از نقش tenant، CLI، replay
  پس از ابطال، rollback چهار عملیات provision/revoke/assign/release و عدم افشای reference.
- API جزئیات status/ظرفیت و snapshot دسترسی خود کاربر، عدم impersonation با query، جداسازی
  tenant، نبود bypass مرکزی، CSRF واقعی تخصیص/آزادسازی و no-store بررسی شدند.
- مرز زمانی شروع شامل/پایان غیرشامل در policy، selector، gate و API هم‌زمان آزموده شد؛
  User قدیمی در حافظه پس از غیرفعال‌سازی DB اجازه دسترسی نمی‌گیرد و خطای DB fail-open نیست.
- PostgreSQL: رقابت reference جهانی بین دو tenant عمداً بعد از lookup هم‌زمان شد؛ فقط یک
  grant/event ساخته شد و بازنده reference_conflict گرفت. replay و reference متفاوت در همان
  tenant، و رقابت تخصیص با ابطال نیز آزموده شدند.
- نبود N+1 در sections و rollback کل demo هنگام نبود مجوز entitlement آزموده شد.
- **۳۰ مسیر / ۳۴ عملیات API** در Swagger؛ lint/format، system check، نبود migration جاافتاده
  و OpenAPI validate/fail-on-warn موفق‌اند.
- migration جدید فقط permission مدیریت entitlement را اضافه می‌کند؛ بازه و ظرفیت داده قبلی تغییر نمی‌کند.
- PostgreSQL با pgserver موقت و خارج از dependencies برنامه اجرا شد؛ Docker/HiFlow/مرورگر واقعی اجرا نشده‌اند.

## Catalog — گزارش اجرای قبلی

- SQLite: **۲۸۴ تست موفق، ۸ skip**؛ PostgreSQL واقعی موقت: **۲۹۱ تست موفق، ۱ skip**.
- ۸۹ مورد تست جدید (شامل پارامتری‌ها و دو تست هم‌زمانی PostgreSQL) برای Catalog اضافه شد.
- پوشش فهرست/جزئیات محصول و قابلیت، feature با parent اشتباه، account/عضویت غیرفعال،
  عدم bypass برای staff/superuser، تمام نقش‌های سازمانی، رد write عمومی، صفحه‌بندی و ترتیب ثابت.
- تعداد queryهای nested catalog مستقل از تعداد محصولات آزموده شد؛ داده کاتالوگ grant/seat نمی‌سازد.
- اعتبارسنجی کل manifest، کلید ناشناخته/JSON تکراری، محدودیت اندازه، code/name ناسالم،
  مجوز مرکزی صریح، replay بدون write، حفظ UUID و grant هنگام تغییر نام و rollback تاریخچه آزموده شد.
- PostgreSQL: sync اولیه هم‌زمان با ترتیب معکوس ورودی، فقط یک سری رکورد و تاریخچه می‌سازد؛
  تغییر نام هم‌زمان، زنجیره before/after سریالی و نام محصول/قابلیت سازگار نگه می‌دارد.
- **۲۸ مسیر / ۳۲ عملیات API** در Swagger؛ lint/format، system check، نبود migration
  جاافتاده و OpenAPI validate/fail-on-warn موفق‌اند.
- migration کاتالوگ فقط permission و CatalogChange را اضافه می‌کند؛ سیاست قیمت/خرید/حذف اضافه نشده است.
- pgserver صرفاً ابزار موقت تست بود؛ وابستگی runtime نیست. Docker، مرورگر واقعی و HiFlow اجرا نشده‌اند.

## Swagger و پوشش تمام APIها — گزارش اجرای قبلی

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
