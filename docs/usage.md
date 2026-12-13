# Usage / Credits — دفترکل اعتبار محصولی

## قرارداد این مرحله

انتخاب‌های کاربر: کیف مستقل برای هر **سازمان × محصول**، تخصیص دستی مرکزی، موجودی بدون
انقضا، رزرو/مصرف/آزادسازی و فراخوان سرویس داخلی مورداعتماد. اعتبار **واحد صحیح غیرپولی**
است؛ ریال، موجودی بانکی، ارزش قابل‌استرداد یا توکن احراز هویت نیست. Billing تغییر نکرده است:
خرید/تمدید اشتراک فعلی اعتبار خودکار نمی‌سازد و تخصیص اعتبار هم اشتراک یا seat نمی‌سازد.

گزارش این مرحله فقط برای owner فعال سازمان است. admin یا superuser بدون عضویت مالک bypass
ندارند؛ مجوز مرکزی `usage.allocate_credits` به‌تنهایی اجازهٔ خواندن tenant API نمی‌دهد.
احراز هویت مستقل سرویس/HiFlow، درگاه خرید اعتبار و سهمیهٔ همراه پلن خارج از دامنه‌اند.

## معماری و مالکیت

- `models.py`: ساختار و constraints پایگاه داده؛ در admin قابل ویرایش نیستند.
- `services.py`: تنها مسیر نوشتن دامنه؛ تراکنش، اعتبارسنجی، قفل، ledger و Audit/Outbox.
- `selectors.py`: خواندن مجوزدار و ابزار بررسی سازگاریِ بدون اصلاح خودکار.
- `serializers.py` / `api.py`: فقط گزارش؛ هیچ credit amount، هویت محصول مصرف‌کننده یا وضعیت
  موفقیت عملیات از مرورگر پذیرفته نمی‌شود.
- management commands: تخصیص مجوزدار، نهایی‌سازی انقضا و بررسی مستقل دفترکل.

مدل‌ها:

| مدل | مسئولیت |
| --- | --- |
| Wallet | یکتا برای organization/product؛ balance تسویه‌شده و sequence آخرین ledger |
| Reservation | مبلغ رزرو، کلید UUID تکرار، مهلت و وضعیت terminal؛ قابل تمدید/ویرایش نیست |
| LedgerEntry | تاریخچهٔ append-only در service با ترتیب یکتای wallet/sequence، delta و balance_after |

روابط مالی `PROTECT` هستند؛ حذف cascade از محصول/سازمان/اپراتور باعث پاک‌شدن تاریخچه نمی‌شود.
مبلغ‌ها از ۱ تا `9223372036854775807` هستند؛ bool، float، رشته عددی و مقدار خارج از محدوده
در service رد می‌شوند. balance هیچ‌وقت منفی نیست و overflow قبل از نوشتن رد می‌شود.
sequence مثبت و یکتاست؛ سقف آن هم کنترل می‌شود. JSON عدد صحیح است: کلاینت JavaScript باید
برای مقدارهای بزرگ‌تر از `Number.MAX_SAFE_INTEGER` از parser صحیحِ bigint/اعداد دقیق استفاده کند؛
استفاده از float برای محاسبات اعتباری مجاز نیست.

## محاسبه موجودی و زمان

```text
balance   = مجموع delta تمام entryهای کیف
reserved  = مجموع مبلغ Reservationهای held که expires_at > as_of دارند
available = balance - reserved
```

- تخصیص: delta مثبت؛ مصرف: delta منفی؛ رزرو/آزادسازی/انقضا: delta صفر.
- رزرو، balance را کم نمی‌کند؛ فقط available را مسدود می‌کند.
- مصرف نهایی یک‌باره و مثبت است؛ حداکثر مبلغ رزروشده. اگر کمتر مصرف شود، **تمام باقی‌مانده**
  آزاد است و رزرو terminal می‌شود؛ مصرف جزئیِ چندمرحله‌ای نداریم. برای عدم مصرف، release کنید.
- زمان `expires_at` از سوی سرویس معتبر به‌صورت aware ارسال می‌شود؛ برای رزرو جدید باید در
  لحظهٔ بررسی زیر قفل، حداقل یک ثانیه و حداکثر هفت روز در آینده باشد. برای کار دیرتر، رزرو
  جدید لازم است؛ تغییر مهلت رزرو قبلی پیاده نشده است.
- در `expires_at` دقیق، رزرو دیگر موجودی را مسدود نمی‌کند و مصرف آن رد می‌شود. ملاک ساعت
  سرور پس از گرفتن قفل است، نه ساعت مرورگر. تأیید تکراریِ مصرف قبلاً موفق حتی پس از مهلت، no-op است.
- زمان‌ها UTC/aware هستند؛ ساعت نودهای برنامه باید همگام باشد. تست رفتار ساعت شبیه‌سازی شده،
  جای آزمون NTP/clock skew عملیاتی را نمی‌گیرد.
- پاک‌سازی هیچ نقشی در صحت موجودی ندارد؛ snapshot و reserve مستقیماً مهلت را در SQL لحاظ
  می‌کنند. وضعیت ذخیره‌شده ممکن است هنوز held باشد اما effective_status در گزارش expired است.

## چرخه و idempotency

```text
held ── consume(amount <= reserved) ──> consumed + آزادسازی باقی‌مانده
held ── release پیش از مهلت ──────────> released
held ── release/cleanup پس از مهلت ───> expired
```

- تخصیص با `reference` **سراسری یکتا** انجام می‌شود. همان reference، همان سازمان/محصول/مبلغ
  را replay می‌کند؛ پارامتر متفاوت 409 است. اپراتور همان تخصیصِ موفق را نمی‌تواند با تکرار افزایش دهد.
- مرجع تخصیص باید غیرحساس، trimشده، ۱–۱۶۰ نویسه و بدون کنترل‌کاراکتر باشد؛ متن شرح آزاد،
  شماره کارت، توکن یا داده شخصی در آن نگذارید. مرجع در DB داخلی باقی می‌ماند، نه پاسخ API،
  Audit، Outbox یا خروجی فرمان. CLI مرجع را argument می‌گیرد؛ shell history محل secret نیست.
- کلید UUID رزرو به همان کیف محدود است؛ retry باید **همان مبلغ و همان expires_at** را بفرستد.
  در retry دوباره now+TTL نسازید. همان کلید با پارامتر متفاوت reservation_key_conflict است.
- replay رزرو مصرف‌شده/آزادشده/منقضی آن را زنده نمی‌کند؛ برای عملیات جدید key جدید بسازید.
- مصرف مجدد همان reservation با همان amount یک no-op است؛ مقدار متفاوت یا وضعیت بسته 409.
  برای consume کلید مستقل نیاز نیست؛ خود reservation هویت عملیات نهایی است.
- release رزرو released/expired idempotent است؛ release رزرو consumed **refund نیست** و رد می‌شود.
- هر تخصیص/انتقال موفق فقط یک LedgerEntry و یک Audit/Outbox اتمیک دارد؛ replay تاریخچه تکراری نمی‌سازد.

## هویت مصرف‌کننده و الگوی اتصال داخلی

`ProductConsumer` فقط **هویت صریح و immutable درون پردازش مورداعتماد** است، نه رمز، امضا یا
مرز امنیتی در برابر کسی که توان اجرای Python در سرور دارد. constructor آن عمومی است؛
هرگز product_id یا سازمان دلخواه کاربر مرورگر را مستقیم به این adapter وصل نکنید. endpoint
سرویس مستقل باید ابتدا احراز هویت واقعی و allowlist محصول داشته باشد؛ در این تحویل وجود ندارد.

```python
from datetime import timedelta
from uuid import uuid4
from django.utils import timezone
from apps.usage.services import ProductConsumer, reserve_credits, consume_credits, release_credits

# product_id از تنظیمات مورداعتماد محصول، org_id از منبع مجاز سمت سرور.
identity = ProductConsumer(product_id)
operation_key = (
    uuid4()
)  # باید همراه عملیات به شکل پایدار ذخیره شود، نه هر بار retry دوباره ساخته شود.
deadline = timezone.now() + timedelta(minutes=10)  # این مقدار دقیق نیز برای retry حفظ شود.
held = reserve_credits(
    consumer=identity,
    organization_id=org_id,
    amount=100,
    idempotency_key=operation_key,
    expires_at=deadline,
)
# عملیات واقعی را بیرون از تراکنش و قفل ledger انجام دهید.
# فقط برای همان رزرو held و معتبر به اجرای کار جدید اقدام کنید؛ replay، مجوز اجرای دوباره نیست.
consume_credits(consumer=identity, organization_id=org_id, reservation_id=held.pk, amount=70)
# مسیر شکست قبل از مصرف به‌جای consume:
# release_credits(consumer=identity, organization_id=org_id, reservation_id=held.pk)
```

سرویس محصول باید **قبل از کار واقعی**، هویت و مجوز کاربر/منبع و entitlement سازمان و ظرفیت را در خود محصول را مستقل بررسی کند.
داشتن موجودی credit معادل مجوز دسترسی به محصول نیست. همچنین این adapter نمی‌تواند ارسال
ایمیل/درخواست HTTP/اجرای AI را با DB در یک تراکنش اتمیک قرار دهد؛ برای کار بیرونی، شناسه پایدار
عملیات، outbox/receipt سمت محصول و recovery لازم است. اگر کار بیرونی موفق شود اما consume
قبل از مهلت نرسد، consume منقضی را رد می‌کند؛ هفت روز TTL ضمانت تسویهٔ بیرونی نیست. محصول
باید مهلت را متناسب انتخاب و اختلاف را reconcile کند، نه نتیجهٔ API را جعل کند.

برای اثر کاملاً محلی در همان PostgreSQL می‌توان بررسی موفقیت و اثر DB خود محصول و
`consume_credits` را در تراکنش بیرونی مشترک قرار داد؛ ترتیب قفل Organization باید اول باشد.
این راه برای سرویس/DB مستقل یا شبکه تضمین اتمیک ایجاد نمی‌کند. فعلاً handler واقعی HiFlow
یا اجرای job خارجی اضافه نشده است.

## API گزارش و Swagger

پیشوند: `/api/v1/organizations/{organization_id}/usage/products/{product_id}`

| روش | پسوند | پاسخ |
| --- | --- | --- |
| GET | `/wallet/` | balance/reserved/available/as_of در snapshot زیر قفل مشترک با نویسندگان |
| GET | `/ledger/` | صفحه‌بندی ۵۰تایی، نزولی با sequence یکتای کیف، بدون reference یا actor |
| GET | `/reservations/` | صفحه‌بندی ۵۰تایی، جدیدترین اول با UUID tie-breaker، stored/effective status |

همه owner فعال، session و no-store دارند. بدون نشست 403؛ عضو غیرمالک 403؛ بدون عضویت فعال
یا کیف همان سازمان/محصول 404. کیف در GET/reserve ایجاد نمی‌شود؛ فقط اولین تخصیص آن را
می‌سازد. هیچ staff bypass، write API، کسر مستقیم مرورگر، refund یا endpoint ساختگی نداریم.
اگر reserved از balance بیشتر باشد wallet snapshot با credit_integrity_error (409) متوقف می‌شود.

صفحه‌بندی ledger از نوع page-number استاندارد پروژه است؛ در زمان درج هم‌زمان، صفحات جدا
snapshot واحد تضمین نمی‌کنند. sequence برای تشخیص ترتیب/فاصله است، نه cursor یا API export
جامع. پاسخ snapshot یک زمان واحد دارد؛ timestamp مؤثر رزروهای هر پاسخ نیز یکسان است.

تمام مسیرها و پاسخ‌ها در Swagger `/api/docs` مستندند. این مرحله ۳ مسیر/۳ عملیات می‌افزاید؛
کل پروژه **۳۹ مسیر / ۴۴ عملیات HTTP** دارد و تطابق resolver و schema تست می‌شود.

## فرمان‌ها

```bash
python manage.py migrate

# فقط staff فعال با usage.allocate_credits؛ نقش tenant کافی نیست:
python manage.py allocate_credits \
  --operator central-admin --organization "$ORGANIZATION_ID" --product "$PRODUCT_ID" \
  --amount 10000 --reference credits-approved-batch-001

# زمان‌بندی مثلاً هر دقیقه توسط scheduler استقرار؛ خود برنامه scheduler جدیدی نصب نمی‌کند:
python manage.py expire_credit_reservations --limit 500

# بررسی فقط خواندنی یک کیف؛ O(n)، قفل کل سازمان تا انتهای scan، در بازه کم‌بار اجرا شود:
python manage.py verify_credit_wallet \
  --organization "$ORGANIZATION_ID" --product "$PRODUCT_ID"
```

`--operator` برای ثبت هویت اپراتور و بررسی مجوز است؛ در برابر صاحب shell احراز هویت جدید
ایجاد نمی‌کند. فرمان‌های expire/verify برای scheduler/operator با shell مورداعتماد هستند و
API عمومی ندارند. حد batch از ۱ تا ۵۰۰۰ است؛ هر رزرو در تراکنش جدا نهایی می‌شود. شکست وسط
batch، موفقیت‌های قبلی را rollback نمی‌کند؛ تکرار امن است و همان نقطه‌های باقی‌مانده را می‌گیرد.
تعداد خروجی، candidates بررسی‌شده است و در رقابت دو worker لزوماً تعداد transition جدید نیست.

فرمان verify ترتیب پیوسته و balance_after تمام prefixهای دفترکل، balance/sequence کیف،
تعداد entry آغاز/پایان هر رزرو، delta مصرف متناظر و سقف مجموع رزروهای مؤثر را بررسی می‌کند.
در مغایرت exit ناموفق دارد؛ هیچ موجودی یا history را بازنویسی نمی‌کند. این فرمان scan کامل
است و جای metrics/alert دائمی را نمی‌گیرد. در دسترسی raw SQL می‌توان داده و تاریخچه را با هم
دستکاری کرد؛ این ledger سیستم tamper-proof یا حسابداری دوبل قانونی نیست.

## قفل، یکپارچگی و رویدادها

تمام نویسندگان اول Organization را قفل می‌کنند؛ wallet/read-snapshot از همان قفل تبعیت
می‌کنند. رقابت بین محصولات یک سازمان نیز فعلاً سریالی است؛ این انتخاب عمداً با نسخهٔ سراسری
tenant در Outbox سازگار است. تقسیم قفل بر محصول بدون بازطراحی ترتیب event مجاز نیست.
هیچ I/O شبکه‌ای زیر قفل نیست؛ برای production PostgreSQL لازم است. SQLite فقط smoke/development.

Constraints شامل یکتایی کیف، reference جهانی، کلید رزرو در کیف، sequence دفترکل و entry هر
نوع برای رزرو، مثبت‌بودن مبالغ، نامنفی‌بودن balance، سازگاری فیلدهای terminal و نوع/delta entry
هستند. بین‌جدولی بودن balance و append-only به service/مجوز DB و reconciliation تکیه دارد؛
Django save/bulk_update/raw SQL مسیر دامنه مجاز نیست. مدل‌ها در ادمین مرکزی فقط‌خواندنی‌اند؛ تخصیص اعتبار از فرم کنترل‌شده به سرویس دامنه می‌رود.

Actionهای جدید: `usage.allocation`، `usage.reservation`، `usage.consumption`، `usage.release`،
`usage.expiration`. target_id شناسه LedgerEntry است و metadata فقط product_id؛ reference،
قیمت، ورودی کاربر و مقدار مصرف خصوصی منتشر نمی‌شود. actor فقط در تخصیص اپراتور است؛ عملیات
داخلی actor=None و هویت محصول در metadata ثبت می‌شود. version سازمان، ledger و Outbox اتمیک‌اند.
subscriberهای قدیمی باید allowlist این actionها را قبل از فعال‌سازی مصرف ارتقا دهند؛ وگرنه
پیام ناشناخته را طبق قرارداد fail-closed قرنطینه می‌کنند. قطع broker ledger را rollback
نمی‌کند؛ پیام در Outbox منتظر می‌ماند. تست broker واقعی هنوز از مرحله Integrations تأیید نشده است.

## خطاها و ادامه توسعه

خطاهای 400: `invalid_usage_input`. خطاهای 409: `allocation_reference_conflict`،
`credit_overflow`، `credit_sequence_overflow`، `reservation_key_conflict`، `insufficient_credits`،
`reservation_closed`، `reservation_expired`، `reservation_amount_exceeded` و `credit_integrity_error`.
نبود هویت داخلی ProductConsumer معتبر 403 و نبود منبع در scope صحیح 404 است؛ این‌ها service
errors هستند و به معنی وجود API عمومی متناظر نیستند.

```bash
pytest tests/test_usage.py tests/test_usage_concurrency.py tests/test_openapi.py -q
```

پوشش: جداسازی tenant/product، مجوز تخصیص، محدودیت integer/overflow، retry، انقضای دقیق،
مصرف کمتر و آزادسازی باقی‌مانده، ممنوعیت refund با release، rollback همه انتقال‌ها هنگام شکست
Outbox، تشخیص اختلاف، pagination، Swagger و رقابت واقعی PostgreSQL شامل reserve/consume/
release/allocation و cleanup هم‌زمان. تست بار، clock skew، worker خارجی یا حسابداری قانونی
ادعا نشده است.

خارج از دامنه: هزینه‌گذاری عملیات محصول، اتصال Billing/خرید بسته، اعتبار دوره‌ای/انقضای موجودی،
بدهی/overdraft، refund/reversal، انتقال بین کیف‌ها، تغییر مهلت/افزایش رزرو، تسویه چندمرحله‌ای،
کلید سرویس مستقل، retention خودکار و reconciliation اثر بیرونی. افزودن هرکدام به قرارداد صریح
و migration/test مستقل نیاز دارد؛ entry قدیمی را برای آن ویرایش نکنید.

اعتبار مصرفی، permission فردی ایجاد نمی‌کند؛ نقش‌ها و مجوزهای محصول در خود محصول تعریف و اعمال می‌شوند.


مشاهدهٔ مرکزی staff با مجوزهای صریح Django و عملیات کنترل‌شده: [پنل مدیریت](admin-and-demo.md).
