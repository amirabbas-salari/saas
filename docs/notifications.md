# Notifications — صندوق خصوصی داخل برنامه

## تصمیم‌های این نسخه

انتخاب‌های کاربر: **فقط in-app، فراخوان صریح داخلی، ترجیحات مستقل هر کاربر در هر سازمان**.
هیچ اتصال خودکار به Billing، عضویت، دعوت، HiFlow یا مصرف RabbitMQ نصب نشده است. اعلان
ایمیلی، SMS، push، WebSocket، اعلان مرورگر و سرویس ارسال خارجی نداریم؛ «ثبت در لاگ» ارسال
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
  ایمیل ناشناس، کاربر دعوت‌شده ولی هنوز عضو‌نشده یا broadcast در این مرحله وجود ندارد.
- یک فراخوان فقط یک گیرنده دارد. fan-out به اعضای سازمان باید با قرارداد مجوز/حریم خصوصی و
  batch/budget مشخص اضافه شود؛ loop نامحدود روی اعضا زیر قفل مناسب نیست.
- source: طول ۱–۸۰ با الگوی `[a-z][a-z0-9_.-]{0,79}`. عنوان ۱–۱۶۰ و بدنه ۱–۴۰۰۰ نویسه،
  غیرخالی/غیرفاصله؛ کنترل‌کاراکتر، surrogate و newline عنوان رد می‌شوند. در بدنه فقط newline
  عادی از کنترل‌کاراکترها مجاز است؛ CR/tab مجاز نیست. Unicode فارسی مجاز است.
- عنوان و بدنه **plain text** هستند، نه HTML/Markdown یا URL مورداعتماد. کاربر UI باید با
  textContent/escaping رندر کند، نه innerHTML. API JSON خود تضمین امنیت یک frontend دلخواه نیست.
  attachment، HTML template و لینک آزاد در مدل وجود ندارند. توکن دعوت/رمز/داده بانکی در پیام نگذارید.

### دسته‌ها و ترجیحات

| category | رفتار |
| --- | --- |
| `activity` | اختیاری؛ پیش‌فرض فعال، قابل خاموش‌شدن توسط همان گیرنده در همان سازمان |
| `administrative` | الزامی و فقط طبقه‌بندی‌شده توسط caller مورداعتماد؛ ترجیح activity روی آن اثر ندارد |

الزامی‌بودن به معنی مجوز دورزدن scope/عضویت یا مجوز ارسال تبلیغات نیست. طبقه‌بندی باید در
کد مورداعتماد باشد و API برای انتخاب آن وجود ندارد. افزودن دستهٔ جدید باید policy، preference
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
| GET | `/` | صندوق شخص جاری؛ صفحه‌بندی ۵۰تایی، جدیدترین اول و UUID tie-breaker |
| GET | `/unread-count/` | تعداد deliveredهای همان گیرنده با read_at=null |
| GET | `/preferences/` | activity_enabled، mandatory_categories و channel ثابت in_app |
| PUT | `/preferences/` | فقط `{"activity_enabled": false}` با JSON boolean واقعی |
| GET | `/{delivery_id}/` | جزئیات فقط متعلق به خود؛ GET حالت خواندن را تغییر نمی‌دهد |
| POST | `/{delivery_id}/read/` | بدون بدنه؛ read_at نخست را ثبت و در replay حفظ می‌کند |

در صندوق `?unread=true` برای خوانده‌نشده و `?unread=false` برای خوانده‌شده است؛ نبودن آن هر دو
را نشان می‌دهد. فقط page و unread مجازند؛ پارامتر ناشناخته یا تکراری و Boolean نامعتبر 400.
مرز tenant **پیش از** validation query بررسی می‌شود. detail/count نیازمند filter نیستند و
فیلتر صندوق روی آن‌ها اعمال نمی‌شود. sort ثابت است؛ pagination استاندارد page-number در زمان
درج هم‌زمان بین دو صفحه تضمین snapshot واحد ندارد. count و inbox جدا هم snapshot مشترک ندارند.

تمام عملیات session و عضویت فعال می‌خواهند؛ PUT/POST نیازمند CSRF هستند. بدون نشست 403؛
بدون عضویت فعال یا شناسهٔ اعلانِ دیگری/سازمان دیگر/suppressed مقدار 404، بدون staff bypass.
فیلدهای recipient، organization، idempotency_key یا محتوای پیام ورودی API عمومی نیستند.
PUT فیلد ناشناخته، رشتهٔ Boolean و عدد ۰/۱ را رد می‌کند. پاسخ PUT انتخاب اعمال‌شدهٔ همان
عملیات است، نه تضمین اینکه درخواست هم‌زمان دیگری بلافاصله آن را تغییر نداده باشد.

همه پاسخ‌ها و خطاها no-store هستند. read idempotent است؛ mark-unread، mark-all، DELETE و
PATCH نداریم. برای جلوگیری از نقض constraint در عقب‌رفتن مختصر ساعت، read_at از delivered_at
کمتر نمی‌شود؛ همگام‌بودن ساعت نودها همچنان مسئولیت استقرار است.

این مرحله **۵ مسیر / ۶ عملیات HTTP** اضافه می‌کند؛ کل پروژه **۴۴ مسیر / ۵۰ عملیات** است.
همه در Swagger `/api/v1/docs/` ثبت‌اند و guard تطابق resolver/OpenAPI وجود دارد. خطاهای داخلی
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

خارج از دامنه: ایمیل/SMS/push، real-time transport، broadcast، template/ترجمهٔ خودکار، پیوست،
سرویس مستقل authenticated، اعلان دعوتِ غیرعضو، اتصال خودکار محصولات، حذف/آرشیو/retention و
محدودسازی نرخ تولید در سرویس‌های محصول. حذف خودسرانهٔ intentهای suppressed یا keyها می‌تواند
replay قدیمی را دوباره تحویل دهد؛ retention باید با دورهٔ dedupe و الزامات حریم خصوصی طراحی شود.
حساب DB و دسترسی shell مورداعتمادند؛ immutability در مسیر service است، نه تضمین tamper-proof
علیه raw SQL. قبل از production بازبینی امنیتی، سیاست محتوا/retention، backup/restore و پایش لازم است.
