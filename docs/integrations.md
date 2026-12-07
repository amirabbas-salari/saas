# Integrations — RabbitMQ، Outbox و Inbox

## وضعیت و دامنه

پیام‌رسان با انتخاب کاربر **RabbitMQ** است. این مرحله adapter انتشار/مصرف، فرمان worker،
قرنطینه، replay کنترل‌شده، قرارداد v1 و checkpoint محلی را اضافه می‌کند. اتصال واقعی HiFlow،
handler تجاری ساختگی، endpoint عمومی ورود پیام، OIDC یا پرداخت اضافه نشده است.

تست‌های PostgreSQL و تست‌های واحد transport محلی اجرا شده‌اند. این محیط Docker/Erlang ندارد
و دانلود باینری RabbitMQ به میزبان فایلِ خارج از allowlist هدایت و مسدود شد؛ **اجرای واقعی
RabbitMQ محلی تأیید نشده است**. سه تست سرویس واقعی با RabbitMQ 4.4.1 و PostgreSQL به CI اضافه
شده‌اند؛ نتیجهٔ CI هنوز ادعا نمی‌شود. شرط پذیرش استقرار شامل عبور این تست‌ها و بررسی زیرساخت است.

## مرزها

```text
تغییر دامنه + AuditEntry + OutboxEvent (یک تراکنش PostgreSQL)
              |
        publish_outbox
              |
  RabbitMQ topic exchange + durable subscription queue
              |
         consume_events (فقط با handler واقعی پیکربندی‌شده)
              |
  handler DB محلی + InboxReceipt + ConsumerCheckpoint (یک تراکنش)
              |
             ACK
```

HTTP startup و `/health/ready/` به RabbitMQ وصل نمی‌شوند؛ health فعلی فقط DB را بررسی می‌کند.
قطعی broker باید به backlog/retry منجر شود، نه توقف ثبت اتمیک تغییر دامنه. مجوز فعلی محصولات
همچنان باید از مرجع معتبر بررسی شود؛ broker مجوز منابع نیست و cache مثبتِ زمان قطعی ساخته نشده است.

## قرارداد رویداد v1

کلیدهای مجاز envelope دقیقاً این‌ها هستند:

```json
{
  "event_id": "1f5b9ce3-bfd1-4326-9a73-2fb7c0cd8041",
  "type": "organization.created",
  "schema_version": 1,
  "organization_id": "712e4f3a-bdf3-467b-8e04-07778ad96b64",
  "aggregate_version": 1,
  "occurred_at": "2026-11-30T00:00:00Z",
  "payload": {"target_id": "712e4f3a-bdf3-467b-8e04-07778ad96b64"}
}
```

نمونه صرفاً نمایش قرارداد است؛ شناسه‌های واقعی از Outbox می‌آیند. UUIDها رشته، schema_version
دقیقاً int برابر ۱ و aggregate_version int مثبت حداکثر bigint است؛ bool/string جای int پذیرفته
نمی‌شود. occurred_at offset صریح می‌خواهد. payload باید target_id معتبر و فقط متادیتای تایپ‌شده
action در [policy مربوط به Audit](audit.md) داشته باشد. نوع/action ناشناخته، کلید اضافی، JSON
با کلید تکراری، UTF-8 خراب، timestamp مبهم و پیام بزرگ‌تر از **۶۴ KiB** رد می‌شوند.

`contracts.py` نقطه واحد validation، canonical JSON و digest است. پیام پیش از انتشار و پیش از
مصرف بررسی می‌شود. schema جدید یا action جدید نیازمند ارتقای قرارداد/تست و هماهنگی consumerهاست؛
در نسخه فعلی unknown schema/action بی‌صدا دور انداخته نمی‌شود.

actionهای جدید Billing، Usage و Notifications نیز اکنون در policy v1 ثبت‌اند؛ subscriberهای قبلی باید پیش از خرید واقعی ارتقا یابند.

این پیام‌ها HTTP API نیستند و endpoint ساختگی برای Swagger اضافه نشده است. تمام **۴۷ مسیر /
۵۴ عملیات HTTP** فعلی همچنان در OpenAPI و تست پوشش مسیرها هستند؛ قرارداد پیام و فرمان‌ها اینجاست.

## راه‌اندازی محلی با Compose

اطلاعات کامل PostgreSQL مطابق README لازم است؛ workerها روی SQLite اجرا نمی‌شوند.
متغیرهای زیر را در `.env` با مقادیر خودتان پر کنید؛ هیچ password آماده‌ای تحویل نشده است:

```dotenv
RABBITMQ_USER=your-local-user
RABBITMQ_PASSWORD=your-local-password
INTEGRATIONS_RABBITMQ_URL=amqp://your-local-user:encoded-password@rabbitmq:5672/%2F
```

password در URL باید URL-encoded باشد ولی RABBITMQ_PASSWORD خود مقدار اصلی است. میزبان Compose
`rabbitmq` است، نه localhost مرورگر. فایل .env را commit نکنید. اطلاعات خالی باعث توقف سرویس
broker می‌شود؛ fallback خودکار به guest نداریم. در volume موجود، عوض‌کردن متغیر init لزوماً رمز
کاربر قبلی RabbitMQ را تغییر نمی‌دهد؛ تغییر رمز را از ابزار مدیریتی RabbitMQ انجام دهید.

```bash
docker compose --profile messaging up --build
# web پیش از healthy شدن migration را اجرا می‌کند؛ publisher منتظر health وب/DB و broker است.
docker compose exec web python manage.py outbox_status
docker compose logs -f publisher
```

profile پیش‌فرض بدون messaging همچنان برای API مستقل از broker کار می‌کند. AMQP و management
در Compose روی پورت میزبان publish نشده‌اند؛ ابزار مدیریتی را در شبکه داخلی/`docker compose exec`
استفاده کنید. volume مجزای rabbitmq_data داده broker را نگه می‌دارد. این Compose فقط توسعه است،
نه HA/پیکربندی production یا نتیجهٔ build/run تأییدشده در این محیط.

خارج از Compose، broker خود را راه‌اندازی و URL صریح بدهید؛ worker با PostgreSQL تنظیم‌شده:

```bash
python manage.py migrate
python manage.py publish_outbox --once --batch-size 100
python manage.py publish_outbox --poll-interval 1
python manage.py outbox_status
```

`--once` یک batch محدود **تلاش‌ها**ست؛ خروج موفق فرمان به معنی موفقیت انتشار همه پیام‌ها نیست.
state و last_error/failed_at را از DB و outbox_status بررسی کنید. supervisor باید worker را
پس از خرابی process/DB دوباره اجرا کند؛ worker HTTP server نیست و port مرورگر ندارد.

## انتشار و retry

exchange پیش‌فرض `saas.events.v1` از نوع topic و queue پیش‌فرض `saas.platform.events.v1` durable
و با `#` متصل است. queue قرنطینه همان نام با پسوند `.dead` است. topology در adapter declare
می‌شود؛ queue catch-all مانع انتشار بدون هیچ مشترک می‌شود. هر سرویس مستقل باید queue جداگانه
داشته باشد؛ consumerهای یک queue رقیب‌اند، نه گیرندهٔ نسخه‌های مستقل همه پیام‌ها.

پیام persistent و انتشار `mandatory` با publisher confirms است. فقط پس از confirm،
published_at ثبت می‌شود. timeout اتصال ۵ ثانیه، confirm پنج ثانیه، deadline عملیات انتشار
۱۲ ثانیه و مهلت cleanup دو ثانیه است؛ هزینه اتصال/declare برای هر پیام وجود دارد. این نسخه
سادگی و محدودبودن تلاش را بر throughput بالا ترجیح می‌دهد؛ بهینه‌سازی pooling نیاز به benchmark دارد.

worker ردیف Outbox را با PostgreSQL / `SKIP LOCKED` می‌گیرد و تا پایان تلاش کوتاه publish قفل
را نگه می‌دارد. این قفل، Organization lock نیست. پیام ناموفق backoff نمایی با سقف یک ساعت دارد؛
بعد از ۱۰ تلاش پیش‌فرض، failed_at ثبت و از صف pending حذف می‌شود. last_error فقط نام کلاس است،
نه متن استثنا، URL یا body. invalid envelope ذخیره‌شده نیز پس از بودجه تلاش failed می‌شود.

confirm broker و commit DB تراکنش توزیع‌شده نیستند؛ crash پس از confirm و قبل از commit می‌تواند
همان event_id را دوباره منتشر کند. تضمین **at-least-once** است، نه exactly-once و نه ترتیب انتشار.
صف‌های durable فعلی classic هستند؛ این انتخاب به معنی replication/quorum یا تحمل از دست‌رفتن
دیسک یک node نیست. برای production، HA/backup، نوع صف، سیاست overflow=reject-publish و حدود
حجم/TTL را بررسی کنید؛ drop-head/TTL دلخواه می‌تواند قرارداد عدم حذف رویداد را نقض کند.

## مصرف و ترتیب

پیش‌فرض `INTEGRATIONS_EVENT_HANDLER` خالی است؛ فرمان بدون handler واقعی صریحاً fail می‌شود و
هیچ پیام را با handler بی‌اثر ACK نمی‌کند. handler باید در settings مورداعتماد deployment ثبت شود:

```python
# در ماژول settings واقعی خود، نه ورودی کاربر یا فرمان دارای dotted path دلخواه:
INTEGRATIONS_EVENT_HANDLER = "your_real_integration.handlers.apply_platform_event"
```

این نام مثالی است و در مخزن handler تجاری HiFlow با این نام ساخته نشده است. callable واقعی یک
تابع synchronous است که envelope معتبر را می‌گیرد و **فقط اثرات DB محلی** دارد. coroutine یا
محصول generator به‌عنوان پردازش موفق پذیرفته نمی‌شود. handler باید همه actionهای stream کامل
سازمان را صریح بررسی کند؛ subscription انتخابیِ ناقص با version سراسری سازمان سازگار نیست.
برای action بی‌ربط، تصمیم no-op فقط در adapter واقعی و با تست مجاز است، نه default عمومی.

```bash
python manage.py consume_events --once
python manage.py consume_events
```

- `INTEGRATIONS_QUEUE` و `INTEGRATIONS_CONSUMER` نام queue و نام receipt/checkpoint را تعیین
  می‌کنند؛ deploymentهای مستقل DB/queue/نام‌گذاری مشخص داشته باشند. تعویض نام consumer بدون
  برنامه backfill/snapshot مجاز نیست. broker فقط یک transport مورداعتماد است، نه احراز هویت مرورگر.
- prefetch برابر ۱ است؛ handler در thread DB جدا اجرا می‌شود تا event loop heartbeat متوقف نشود.
  اتصال DB thread پاک‌سازی می‌شود. timeout واقعی query/handler باید در DB/driver تعیین شود؛
  thread پایتون نمی‌تواند handler گیرکرده را با امنیت kill کند. `consumer_timeout` broker را نیز
  با حداکثر زمان پردازش هماهنگ کنید.
- `ConsumerCheckpoint` به ازای consumer/UUID سازمان قفل می‌شود. فقط version بعدی (`last+1`)
  اجازه اجرا دارد. اولین version باید ۱ باشد؛ دریافت version ۴۴ برای مشترک جدید bootstrap معتبر نیست.
- receipt با event_id و digest canonical بررسی می‌شود. duplicate یکسان بدون تکرار handler ACK
  می‌شود. event_id یکسان با body/tenant متفاوت یا version قبلاً اعمال‌شده با ID جدید conflict است.
- handler، receipt و افزایش checkpoint یک تراکنش‌اند؛ شکست هرکدام همه اثرات DB محلی را rollback
  می‌کند. برای اثر خارجی مثل ایمیل/HTTP، outbox دیگری در همان تراکنش بسازید؛ receipt به‌تنهایی
  اثر خارجی را exactly-once نمی‌کند.
- فاصله نسخه `SequenceGap` است و بی‌صدا skip نمی‌شود. خطای handler/gap پیش‌فرض سه بار با backoff
  کوتاه تا سقف ۳۰ ثانیه بین تلاش‌ها retry می‌شود؛ پیام invalid/conflict بدون retry handler قرنطینه می‌شود.
  شمار تلاش مصرف در حافظه همین delivery است؛ crash process آن را reset می‌کند، نه شمارنده پایدار کلی.
- قرنطینه با **publish persistent و confirm به .dead، سپس ACK اصل پیام** انجام می‌شود؛ به انتقال
  best-effort داخلی classic-DLX تکیه نشده است. شکست انتشار قرنطینه/ACK، process را متوقف و اصل
  unacked را برای redelivery باقی می‌گذارد. این فاصله crash می‌تواند DLQ تکراری بسازد.
- در gap، پس از رسیدن/بازیابی نسخه مفقود، رویداد .dead را replay کنید. اگر نسخه قبلی دیگر موجود
  نیست، نیازمند snapshot/reconciliation معتبر محصول هستید؛ ابزار جعل checkpoint یا snapshot
  خودکار اضافه نشده است. راه‌اندازی subscriber جدید باید قبل از جریان رویداد یا همراه backfill
  مصوب باشد. این محدودیت شرط اتصال واقعی HiFlow است، نه موردی که با ignore حل شود.

`consume_once` قدیمی برای DB dedupe ساده باقی مانده؛ آن را جای مصرف مرتب جدید نگذارید و receipt
های legacy بدون digest را با همان consumer name به مسیر جدید مخلوط نکنید. عدم ترتیب فقط در
`consume_event` جدید fail-closed می‌شود. receipt/checkpointها را بدون سیاست مصوب حذف نکنید.

## قرنطینه و replay اپراتوری

اختیار مرکزی: کاربر فعال `is_staff=True` با `integrations.replay_integrations`. نقش owner/admin
سازمان کافی نیست؛ این دسترسی را به مرورگر expose نکرده‌ایم. shell سرور خودش مورداعتماد است و
انتخاب --operator احراز هویت در برابر صاحب shell محسوب نمی‌شود.

```bash
# فقط ردیف failed و منتشرنشدهٔ Outbox؛ همان ID/body/version/occurred_at حفظ می‌شود:
python manage.py replay_outbox --operator central-admin --event-id "$EVENT_ID"
# فقط HEAD صف .dead و فقط اگر event_id آن مطابق و envelope معتبر باشد:
python manage.py replay_dead_letter --operator central-admin --event-id "$EVENT_ID"
```

replay Outbox زیر قفل ردیف، attempts را reset و replay_count را زیاد می‌کند؛ OutboxReplay شامل
actor و تعداد تلاش قبلی در همان تراکنش ثبت می‌شود. pending/published قابل replay از این فرمان
نیستند. برای بازسازی مشترک جدید، انتشار بی‌حساب پیام‌های published به همه مشترک‌ها انجام نمی‌دهیم.

replay .dead ابتدا republish همان body به queue همان مشترک را confirm می‌کند، سپس تاریخچهٔ
DeadLetterReplay (actor، event_id، digest و queue) را ثبت و اصل .dead را ACK می‌کند. شکست DB یا
ACK ممکن است نسخه republished و اصلِ باقی‌مانده هر دو را ایجاد کند؛ dedupe مصرف‌کننده لازم است.
شناسه اشتباه در HEAD یا پیام خراب requeue و خطای فرمان می‌دهد؛ صف برای یافتن ID دلخواه drain
یا rotate نمی‌شود. قرنطینه schema ناشناخته نیازمند ارتقای قرارداد/بررسی اپراتوری است، نه replay کور.

هیچ purge، ویرایش envelope، تغییر ID، reset checkpoint یا endpoint عمومی replay نداریم. تاریخچهٔ
عملیات مرکزی به tenant ساختگی متصل نمی‌شود و event جدیدِ حلقوی تولید نمی‌کند. وضعیت aggregate
با `outbox_status` شامل pending/failed/published و عمر قدیمی‌ترین پیام due در JSON قابل مشاهده است؛
این جای metrics دائمی یا آمار ready/unacked/قرنطینه خود RabbitMQ نیست.

## امنیت، استقرار و تنظیمات

- URL باید صریح و دارای user/password باشد؛ در production اتصال remote فقط amqps با اعتبارسنجی
  گواهی پذیرفته می‌شود. amqp فقط DEBUG یا loopback مجاز است؛ TLS واقعی در این محیط آزموده نشده است.
- هر سرویس vhost/credential و ACL محدودِ exchange/queue خودش را داشته باشد. دارنده credential
  مورداعتماد می‌تواند پیام جعل کند؛ امضای سرتاسری/اعتماد صفر یا احراز هویت بین محصولات هنوز نیست.
- URL در repr تنظیمات و صفحه خطای Django redacted می‌شود؛ لاگ‌های کتابخانه AMQP برای جلوگیری
  از چاپ URL خام ساکت شده‌اند. خطاهای فرمان و DB فقط نام کلاس را نشان می‌دهند؛ troubleshooting
  را بدون فعال‌کردن log حاوی credentials انجام دهید.
- DLQ **body اصلی** را نگه می‌دارد، حتی پیام خراب ممکن است داده حساس داشته باشد. این با لاگ امن
  فرق دارد؛ دسترسی broker، رمزنگاری دیسک، retention، quota و حذف مصوب پیام خراب لازم‌اند.
- هیچ حذف خودکار Outbox/Inbox/checkpoint/history یا DLQ انجام نمی‌شود؛ retention/backup باید قبل
  از production تعیین شود. از receipt قدیمی برای dedupe پس از restore هم محافظت کنید.
- تنظیمات پیش‌فرض دیگر: OUTBOX_MAX_ATTEMPTS=10، CONSUMER_MAX_ATTEMPTS=3 و
  CONSUMER_RETRY_SECONDS=2 با پیشوند `INTEGRATIONS_` در Django settings هستند؛ نام exchange
  در settings ثابت و queue/consumer از env قابل انتخاب‌اند. URLها یا handler را از HTTP نگیرید.
- migration جدید باید قبل از worker اجرا شود؛ ردیف Outbox قدیمی pending باقی می‌ماند، digest
  receipt قدیمی خالی می‌ماند و checkpoint ساختگی برای تاریخچه قبلی تولید نمی‌شود.
- SIGINT/توقف process می‌تواند به redelivery منجر شود؛ supervisor، timeout DB و alert سن pending،
  failed، queue depth، .dead و connection failures را تنظیم کنید. مانیتورینگ دائمی/HA در این نسخه
  provision نشده است. شاخه worker روی SQL خام SQLite fallback نمی‌کند.

## تست

```bash
pytest -q
# با PostgreSQL واقعی و broker اختصاصی آزمون، هرگز production:
TEST_POSTGRES=1 TEST_RABBITMQ=1 pytest tests/test_messaging.py tests/test_rabbitmq_live.py -q
```

CI، PostgreSQL و RabbitMQ را با credential مخصوص CI اجرا می‌کند و TEST_RABBITMQ=1 می‌گذارد.
تست‌های live صف/exchange تصادفی و cleanup دارند و شامل انتشار/مصرف، duplicate پس از ACK گمشدهٔ
شبیه‌سازی‌شده، poison→قرنطینه و gap→نسخه مفقود→replay کنترل‌شده هستند. وقتی flag فعال باشد،
نبود broker نباید به skip تبدیل شود؛ تست شکست می‌خورد. این تست‌ها جای آزمون خرابی node، قطع
شبکه/TLS و load production نیستند و تا اجرای CI نتیجهٔ موفق برای broker واقعی ادعا نمی‌شود.

## نگاشت هویت زیرسرویس‌ها

مدل‌ها و APIهای read-only نگاشت مرکزی اکنون اضافه شده‌اند؛ HTTP فقط خواندن محدود هویت است،
نه publish/replay یا write دلخواه mapping. [قرارداد و مجوزها](onboarding-and-identities.md).
