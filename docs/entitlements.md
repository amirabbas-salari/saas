# Entitlements — حق استفاده سازمان و صندلی اعضا

## قرارداد این مرحله

این اپ مرجع **حق استفاده تجاری** است، نه اثبات پرداخت و نه مجوز پروژه/تسک HiFlow.
مسئولیت آن provisioning کنترل‌شده، محاسبه وضعیت زمانی، تخصیص/آزادسازی صندلی، ابطال فوری
و خواندن وضعیت همان سازمان است. نه قیمت دارد، نه callback درگاه و نه تمدید فرضی.

```text
هویت فعال + عضویت فعال در سازمان + grant فعال قابلیت + صندلی همان کاربر
```

این چهار شرط لازم‌اند؛ محصول مستقل باید permission منابع خودش را هم بررسی کند.
نقش owner/admin، عضویت یا دعوت، صندلی خودکار ایجاد نمی‌کند. سازمان خریدار/دارنده grant است.

## مدل و وضعیت

- FeatureGrant: سازمان، Feature، reference سراسری یکتا، ظرفیت، شروع/پایان و زمان ابطال.
- برای هر `(organization, feature)` فعلاً یک grant وجود دارد. تاریخچه چنددوره‌ای/جایگزینی
  و تغییر ظرفیت API یا service ندارد؛ حتی grant منقضی/باطل‌شده با reference جدید جایگزین نمی‌شود.
- SeatAssignment: grant + کاربر مرکزی؛ tenant فقط از grant مشتق می‌شود. هر کاربر در هر grant
  فقط یک صندلی دارد. FKها با PROTECT از حذف مرجع استفاده‌شده جلوگیری می‌کنند.
- معتبر بودن در لحظه محاسبه می‌شود؛ task شبانه یا cache مجوز نداریم.

| status | قاعده |
| --- | --- |
| revoked | `revoked_at` مقدار دارد؛ بر تمام زمان‌ها مقدم است |
| scheduled | هنوز به `starts_at` نرسیده‌ایم |
| expired | زمان جاری برابر/بزرگ‌تر از `ends_at` است |
| active | باطل نشده و `starts_at <= now < ends_at` |

شروع شامل لحظه مرزی و پایان غیرشامل است؛ همه ورودی‌های زمانی باید datetime آگاه از timezone باشند.
در API، زمان‌ها ISO-8601 و بر اساس تنظیمات فعلی UTC هستند. وضعیت در همان درخواست محاسبه می‌شود.

ظرفیت مصرف‌شده تعداد رکوردهای ذخیره‌شده SeatAssignment است. غیرفعال‌سازی عضویت از service
سازمان، صندلی‌ها را آزاد می‌کند. غیرفعال بودن خود حساب فوراً دسترسی را قطع می‌کند، اما صرفاً
غیرفعال‌سازی حساب با SQL صندلی را حذف نمی‌کند. ابطال/انقضای grant نیز صندلی‌های ذخیره‌شده را
حفظ می‌کند؛ این رکوردها **مجوز استفاده نیستند** و مدیر می‌تواند آن‌ها را آزاد کند.

## APIها — همه در Swagger

پیشوند زیر را `ORG` می‌نامیم:
`/api/v1/organizations/{organization_id}`

| روش | مسیر پس از ORG | مجوز سازمانی | رفتار |
| --- | --- | --- | --- |
| GET | `/grants/` | seats.view | فهرست تمام grantها، حتی scheduled/expired/revoked؛ صفحه‌بندی ۵۰تایی |
| GET | `/grants/{grant_id}/` | seats.view | جزئیات grant، status، seats_used و seats_available |
| GET | `/grants/{grant_id}/seats/` | seats.view | فهرست صندلی‌ها، صفحه‌بندی ۵۰تایی |
| PUT | `/grants/{grant_id}/seats/{user_id}/` | seats.manage | تخصیص صریح؛ بدون بدنه، پاسخ 200 برای بار اول/تکرار معتبر |
| DELETE | `/grants/{grant_id}/seats/{user_id}/` | seats.manage | آزادسازی؛ بدون بدنه/پاسخ، 204 حتی اگر صندلی موجود نباشد |
| GET | `/sections/` | sections.view | آرایه بدون pagination از محصول/قابلیت grantشده و وضعیت خود کاربر |
| GET | `/feature-access/{feature_id}/` | sections.view | snapshot دسترسی تجاری خود کاربر به یک قابلیت |

- نشست و عضویت فعال لازم‌اند؛ staff/superuser یا مجوز مرکزی هیچ bypass برای خواندن/تخصیص
  صندلی در tenant ندارند. تغییرهای HTTP به CSRF نیاز دارند.
- سازمان خارج از عضویت، grant متعلق به سازمان دیگر یا شناسه ناشناخته 404 می‌گیرد؛ عضو دارای
  مجوز ناکافی 403. نبود نشست نیز با SessionAuthentication برابر 403 است.
- فهرست‌ها قرارداد قبلی `{count,next,previous,results}` را حفظ کرده‌اند؛ صفحه نامعتبر 404.
- فهرست grantها همان فیلدهای قبلی را دارد؛ فقط **جزئیات جدید** فیلدهای محاسباتی را اضافه می‌کند.
  reference داخلی در هیچ‌یک از این خروجی‌ها افشا نمی‌شود.
- `seats_used` همه تخصیص‌های ذخیره‌شده را می‌شمارد؛ `seats_available` برای grant غیرactive صفر
  و در حالت active برابر `max(0, seat_limit - seats_used)` است. این عدد مشاهدهٔ لحظه‌ای است،
  نه رزرو ظرفیت؛ تصمیم نهایی تخصیص زیر قفل گرفته می‌شود.
- PUT کاربر هدف فعال و عضو فعال همین سازمان می‌خواهد؛ در غیر این صورت 404. grant غیرفعال
  یا ظرفیت ناکافی 409 با `inactive_entitlement` / `seat_capacity_exceeded` است.
- تکرار PUT پس از انقضا/ابطال دیگر موفق نیست؛ 409 می‌دهد، حتی اگر صندلی قدیمی موجود باشد.
  DELETE در حالت منقضی/باطل هم برای مدیر مجاز کار می‌کند و رویداد تکراری نمی‌سازد.
- تمام پاسخ‌های این اپ، حتی خطاهای مجوز، `no-store` هستند. هیچ fallback مثبت در قطعی DB نداریم.

### بررسی دسترسی خود کاربر

نمونه پاسخ `/feature-access/{feature_id}/`:

```json
{
  "feature_id": "a-valid-feature-uuid",
  "licensed": true,
  "assigned": false,
  "can_access": false,
  "reason": "seat_required"
}
```

`reason` یکی از `unlicensed`, `scheduled`, `expired`, `revoked`, `seat_required`, `allowed`
است. قابلیت موجود بدون grant برابر 200/unlicensed است؛ قابلیت ناشناخته 404. assigned فقط
داشتن رکورد صندلی **خود caller** است و می‌تواند برای grant باطل‌شده true باشد؛ can_access
تنها در حالت licensed و assigned با هم true می‌شود. پارامتر user_id برای جعل کاربر نداریم.

این API مخصوص نشست مرورگر و ناوبری فعلی است، **نه OIDC introspection یا قرارداد سرویس HiFlow**.
نباید نتیجهٔ ذخیره‌شده آن را جای بررسی مجوز فعلی عملیات حساس، WebSocket یا permission منابع گذاشت.
helper داخلی `can_use_feature` نیز هویت فعال را از DB بررسی می‌کند تا شیء User قدیمی پس از
غیرفعال‌سازی حساب دسترسی ندهد؛ خطای DB به معنی عدم ارائه سرویس است، نه اجازه دسترسی.

## مدیریت مرکزی کنترل‌شده

نوشتن grant از HTTP عمومی و Django Admin باز نیست. دو فرمان عملیاتی داریم:

```bash
python manage.py migrate
python manage.py provision_entitlement \
  --operator central-admin \
  --organization "$ORGANIZATION_ID" \
  --feature "$FEATURE_ID" \
  --reference "manual:unique-approval-reference" \
  --seat-limit 5 \
  --starts-at "2026-11-30T00:00:00Z" \
  --ends-at "2026-12-30T00:00:00Z"

python manage.py revoke_entitlement \
  --operator central-admin \
  --organization "$ORGANIZATION_ID" \
  --grant "$GRANT_ID"
```

شناسه‌ها را از خروجی API/عملیات داخلی واقعی بگیرید. زمان‌های مثال صرفاً نمونه‌اند؛ بازه مصوب را
وارد کنید. فرمان ساخت/ابطال هیچ پولی تأیید نمی‌کند، refund نمی‌سازد و داده محصول را حذف نمی‌کند.
فرمان‌ها production هم کار می‌کنند؛ دسترسی shell سرور باید محدود باشد. انتخاب username اپراتور
در shell یک روش ورود امن در برابر صاحب shell نیست.

هر دو عملیات نیازمند کاربر فعال `is_staff=True` با مجوز Django به نام
`entitlements.manage_entitlements` هستند. superuser فعال واجد شرایط است؛ مالک/مدیر سازمان
یا staff بدون این مجوز واجد شرایط نیست. اپراتور برای این عملیات مرکزی نیازی به عضویت tenant ندارد.
مجوز `catalog.manage_catalog` این اختیار را نمی‌دهد و برعکس. demo bootstrap اکنون هر سه
مجوز provisioning سازمان، مدیریت کاتالوگ و مدیریت entitlement را نیاز دارد؛ شکست مجوز همه
داده‌های ساخته‌شده همان اجرای demo را rollback می‌کند.

نقاط ورود service برای اپراتور انسانی:

- `provision_grant_as_operator(actor=..., ...)`
- `revoke_grant_as_operator(actor=..., organization_id=..., grant_id=...)`

`provision_grant` و `revoke_grant` سطح پایین **trusted internal** باقی مانده‌اند تا adapter
داخلی آینده پس از تأیید واقعی billing استفاده کند. این دو را به ورودی کاربر، payment redirect
یا webhook تأییدنشده متصل نکنید. وجود پارامتر actor اختیاری فقط برای audit است، نه مجوزدهی.
مجوز اپراتور در wrapperها و مجوز مدیر صندلی در serviceهای صندلی بررسی می‌شود.

### اعتبارسنجی و replay

- reference باید رشتهٔ غیرخالی حداکثر ۱۶۰ نویسه، بدون فاصله ابتدا/انتها و نویسه کنترلی باشد.
  reference شناسه داخلی idempotency است؛ رمز یا اطلاعات پرداخت حساس را در آن قرار ندهید.
- seat_limit باید **int واقعی، نه bool/float/string** و بین ۱ و ۲۱۴۷۴۸۳۶۴۷ باشد.
- شروع و پایان باید datetime آگاه از timezone با پایان بزرگ‌تر از شروع باشند؛ فرمان برای
  timezone مبهم، UUID خراب یا ورودی نامعتبر با CommandError/exit ناموفق خاتمه می‌یابد.
- feature باید رکورد ذخیره‌شده واقعی باشد و سازمان/قابلیت مرجع باید وجود داشته باشند.
- reference یکسان با تمام ورودی‌های یکسان همان grant را برمی‌گرداند؛ event/audit اضافه نمی‌شود.
- reference یکسان با هر ورودی متفاوت: `reference_conflict` (409 در قرارداد خطای دامنه).
- reference جدید برای همان سازمان/feature موجود: `grant_exists`؛ تمدید/جایگزینی حدس زده نمی‌شود.
- replay پس از ابطال همان رکورد **باطل‌شده** را برمی‌گرداند؛ دسترسی را زنده نمی‌کند.
- بازاجرای revoke زمان اولین ابطال را حفظ می‌کند و رویداد جدید نمی‌سازد. ابطال برگشت‌پذیر نیست.

## تراکنش، رویداد و رقابت

تمام writerهای grant/seat و تغییر عضویت از قفل Organization شروع می‌کنند؛ ظرفیت، تعلیق
عضویت و ابطال در PostgreSQL سریالی می‌شوند. SQLite تضمین قفل سطری ندارد و فقط برای توسعه است.
در PostgreSQL با isolation پیش‌فرض Django (READ COMMITTED):

- provisioning هم‌زمان همان reference در همان tenant یک grant و یک رویداد می‌سازد.
- دو reference متفاوت برای همان tenant/feature باعث یک موفقیت و یک grant_exists می‌شود.
- reference جهانی است؛ رقابت **دو سازمان متفاوت** روی آن در savepoint حل می‌شود و بازنده
  reference_conflict می‌گیرد، نه IntegrityError یا تراکنش خراب. خطای DB نامرتبط پنهان نمی‌شود.
- در رقابت assign با revoke، تخصیص یا قبل از ابطال commit می‌شود یا با inactive_entitlement
  رد می‌شود؛ پس از پایان هر دو، دسترسی به grant باطل‌شده ممکن نیست.

تغییر دامنه، AuditEntry و OutboxEvent در یک تراکنش‌اند. actor اپراتور مرکزی در audit ثبت
می‌شود؛ فراخوان trusted بدون actor همچنان actor تهی دارد. رویداد provisioning علاوه بر
شناسه هدف، feature_id، seat_limit و زمان‌ها دارد؛ reference یا اطلاعات حساس منتشر نمی‌شود.
این افزودن فیلدها additive است؛ شکل envelope/version قرارداد موجود تغییر نکرده است.
شکست outbox تغییر grant/seat و audit را هم rollback می‌کند. تحویل خارجی outbox همچنان
at-least-once است و broker واقعی در این مرحله اضافه نشده است.

## اتصال Billing دستی

Billing اکنون بعد از تأیید دستی اپراتور معتبر، grantهای پلن خریداری‌شده را اتمیک می‌سازد.
تمدید همان پلن فقط برای grantهای متعلق به subscription از adapter داخلی extend_billing_grant
انجام می‌شود؛ ظرفیت و feature تغییر نمی‌کنند و revoked زنده نمی‌شود. service provisioning
دستی قبلی همچنان replacement را رد می‌کند. [قرارداد کامل Billing](billing.md) را ببینید.

## خارج از دامنه / ادامه

تمدید، افزایش/کاهش ظرفیت، چند grant هم‌زمان برای یک feature، grace period، refund،
downgrade، انتقال صندلی بین قابلیت‌ها، رزرو قبل از دعوت، حذف داده و اتصال واقعی HiFlow
سیاست جدا می‌خواهند. این مرحله چرخه مالی ساختگی یا API دورزدن پرداخت اضافه نمی‌کند.

تست‌های این مرحله در `tests/test_entitlement_lifecycle.py` و
`tests/test_entitlement_concurrency.py` و تست‌های قبلی در `tests/test_entitlements.py` و
`tests/test_concurrency.py` هستند؛ اعتبارسنجی/پوشش Swagger نیز با کل مجموعه اجرا می‌شود.
