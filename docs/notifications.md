# Notifications — صندوق خصوصی داخل برنامه

## تصمیم‌های این نسخه

انتخاب‌های کاربر: **فقط in-app، فراخوان صریح داخلی، ترجیحات مستقل هر کاربر در هر سازمان**.
هیچ اتصال خودکار به Billing، عضویت، دعوت، HiFlow یا مصرف RabbitMQ نصب نشده است. اعلان
ایمیلی، SMS، Web Push، اعلان مرورگر و سرویس ارسال خارجی نداریم؛ کانال WebSocket طبق سند زیر اضافه شده است. «ثبت در لاگ» ارسال
واقعی تلقی نمی‌شود. در این کانال، تحویل یعنی ثبت اتمیکِ پیام قابل‌مشاهده در صندوق، نه خواندن
توسط انسان. ارسال خارجی retryable در این مرحله لازم/پیاده نیست چون I/O بیرونی وجود ندارد.

تمام اعضای فعال سازمان می‌توانند صندوق **خودشان** را ببینند؛ مالک/مدیر/staff/superuser حق
مشاهده یا تغییر اعلان دیگری را ندارند. کاربر بعد از تعلیق عضویت به صندوق آن سازمان دسترسی
ندارد؛ با فعال‌سازی مجدد، سابقه قبلی دوباره در دسترس است. این مرحله حذف/retention خودکار ندارد.

## ساختار قابل توسعه

| فایل/مدل | مسئولیت |
| --- | --- |
| `policy.py` | دسته‌های نسخه‌بندی‌شده، اختیاری/الزامی بودن و سقف اندازه متن |
| `Notification` | intent ثابت برای یک گیرنده، محتوا، source و UUID idempotency |
| `Delivery` | وضعیت تحویل در کانال in_app و delivered_at/read_at؛ جدا از intent |
| `Preference` | انتخاب کاربر برای اعلان اختیاری در یک سازمان |
| `services.py` | اعتبارسنجی، مجوز نوشتن، dedupe، تصمیم ترجیحات و Audit/Outbox اتمیک |
| `selectors.py` | صندوق recipient-scoped، فیلتر و ترجیحات پیش‌فرض بدون write |
| `serializers.py` / `api.py` | قرارداد خواندن/خوانده‌شدن/ترجیحات و Swagger |

مدل‌ها admin قابل‌ویرایش ندارند؛ FKها PROTECT هستند. ترتیب نوشتن مثل سایر اپ‌ها قفل
Organization در ابتدای تراکنش است. در آینده افزودن کانال به Delivery ممکن است، اما صرف
افزودن enum کافی نیست: migration، سیاست opt-in، هویت گیرندهٔ تأییدشده، adapter، worker،
timeout/retry، وضعیت failure و تست provider هم لازم‌اند. امروز constraint کانال فقط in_app
را می‌پذیرد؛ کانال دیگر به‌اشتباه موفق اعلام نمی‌شود.

## قرارداد ایجاد داخلی

```python
from uuid import uuid4
from apps.notifications.services import emit_notification

# این اطلاعات باید از سرویس مورداعتماد و scope مجاز سمت سرور بیایند، نه payload مرورگر.
# key را کنار عملیات اصلی به‌صورت پایدار نگه دارید؛ retry نباید key جدید بسازد.
operation_key = uuid4()
delivery = emit_notification(
    organization_id=organization_id,
    recipient_id=user_id,
    idempotency_key=operation_key,
    source="hiflow.activity",
    category="activity",
    title="فعالیت جدید",
    body="یک پیام متنی ساده برای کاربر.",
)
```

- سرویس پایتونی **trusted in-process** است، نه endpoint و نه credential سرویس مستقل.
  رشتهٔ source صرفاً attribution است؛ احراز هویت یا مجوز جعل‌ناپذیر نیست. آن را مستقیم به
  ورودی مرورگر یا broker peer ناشناس وصل نکنید. product/resource authorization با caller است.
- گیرنده باید کاربر فعال با عضویت فعال در همان سازمان باشد، حتی در replay. ابلاغ به مهمان،
  ایمیل ناشناس یا کاربر دعوت‌شده ولی هنوز عضو‌نشده وجود ندارد. ارسال گروهی فقط برای ابلاغیهٔ مجوزدار زیر تعریف شده است.
- emit_notification فقط یک گیرنده دارد؛ ارسال گروهی ابلاغیه صرفاً با send_notice و سقف مشخص انجام می‌شود.
- source: طول ۱–۸۰ با الگوی `[a-z][a-z0-9_.-]{0,79}`. عنوان ۱–۱۶۰ و بدنه ۱–۴۰۰۰ نویسه،
  غیرخالی/غیرفاصله؛ کنترل‌کاراکتر، surrogate و newline عنوان رد می‌شوند. در بدنه فقط newline
  عادی از کنترل‌کاراکترها مجاز است؛ CR/tab مجاز نیست. Unicode فارسی مجاز است.
- عنوان و بدنه **plain text** هستند، نه HTML/Markdown یا URL مورداعتماد. کاربر UI باید با
  textContent/escaping رندر کند، نه innerHTML. API JSON خود تضمین امنیت یک frontend دلخواه نیست.
  attachment، HTML template و لینک آزاد در مدل وجود ندارند. توکن دعوت/رمز/داده بانکی در پیام نگذارید.

### دسته‌ها و ترجیحات

| category | رفتار |
| --- | --- |
| `official_notice` | الزامی، اولویت بالا، پین تا خواندن؛ فقط انتشار مجوزدار با send_notice |
| `activity` | اختیاری؛ پیش‌فرض فعال، قابل خاموش‌شدن توسط همان گیرنده در همان سازمان |
| `administrative` | الزامی و فقط طبقه‌بندی‌شده توسط caller مورداعتماد؛ ترجیح activity روی آن اثر ندارد |

الزامی‌بودن به معنی مجوز دورزدن scope/عضویت یا مجوز ارسال تبلیغات نیست. طبقه‌بندی باید در
کد مورداعتماد باشد؛ API عمومی تغییر دسته ندارد و API ابلاغیه همیشه official_notice می‌سازد. افزودن دستهٔ جدید باید policy، preference
و schema/test صریح داشته باشد؛ دسته ناشناس fail-closed با invalid_notification رد می‌شود.
GET ترجیحات بدون row مقدار پیش‌فرض می‌دهد و هیچ رکورد یا رویداد ایجاد نمی‌کند. اولین PUT
حتی برای مقدار پیش‌فرض، انتخاب صریح را ثبت می‌کند؛ تکرار مقدار موجود، no-op است.

### Idempotency و suppression

کلید یکتا `(organization, recipient, idempotency_key)` است. همان key باید source/category/
title/body دقیقاً یکسان داشته باشد. پارامتر متفاوت `notification_key_conflict` (409)؛ نه تغییر
متن قبلی، نه ایجاد پیام دوم. همان کلید در سازمان یا برای گیرنده دیگر عملیات مستقلی است.

اگر activity خاموش باشد، intent و Delivery با وضعیت **suppressed** ثبت می‌شوند؛ تحویل/خواندن
ندارند و از تمام APIهای صندوق/شمارش/جزئیات مخفی‌اند. این سابقه برای dedupe است و در DB داخلی
محتوا را نگه می‌دارد؛ خاموش‌کردن اعلان معادل توقف ثبت اطلاعات یا حذف سابقه نیست. replay بعد از
روشن‌شدن تنظیمات هم suppressed می‌ماند. برای پیام واقعاً جدید، key جدید بدهید؛ key جدید نباید
برای دورزدن ترجیح کاربر یا retry نادرست استفاده شود.

خاموش‌کردن فعالیت پیام‌های قبلاً delivered را پنهان نمی‌کند. تغییرات فقط روی intentهای جدید
اثر می‌گذارند. retry اعلان readشده نیز همان read_at و Delivery را برمی‌گرداند و پیام را unread
نمی‌کند. delivered و suppressed هر دو تصمیم نهایی این کانال‌اند؛ عملیات ارسال مجدد عمومی نداریم.

## API و Swagger

پیشوند: `/api/v1/organizations/{organization_id}/notifications`

| روش | پسوند | قرارداد |
| --- | --- | --- |
| GET | `/` | صندوق شخص جاری؛ صفحه‌بندی ۵۰تایی، ابلاغیه نخوانده اول، سپس جدیدترین و UUID tie-breaker |
| GET | `/unread-count/` | تعداد deliveredهای همان گیرنده با read_at=null |
| GET | `/preferences/` | activity_enabled، mandatory_categories و channel ثابت in_app |
| PUT | `/preferences/` | فقط `{"activity_enabled": false}` با JSON boolean واقعی |
| GET | `/{delivery_id}/` | جزئیات فقط متعلق به خود؛ GET حالت خواندن را تغییر نمی‌دهد |
| POST | `/{delivery_id}/read/` | بدون بدنه؛ read_at نخست را ثبت و در replay حفظ می‌کند |

در صندوق `?unread=true` برای خوانده‌نشده و `?unread=false` برای خوانده‌شده است؛ نبودن آن هر دو
را نشان می‌دهد. فقط page و unread و category (یکی از دسته‌های جدول بالا) مجازند؛ پارامتر ناشناخته یا تکراری و Boolean نامعتبر 400.
مرز tenant **پیش از** validation query بررسی می‌شود. detail/count نیازمند filter نیستند و
فیلتر صندوق روی آن‌ها اعمال نمی‌شود. sort ثابت است؛ pagination استاندارد page-number در زمان
درج هم‌زمان بین دو صفحه تضمین snapshot واحد ندارد. count و inbox جدا هم snapshot مشترک ندارند.

تمام عملیات session و عضویت فعال می‌خواهند؛ PUT/POST نیازمند CSRF هستند. بدون نشست 403؛
بدون عضویت فعال یا شناسهٔ اعلانِ دیگری/سازمان دیگر/suppressed مقدار 404، بدون staff bypass.
در API صندوق، فیلدهای recipient، organization، idempotency_key یا محتوای پیام ورودی نیستند.
PUT فیلد ناشناخته، رشتهٔ Boolean و عدد ۰/۱ را رد می‌کند. پاسخ PUT انتخاب اعمال‌شدهٔ همان
عملیات است، نه تضمین اینکه درخواست هم‌زمان دیگری بلافاصله آن را تغییر نداده باشد.

همه پاسخ‌ها و خطاها no-store هستند. read idempotent است؛ mark-unread، mark-all، DELETE و
PATCH نداریم. برای جلوگیری از نقض constraint در عقب‌رفتن مختصر ساعت، read_at از delivered_at
کمتر نمی‌شود؛ همگام‌بودن ساعت نودها همچنان مسئولیت استقرار است.

صندوق **۵ مسیر / ۶ عملیات** و ابلاغیه **۳ مسیر / ۴ عملیات** دارند؛ با افزوده‌های حاکمیت و انتشار، کل پروژه **۶۲ مسیر / ۷۵ عملیات HTTP** است؛ WebSocket خارج از OpenAPI است.
همه در Swagger `/api/docs` ثبت‌اند و guard تطابق resolver/OpenAPI وجود دارد. خطاهای داخلی
ایجاد: invalid_notification (400)، notification_key_conflict (409)، missing recipient membership
(404)؛ این‌ها API عمومی ایجاد اعلان نیستند.

## اتمیک‌بودن، Audit و Integrations

ساخت intent، تصمیم Delivery، ثبت Audit و Outbox یک تراکنش‌اند. شکست هرکدام یا rollback
تراکنش والد، پیام قابل‌مشاهدهٔ نیمه‌کاره باقی نمی‌گذارد. read/preference هم atomic هستند.
تکرار درخواست هیچ رویداد جدیدی اضافه نمی‌کند؛ نوشتن هم‌زمان تنظیمات و ایجاد پیام زیر همان
قفل، یکی از دو نتیجه سریالی معتبر را دارد. چند محصول یک سازمان فعلاً همان قفل مشترک tenant
را استفاده می‌کنند؛ correctness اولویت دارد و هیچ شبکه‌ای زیر این قفل نیست.

Actionهای جدید:

- `notification.created`: target_id شناسه Delivery، شامل تصمیم suppressed هم هست؛ نه تأیید خواندن.
- `notification.read`: target_id همان Delivery، actor گیرنده.
- `notification.preference_changed`: target_id شناسه Preference، actor همان کاربر.

metadata هر سه **خالی** است؛ title/body/source/recipient/key و تنظیمات خصوصی به Audit/Outbox
کپی نمی‌شوند. جداسازی صندوق با Audit سازمانی متفاوت است: Audit مجاز ممکن است وجود عمل و
actor read/preference را ببیند، ولی محتوا را نه. برای نیاز محرمانگی همین occurrence هم، پیش
از production سیاست audit را بازبینی کنید. consumer قدیمی باید allowlist actionها را قبل از
فعال‌سازی ارتقا دهد؛ پیام ناشناخته طبق قرارداد v1 قرنطینه می‌شود. هیچ handler ایجاد خودکار
از همین eventها نصب نشده؛ adapter آینده نباید notification.* را دوباره به خودش بازتولید کند.

شمارهٔ سراسری رویداد سازمان در record_change با افزایش SQL و refresh همان ستون ثبت می‌شود؛
این کار مانع بازنویسی version توسط آبجکت stale در سرویس‌های تو‌در‌تو است. caller همچنان موظف
به قفل Organization و تراکنش دامنه است؛ SQL increment جایگزین lock discipline نیست.

## راه‌اندازی، آزمون و محدودیت‌ها

```bash
python manage.py migrate
pytest tests/test_notifications.py tests/test_notification_concurrency.py tests/test_openapi.py -q
python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml
```

سرویس خارجی، worker یا تنظیم secret برای in-app لازم نیست. index ترکیبی سازمان/گیرنده برای
انتخاب intentها و unique indexهای key/کانال/preferences موجودند؛ inbox از select_related
برای جلوگیری از N+1 استفاده می‌کند. بزرگی تاریخچه، نرخ اعلان و بار pagination باید در استقرار
پایش و load-test شوند؛ این تحویل نتیجهٔ آزمون بار یا سقف ارسال عملیاتی ادعا نمی‌کند.

تست‌ها شامل recipient/tenant/عضویت غیرفعال، suppression و mandatory، replay/conflict، plain
text/اندازه و کنترل‌کاراکتر، CSRF واقعی، strict PUT، unread/filter/pagination/no-store، ثابت‌ماندن
تعداد query، rollback همه انتقال‌ها و تراکنش والد، DB constraints و پنج رقابت PostgreSQL واقعی
برای emit/read/preference هستند. موفقیت واقعی RabbitMQ از مرحله قبلی هنوز تأیید نشده است؛
تست‌های broker در CI تنظیم شده‌اند اما نتیجهٔ CI در این محیط ادعا نمی‌شود. in-app به broker
برای دیده‌شدن وابسته نیست؛ broker قطع باشد event در Outbox می‌ماند.

خارج از دامنه: ایمیل/SMS/push، real-time transport، broadcast نامحدود، template/ترجمهٔ خودکار، پیوست،
سرویس مستقل authenticated، اعلان دعوتِ غیرعضو، اتصال خودکار محصولات، حذف/آرشیو/retention و
محدودسازی نرخ تولید در سرویس‌های محصول. حذف خودسرانهٔ intentهای suppressed یا keyها می‌تواند
replay قدیمی را دوباره تحویل دهد؛ retention باید با دورهٔ dedupe و الزامات حریم خصوصی طراحی شود.
حساب DB و دسترسی shell مورداعتمادند؛ immutability در مسیر service است، نه تضمین tamper-proof
علیه raw SQL. قبل از production بازبینی امنیتی، سیاست محتوا/retention، backup/restore و پایش لازم است.


## ابلاغیه رسمی: انتشار، اولویت و گزارش خواندن

درخواست جدید کاربر، استثنای صریحی بر «ایجاد صرفاً داخلی» است: انتشار توسط مدیر/مالک یا
دارنده مجوز جزئی `notices.send`. نقش‌های owner/admin پیش‌فرض این مجوز را دارند؛ override
طبق قواعد موجود پلتفرم قابل اعطا/لغو است. staff/superuser بدون عضویت و مجوز حق ارسال یا
گزارش ندارد. تعلیق عضویت یا حساب، مجوز را قطع می‌کند. گزارش تمام ابلاغیه‌های همان سازمان
برای دارندگان همین مجوز در دسترس است، نه صرفاً ارسال‌های خودشان.

`OfficialNotice` انتشار ثابت سازمانی است؛ Notificationهای متصل، snapshot گیرندگان زمان ارسال
را تشکیل می‌دهند. ارسال، ایجاد تمام Deliveryها، Audit و Outbox زیر قفل سازمان یک تراکنش‌اند؛
شکست هر بخش کل انتشار را rollback می‌کند. شبکه/ایمیل در تراکنش وجود ندارد. emit_notification
دسته official_notice را رد می‌کند تا مسیر مجوزدار دور زده نشود. constraint دیتابیس اتصال
دسته رسمی به notice و یکتایی notice/recipient را کنترل می‌کند؛ سازگاری سازمان/متن و ثبات
snapshot در service برقرار است، نه محافظت علیه raw SQL یا دسترسی مستقیم DB.

- `priority="high"` حتی پس از خواندن؛ `is_pinned=true` فقط تا اولین mark-read صریح گیرنده.
- صندوق ابلاغیه‌های نخوانده را پیش از سایر اعلان‌ها مرتب می‌کند؛ GET هرگز read ثبت نمی‌کند.
- `notice_id` در پیام رسمی پر و در اعلان عادی null است. activity_enabled ابلاغیه را suppress نمی‌کند.
- mark-read همان endpoint خصوصی قبلی است؛ مدیر نمی‌تواند از طرف گیرنده پیام را خوانده اعلام کند.
- وضعیت read صرفاً timestamp اقدام صریح حساب کاربری است، نه اثبات مشاهده، درک، امضا یا ابلاغ قانونی.
- پین و گزارش در قرارداد backend آماده‌اند؛ UI جدید صندوق/گزارش در این تحویل ساخته نشده است.

### API

پیشوند: `/api/v1/organizations/{organization_id}/notices/`

| روش | پسوند | قرارداد |
| --- | --- | --- |
| GET | خالی | انتشارهای رسمی سازمان، شمار کل/خوانده/نخوانده؛ ۵۰تایی، جدیدترین اول |
| POST | خالی | ساخت انتشار رسمی و snapshot تحویل؛ 201 برای ارسال و replay موفق |
| GET | `{notice_id}/` | جزئیات رسمی و recipient_count/read_count/unread_count |
| GET | `{notice_id}/receipts/` | گزارش ۵۰تایی recipient_id/username، delivery_id، delivered_at، read_at، is_read |

نمونه بدنه POST (session + CSRF لازم):

```json
{
  "idempotency_key": "<UUID ساخته‌شده توسط فراخواننده و ثابت برای retry>",
  "title": "ابلاغیه داخلی",
  "body": "متن ساده ابلاغیه",
  "recipient_ids": ["<UUID عضو فعال>"]
}
```

recipient_ids اختیاری است: نبود آن یعنی همه کاربران و عضویت‌های فعال در لحظه ارسال؛ بودن آن
یعنی ۱ تا ۵۰۰ UUID متمایز و مجاز. سقف کل audience، ۵۰۰ است؛ بیشتر از سقف **کامل رد می‌شود**،
نه ارسال ناقص. برای سازمان بزرگ باید زیرمجموعه صریح انتخاب شود؛ fan-out نامحدود/worker نداریم.
متن همان محدودیت plain-text عنوان ۱۶۰/بدنه ۴۰۰۰ را دارد. category/priority/sender/read ورودی نیستند.

کلید انتشار در سازمان یکتا است. replay فقط با sender، محتوا، نوع audience و مجموعه انتخابی
یکسان پذیرفته می‌شود؛ ناسازگاری `notice_key_conflict` با 409. در حالت all، عضویت‌های جدید
به replay اضافه نمی‌شوند؛ read_at قدیمی هرگز reset نمی‌شود. لغو مجوز، replay را هم ممنوع می‌کند.
PATCH/DELETE/فوروارد یا ویرایش مخاطبان پس از ارسال نداریم.

گزارش `?read=true` یا `?read=false` می‌پذیرد؛ پارامتر اضافی/تکراری یا Boolean نامعتبر 400.
گیرندگان بعداً تعلیق‌شده در snapshot گزارش باقی می‌مانند؛ عضو جدید به آن اضافه نمی‌شود.
این دسترسی فقط برای ابلاغیه است و صندوق activity/administrative خصوصی دیگران را باز نمی‌کند.
گزارش شامل متن اعلان عادی، ایمیل یا سایر اطلاعات پروفایل نیست. فهرست/شمارها و صفحات جدا
snapshot مشترک ندارند و خواندن هم‌زمان می‌تواند نتیجه درخواست بعدی را تغییر دهد.

همه پاسخ‌ها no-store؛ بدون نشست 403، بدون عضویت فعال یا شناسه بیرون سازمان 404، نبود
مجوز 403. POST زیر بودجه DB مستقل کاربر (`NOTICE_SEND_USER_LIMIT=20` در پنجره
`ACCOUNTS_ONBOARDING_WINDOW_SECONDS`) است؛ ورودی نامعتبر و replay نیز هزینه دارند؛ GET
محدودیت اختصاصی جدید ندارد. این سقف جایگزین کنترل نرخ زیرساخت و پایش abuse نیست.

رویداد جدید `notice.sent` target_id انتشار و فقط metadata `recipient_count` (۱..۵۰۰) دارد.
محتوا، فهرست گیرندگان و کلید در Audit/Outbox کپی نمی‌شود. read همچنان notification.read ثبت
می‌کند. consumerهای allowlist باید قبل از فعال‌سازی این action به‌روز شوند؛ تحویل درون‌برنامه‌ای
به broker وابسته نیست. گزارش خواندن داده حساس سازمانی است؛ قبل production، سیاست مجوز،
محتوا، retention و اطلاع‌رسانی به کاربران باید بازبینی شود.

### migration و rollback

organizations/0007 مجوز جدید و notifications/0003 انتشار/ارتباط/constraintها را اضافه می‌کنند.
پیام‌ها، read_at و ترجیحات قبلی حفظ می‌شوند؛ هیچ اعلان قبلی به ابلاغیه تبدیل نمی‌شود.
قبل deploy بکاپ بگیرید و migrate را اجرا کنید؛ در این محیط فقط روی دیتابیس‌های آزمون اجرا شده‌اند.
Rollback سازمان overrideهای notices.send را حذف می‌کند چون constraint نسخه قبل آن‌ها را
نمی‌پذیرد. پس از انتشار ابلاغیه، downgrade ساده مناسب نیست: ابتدا نوشتن متوقف، بکاپ و برنامه
داده برای رسمی‌ها تهیه شود؛ constraint دسته قدیمی official_notice را قبول نمی‌کند. حذف داده
خودکار برای دورزدن این محدودیت انجام نمی‌شود. rollback از بکاپ باید آزمایش شود.

آزمون‌های جدید در test_official_notices، test_official_notice_concurrency و
 test_official_notice_migrations، مجوز/حریم خصوصی، audience، pin/read، pagination، CSRF/budget،
اتمیک‌بودن، replay، مهاجرت داده قدیمی و پنج رقابت PostgreSQL واقعی را پوشش می‌دهند.


## قرارداد جدید اعلان زنده و انتشار

طبق درخواست بعدی کاربر، WebSocket و API ارسال عادی/رسمی و ارسال به کاربران mapped سرویس
اضافه شد. بخش‌های «ایجاد داخلی» بالا مربوط به emit_notification و API صندوق‌اند؛ API انتشار
جدید استثنای مجوزدار است و category در آن activity یا official_notice است. راه‌اندازی ASGI،
محدودیت sampling سه‌ثانیه‌ای، سقف ۵۰۰ تحویل، نقش مدیر سرویس و APIهای دقیق در
[اعلان زنده و حاکمیت](realtime-and-governance.md) آمده است و بر محدودیت‌های تاریخی مقدم است.


## دسته‌های اعلان و تیکت WebSocket

`GET /api/v1/organizations/{organization_id}/notifications/categories/` برای metadata دسته‌ها
و `POST /api/v1/organizations/{organization_id}/notifications/ws-ticket/` برای تیکت
یک‌بارمصرف مقید به نشست/کاربر/سازمان/Origin اضافه شدند. صدور با session+CSRF و handshake
با subprotocol notifications.ticket.v1 و اولین پیام authenticate انجام می‌شود؛ URL تیکت ندارد.
قرارداد، نمونه پاسخ و اتصال فرانت‌اند، حدود و migration در [مستندات تیکت](notification-metadata-and-tickets.md).
