# Billing — پلن محصول، سفارش و پرداخت دستی ریالی

> **تکمیل قرارداد مالی:** [تأیید دوطرفهٔ مرکز / HiFlow](delegated-payment-verification.md).
> scope جدید `billing.verify_payment` و grant صریح ادمین مالی لازم‌اند؛ `billing.write`
> مجوز تأیید واریز نیست. این قرارداد، محدودیت‌های تاریخیِ تأیید فقط از مرکز را جایگزین می‌کند.


> نسخهٔ اتصال فعلی: [راهنمای نهایی HiFlow با پرداخت دستی و provisioning](hiflow-connection-runbook.md).
> بخش‌های تاریخی این سند دربارهٔ نبود provisioning، رسید یا adapter با این راهنما تکمیل می‌شوند.

## تصمیم‌های تأییدشده و مرز این نسخه

انتخاب کاربر: پرداخت دستی، ایران/ریال، پلن محصول شامل چند قابلیت و تمدید ماهانه دستی.
خریدار سازمان است. هیچ برداشت خودکار، درگاه یا callback پرداخت نداریم. فقط اپراتور مالی
مجاز پس از **بررسی مستقل واریز در بانک** پرداخت را تأیید می‌کند؛ فرمان، صحت بانک را به‌صورت
خودکار کشف نمی‌کند. این قرارداد را به webhook/redirect تأییدنشده وصل نکنید.

قاعده اجرایی این مرحله: فقط owner فعال سازمان حق سفارش/مشاهده مالی دارد. admin، staff،
superuser یا نقش مدیریتی پلتفرم هیچ bypass tenant ندارند. هر قابلیت پلن ظرفیت یکسان مصوب پلن را
دارد؛ تعداد صندلی ورودی مشتری نیست. مبلغ int مثبت **IRR** است، نه تومان/float. مبلغ پلن قیمت
نهایی مصوب اپراتور است؛ هیچ مالیات حدسی، tax exemption، کد تخفیف یا صورتحساب قانونی ساخته
نشده است. قبل از فروش واقعی، قیمت نهایی و الزامات مالیاتی/صورتحساب باید توسط مسئول مالی تأیید شود.

«ماه» در این قرارداد **یک ماه تقویم میلادی در UTC** است، نه ۳۰ روز، ماه شمسی یا زمان محلی
مرورگر. روز پایان در ماه کوتاه‌تر clamp می‌شود: ۳۱ ژانویه→۲۸/۲۹ فوریه؛ تمدید بعدی از همان
روز clamped محاسبه می‌شود. اگر چرخه شمسی یا روز anchor ثابت لازم است، قبل از سفارش واقعی
قرارداد و تست باید تغییر کند؛ این رفتار صریح در Swagger نیز آمده است.

## مدل‌ها و ایمنی نوشتن

- **Offer**: نسخهٔ immutable پلن با code یکتا، محصول، قیمت ریالی، ظرفیت و مجموعه Featureها.
  همه Featureها باید متعلق به همان محصول باشند. برای تغییر قیمت/ظرفیت/ترکیب، code نسخه جدید
  منتشر کنید؛ ویرایش درجا در service/API نداریم. نسخه جدید به معنی مهاجرت خودکار مشترک قبلی نیست.
- **OfferFeature**: پیوند یکتای قابلیت پلن؛ حذف به‌صورت cascade نیست.
- **OfferPublication**: اپراتور و تاریخچهٔ انتشار/تغییر availability سراسری؛ audit tenant جعل نمی‌شود.
- **Order**: snapshot مبلغ و اشاره به نسخه ثابت پلن، سازنده، کلید idempotency مختص سازمان،
  وضعیت pending/paid/cancelled و در صورت تأیید، دورهٔ دقیق خریداری‌شده.
- **ManualPayment**: یک پرداخت برای هر سفارش، reference تسویه globally unique، مبلغ، اپراتور
  تأییدکننده و زمان. reference در Audit/Outbox، API عادی یا خروجی فرمان نیست؛
  فقط API مالی جدید با scope `billing.verify_payment` آن را برای تطبیق دو سامانه برمی‌گرداند.
- **Subscription**: یک اشتراک برای هر organization/product با نسخه پلن ثابت و پایان پرداخت‌شده.
- **SubscriptionGrant**: نگاشت grantهای متعلق به همین subscription؛ grant قبلی دستی adopt نمی‌شود.

مدل‌ها در admin فقط‌خواندنی‌اند و API مالی write آزاد ندارد. تغییرات اپراتوری از فرم‌های کنترل‌شدهٔ [پنل مدیریت](admin-and-demo.md) به سرویس دامنه می‌روند. FKهای مالی PROTECT هستند؛
constraints یکتایی، مبلغ/ظرفیت مثبت، دورهٔ معتبر و سازگاری فیلدهای وضعیت سفارش در DB هستند.
این‌ها تضمین ضد‌دستکاری در برابر raw SQL یا صاحب shell نیستند؛ تغییر دامنه فقط از service مجاز است.
روابط چندجدولی، immutable بودن نسخه و تطبیق مبلغ در service کنترل می‌شوند.

## چرخه سفارش و تأیید

1. مالک پلن available را انتخاب و offer_id + UUID کلید idempotency خودش را ارسال می‌کند.
2. سرور مبلغ و وضعیت pending را تعیین می‌کند. ساخت سفارش **grant، subscription یا صندلی نمی‌سازد**.
3. اپراتور مالی خارج از برنامه مبلغ/واحد/واریز را بررسی و reference غیرحساس یکتای تسویه را ثبت می‌کند.
4. تأیید با مبلغ دقیق سفارش و currency=IRR، زیر قفل Organization انجام می‌شود. پرداخت، اشتراک،
   **همه** grantهای پلن، وضعیت سفارش، Audit و Outbox در همان تراکنش ساخته/تمدید می‌شوند.
5. اولین دوره از لحظه تأیید آغاز می‌شود؛ نه زمان ایجاد سفارش یا ادعای مشتری.
6. تمدید زودهنگام از پایان دورهٔ قبلی است. تمدید پس از انقضا از زمان تأیید جدید شروع می‌شود؛
   فاصلهٔ بدون پرداخت retroactive معتبر نمی‌شود. پایان هر دوره exclusive است.
7. در پایان دوره، entitlement خودکار با محاسبه زمان غیرمعتبر است؛ هیچ دادهٔ محصول حذف نمی‌شود.

وضعیت سفارش‌ها:

```text
pending ── تأیید اپراتور ──> paid
pending ── لغو توسط مالک ──> cancelled
```

paid قابل لغو از API نیست؛ cancelled قابل تأیید نیست. لغو سفارش pending اشتراک فعال موجود را
قطع نمی‌کند. پرداخت دستی بدون برداشت خودکار است: عدم تمدید همان پایان دسترسی است و عملیات
«لغو subscription با refund» نداریم.

- همان key+offer همان سفارش را برمی‌گرداند، حتی اگر paid/cancelled شده یا پلن دیگر available
  نباشد؛ برای خرید بعدی کلید جدید بفرستید. همان key با offer متفاوت 409 است.
- replay تأیید همان سفارش/همان reference/مبلغ/IRR، no-op واقعی است و ماه اضافه نمی‌سازد.
  reference دیگر برای سفارش پرداخت‌شده، یا استفاده reference یکسان برای سفارش دیگر، 409 است.
- کل reference باید trimشده، ۱–۱۶۰ نویسه و بدون کنترل‌کاراکتر باشد؛ شماره کارت/حساب، رمز یا
  داده حساس را در آن ننویسید. plaintext reference در DB مالی ذخیره می‌شود؛ دسترسی و رمزنگاری
  و retention آن باید در استقرار کنترل شوند.
- سفارش pending فعلاً **انقضای خودکار ندارد**؛ قیمت/نسخه آن تا لغو معتبر می‌ماند. غیرفعال‌کردن
  پلن فقط سفارش **جدید** را می‌بندد و به معنی لغو سفارش قبلی یا revoke subscription نیست.
  اگر quote با اعتبار محدود لازم است، این قرارداد باید پیش از فروش تغییر کند.
- دو سفارش مستقل و پرداخت‌شده یعنی دو ماه متوالی؛ اگر اپراتور یک واریز را اشتباهاً با دو
  reference متفاوت وارد کند سیستم از روی بانک نمی‌تواند جعل اداری را کشف کند. کنترل تطبیق
  بانکی و مجوز حداقلی ضروری است؛ approval دو نفره در این مرحله ساخته نشده است.

## Entitlements و تمدید

پلن پرداخت‌شده از service معتبر Entitlements استفاده می‌کند؛ نه endpoint عمومی mint grant.
خرید/تمدید فقط حق استفادهٔ تجاری سازمان را تغییر می‌دهد، نه تعریف قابلیت یا کاربران مجاز آن را.
در تمدید همان پلن، ظرفیت/Feature/شناسه grant ثابت‌اند. اعمال ظرفیت و کاربران/نقش‌ها/permissionها
فقط در محصول است؛ داده‌های seat قدیمی صرفاً تاریخچه‌اند و مرجع authorization نیستند.
هر تغییر grant، desired sync revision را در همان تراکنش افزایش می‌دهد؛ تأیید پرداخت یا
publish پیام معادل اعمال در HiFlow نیست. [قرارداد](commercial-boundary.md).

اگر grant باطل شده، ظرفیت/پایان آن خارج از قرارداد اشتراک تغییر کرده یا نگاشت ناقص باشد،
تمدید با subscription_conflict متوقف می‌شود؛ revoke عمداً با پرداخت جدید خنثی نمی‌شود.
حق استفادهٔ دستی موجود برای Featureهای پلن با entitlement_conflict رد می‌شود، حتی منقضی/باطل؛
انتقال داده یا adopt خودکار انجام نمی‌دهیم. تغییر پلن همان محصول با plan_change_unsupported رد
می‌شود، حتی پس از انقضا؛ فرایند migration پلن به سیاست جدا نیاز دارد.

`extend_billing_grant` یک adapter داخلیِ محدود برای grantهای اشتراک تحت قفل سازمان است؛ API
اپراتور/کاربر برای تمدید دلخواه grant نیست. سرویس provisioning عمومی قبلی همچنان grant_exists
می‌دهد؛ فقط مسیر Billing مجاز و تست‌شده تمدید هم‌ظرفیت را اعمال می‌کند. دورهٔ خریدهای قبلی
در Order حفظ می‌شود، حتی وقتی starts_at grant پس از فاصلهٔ انقضا به شروع جدید منتقل شود.

## API و Swagger

پیشوند: `/api/v1/organizations/{organization_id}/billing`

| روش | مسیر پس از پیشوند | قرارداد |
| --- | --- | --- |
| GET | `/plans/` | پلن‌های available، صفحه‌بندی ۵۰تایی، IRR و calendar_month_utc |
| GET | `/orders/` | سفارش‌های همین سازمان، آخرین اول، صفحه‌بندی ۵۰تایی |
| POST | `/orders/` | فقط offer_id و idempotency_key؛ 201 در ساخت و replay |
| GET | `/orders/{order_id}/` | جزئیات همان tenant، مبلغ/پلن ثابت و دورهٔ پرداخت‌شده |
| POST | `/orders/{order_id}/cancel/` | بدون بدنه، لغو idempotent pending، 200 با سفارش |
| GET | `/subscriptions/` | اشتراک‌های همین سازمان و status محاسباتی active/expired/revoked |

همگی owner فعال و session می‌خواهند؛ تغییرها CSRF. پاسخ‌ها و خطاها no-store هستند. نبود نشست
403، عضو غیرمالک 403، نبود عضویت/سازمان یا order بیرون tenant 404. اطلاعات reference و
اپراتور پرداخت از هیچ serializer عمومی برنمی‌گردد. سرور فیلد مبلغ/status/period ورودی مشتری
را رد می‌کند؛ endpoint عمومی تأیید موفقیت پرداخت یا webhook وجود ندارد.

```json
{
  "offer_id": "a-real-offer-uuid",
  "idempotency_key": "a-new-client-generated-uuid"
}
```

نمونه فوق جایگزین متنی است؛ UUID واقعی بدهید. جزئیات request/response، خطاها و مجوزها در
Swagger `/api/docs` ثبت‌اند. این مرحله ۵ مسیر و ۶ عملیات اضافه می‌کند؛ کل **۳۶ مسیر /
۴۱ عملیات HTTP** با guard پوشش URLها بررسی می‌شوند. استعلام وضعیت سفارش فقط DB داخلی را
می‌خواند و استعلام آنلاین بانکی یا سند مالیاتی نیست.

خطاهای دامنه مهم:
`invalid_billing_input` (400)، `offer_conflict`، `idempotency_conflict`،
`entitlement_conflict`، `plan_change_unsupported`، `subscription_conflict`،
`payment_mismatch`، `payment_conflict`، `payment_reference_used`، `order_cancelled`،
`order_already_paid` (409). خطاهای serializer همچنان ساختار field-keyed DRF دارند.

## عملیات مرکزی

کاربر فعال staff با مجوز Django `billing.manage_billing` لازم است؛ نقش tenant این اختیار را
نمی‌دهد و اپراتور مالی برای فرمان مرکزی به عضویت tenant نیاز ندارد. shell خودش مورداعتماد
است؛ --operator احراز هویت در مقابل صاحب shell نیست. فعلاً مدیریت مرکزی فقط فرمان است، نه
صفحه ادمین یا API خطرناک. رمز یا اطلاعات بانکی واقعی را در chat/فایل مخزن قرار ندهید.

```bash
python manage.py migrate
python manage.py publish_billing_plan \
  --operator central-admin --product "$PRODUCT_ID" \
  --code hiflow-monthly-v1 --name "HiFlow Monthly" \
  --amount-irr 1200000 --seat-limit 5 \
  --feature "$PROJECTS_FEATURE_ID" --feature "$REPORTS_FEATURE_ID"

python manage.py set_billing_plan_availability \
  --operator central-admin --plan "$PLAN_ID" --available false

# فقط بعد از بررسی مستقل بانک؛ reference با prompt بدون echo پرسیده می‌شود:
python manage.py confirm_manual_payment \
  --operator central-admin --organization "$ORGANIZATION_ID" \
  --order "$ORDER_ID" --amount-irr 1200000 --currency IRR
```

مبلغ مثال قیمت واقعی محصول نیست؛ مقادیر مصوب خود را استفاده کنید. خروجی فرمان reference
را چاپ نمی‌کند و error فقط نام کلاس را نشان می‌دهد؛ reference در argument یا shell history
قرار نمی‌گیرد. از حساب دارای حداقل مجوز و بررسی داخلی کد خطای دامنه برای troubleshooting
استفاده کنید، نه لاگ‌کردن ورودی‌های مالی. publication یکسان idempotent است؛ تغییر terms با code
قبلی رد می‌شود. فعال‌سازی مجدد availability صریح و دارای تاریخچه است، نه اثر replay انتشار.

## تراکنش، رقابت و رویداد

ترتیب قفل همه عملیات مالی tenant: Organization سپس منابع خودش. unique globally روی
settlement_reference در DB و savepoint باعث می‌شود رقابت دو سازمان برای یک تسویه، یک موفقیت
و یک payment_reference_used ایجاد کند، نه فعال‌سازی دوباره. در رقابت cancel/confirm فقط یکی
از انتقال‌های terminal انجام می‌شود. confirm تکراری یک ماه و دو confirm مستقل دو ماه بدون
lost update می‌سازند. SQLite فقط smoke/development است؛ صحت رقابت با PostgreSQL آزموده می‌شود.

رویدادهای جدید: `billing.order_created`، `billing.order_cancelled`، `billing.payment_confirmed`
و `entitlement.extended`. payload Billing فقط target_id است؛ مبلغ/reference/اطلاعات بانکی
منتشر نمی‌شود. entitlement.extended بازهٔ جدید را شامل می‌شود. actor اپراتور در Audit ثبت
می‌شود. نسخهٔ افزایشی tenant بعد از فراخوان nested provisioning از DB تازه می‌شود تا رویداد
پرداخت با رویداد grant شماره یکسان نگیرد. هر action جدید به allowlist Audit و validation
پیام v1 اضافه شده است؛ subscriberهای قدیمی باید قبل از استفاده Billing ارتقا یابند، وگرنه
unknown action را مطابق سیاست fail-closed به قرنطینه می‌فرستند.

RabbitMQ واقعی همچنان در محیط محلی مرحله Integrations اجرا نشده؛ تست‌های آن برای CI موجودند.
ایمنی مالیِ DB و outbox زیر PostgreSQL مستقل از موفقیت تحویل broker آزموده شده است. وقتی
broker قطع است ثبت سفارش/پرداخت در DB ممکن است و رویداد در Outbox منتظر می‌ماند؛ مصرف‌کننده
محصول نباید موفقیت تحویل فوری را فرض کند.

## تست و محدودیت‌های باقی‌مانده

```bash
pytest tests/test_billing.py tests/test_billing_concurrency.py tests/test_openapi.py -q
python manage.py spectacular --validate --fail-on-warn --file /tmp/openapi.yaml
```

تست‌ها شامل مالک/tenant/اپراتور، ورودی مخرب مبلغ/status، تطبیق ریال، idempotency، پرداخت
دوباره، دورهٔ ماه کوتاه/کبیسه، تمدید زود/دیر، عدم adopt/revive، rollback چندقابلیتی، قیدهای DB،
CSRF و رقابت reference/confirm/cancel/order روی PostgreSQL واقعی هستند.

خارج از دامنه: درگاه/وبهوک، subscription خودکار، refund/reversal، invoice قانونی، محاسبه مالیات،
چندارزی، prorating، تغییر ظرفیت/پلن، انقضای quote، جریمه/مهلت، پرداخت جزئی/مازاد، audit ضد‌دستکاری،
reconciliation بانکی خودکار و migration دادهٔ دستی قبلی. قبل از production باید مسئول مالی
قیمت نهایی/مالیات، کنترل تأیید دستی، retention مالی و رسیدگی به اشتباه/refund بیرون از این
workflow را تصویب کند. این تحویل ادعای محصول حسابداری یا آمادگی مالی production ندارد.

ظرفیت در API خواندن offer با `licensed_user_limit` است؛ `seat_limit` و `--seat-limit` فقط نام‌های داخلی/ابزار موجودند.

## تأکید بر اختیار خرید

خرید قابلیت‌های پلن فقط توسط owner فعال همان سازمان مجاز است. admin، product_manager،
staff یا داشتن همهٔ overrideهای پلتفرم، مجوز ثبت سفارش نمی‌دهد؛ بررسی هم در API و هم service
است. کاربری که از لینک دعوت ثبت‌نام می‌کند member است و حق خرید ندارد، مگر بعداً با فرایند
مجاز مالک شود. اپراتور مالی پرداخت سفارش موجود را تأیید می‌کند و از این طریق خریدار tenant نمی‌شود.


مشاهدهٔ مرکزی staff با مجوزهای صریح Django و عملیات کنترل‌شده: [پنل مدیریت](admin-and-demo.md).
