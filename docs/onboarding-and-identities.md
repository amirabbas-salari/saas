# ثبت‌نام آزاد، سازمان شخصیِ کاربر و نگاشت زیرسرویس‌ها

> نسخهٔ اتصال فعلی: [راهنمای نهایی HiFlow با پرداخت دستی و provisioning](hiflow-connection-runbook.md).
> بخش‌های تاریخی این سند دربارهٔ نبود provisioning، رسید یا adapter با این راهنما تکمیل می‌شوند.

> به‌روزرسانی: [مرحلهٔ اول اتصال سرویس](service-integration.md) پیاده شده است:
> احراز هویت opaque backend، allowlist سازمان/محصول و API خواندن mapping/export/ack.
> اشاره‌های تاریخی به نبود adapter مرکزی با این سند تکمیل می‌شوند؛ خود HiFlow، SSO،
> provisioning، پرداخت آنلاین و reconciliation خودکار هنوز پیاده نشده‌اند.

## تغییر تصمیم محصول

طبق درخواست جدید، محدودیت قبلی «ساخت حساب/سازمان فقط توسط اپراتور» برداشته شد.
ثبت‌نام نام کاربری/رمز با فعال‌سازی فوری است؛ تأیید ایمیل/شمارهٔ عمومی، OIDC و حساب واقعی HiFlow
جزء ثبت‌نام آزاد نیستند. دعوت ایمیلی مسیر اختصاصی اثبات مقصد دارد؛ [قرارداد](invitation-onboarding.md). دعوت توسط مدیر همچنان مسیر پیوستن به **سازمان دیگران** است.
کاربر می‌تواند بدون دعوت، سازمان خودش را ایجاد کند و مالک آن شود. این «اشتراک شخصی» نیست؛
همچنان سازمان خریدار است و عضویت‌ها و سفارش‌ها سازمانی هستند؛ کاربران مجاز و permissionهای محصول در خود محصول‌اند.

## گردش کار HTTP

1. برای login و ثبت‌نام عمومی دریافت CSRF اولیه لازم نیست؛ endpoint دریافت CSRF برای سایر callerها باقی است.
2. `POST /api/v1/accounts/register/` با JSON:

   ```json
   {
     "username": "new-user",
     "password": "a-strong-password",
     "password_confirm": "a-strong-password"
   }
   ```

   CSRF لازم نیست، حتی با نشست موجود. فقط همین سه فیلد پذیرفته می‌شوند؛ is_staff، role،
   is_active، email و شناسه دلخواه رد می‌شوند. پاسخ 201 فقط اطلاعات عمومی User است.
   حساب عادی فعال ساخته می‌شود، password با Django hash می‌شود و validatorهای رمز فعال‌اند.
   ثبت‌نام نشست ایجاد نمی‌کند: کاربر باید با login وارد شود. این تصمیم از نوشتن نشست نیمه‌کاره
   همراه تراکنش ثبت‌نام جلوگیری و رفتار مرحله ورود را صریح نگه می‌دارد.
3. `POST /api/v1/accounts/login/` با username/password و بدون CSRF؛ برای عملیات بعدی CSRF جدید برگشتی بعد از login را استفاده کنید.
4. `POST /api/v1/organizations/` با نشست و CSRF:

   ```json
   {
     "name": "سازمان من",
     "idempotency_key": "550e8400-e29b-41d4-a716-446655440000"
   }
   ```

   نمونه key صرفاً نمونه است؛ برای عملیات جدید UUID تولید و برای retry همان را حفظ کنید.
   مالک همیشه caller است؛ owner_id/user_id/role پذیرفته نمی‌شوند. سازمان، عضویت owner،
   receipt تکرار و Audit/Outbox یک تراکنش‌اند. 201 در ساخت و replay موفق.
   نام پس از trim باید ۱–۱۶۰ نویسه معتبر باشد. همان key برای یک کاربر با نام یکسان همان
   سازمان را می‌دهد؛ نام دیگر 409 organization_key_conflict. key میان کاربران مستقل است.
   replay عضویت حذف/غیرفعال‌شده را برنمی‌گرداند و نقش قبلی را احیا نمی‌کند؛ عضویت فعال لازم است.
5. `GET /api/v1/organizations/{org}/billing/plans/` برای انتخاب پلن.
6. `POST /api/v1/organizations/{org}/billing/orders/` با offer_id و UUID idempotency_key مستقل.
7. پرداخت هنوز **دستی ریالی** است؛ فقط اپراتور مالی پس از تأیید مستقل بانک، با فرمان
   confirm_manual_payment آن را تأیید می‌کند. سفارش تا قبل از آن entitlement نمی‌سازد.

ثبت‌نام/ایجاد سازمان/خرید خودکار حساب زیرسرویس یا seat نمی‌سازند؛ اشتراک و مجوز منبع همچنان
از هویت جدا هستند. فعال‌شدن اشتراک به معنی اتصال واقعی HiFlow نیست. محدودیت فعلی تعداد
سازمان مادام‌العمر تعیین نشده؛ محدودیت تلاش برای جلوگیری از flood است، نه پلن قیمت‌گذاری.

## خطاها و محدودیت سوءاستفاده

- نام کاربری با NFKC خود Django normalize می‌شود و از قواعد فیلد username پیروی می‌کند؛
  ورود همچنان case-sensitive است. email شناسهٔ ورود نیست و ذخیره/تأیید نمی‌شود.
- ورودی/رمز نامعتبر 400 invalid_registration؛ نام کاربری موجود 409 username_unavailable.
  username شناسه عمومی است و این پاسخ وجود آن را آشکار می‌کند؛ ادعای anti-enumeration نداریم.
  پاسخ اعتبارسنجی رمز عمومی است و رمز/جزئیات حساس در پاسخ برنمی‌گردد.
- محدودیت DB مشترک workerها: ثبت‌نام ۱۰ تلاش در ساعت به ازای REMOTE_ADDR؛ ساخت سازمان
  ۲۰ تلاش در ساعت به ازای user. تنظیمات ACCOUNTS_REGISTRATION_IP_LIMIT،
  ACCOUNTS_ORGANIZATION_USER_LIMIT و ACCOUNTS_ONBOARDING_WINDOW_SECONDS هستند.
  درخواست نامعتبر و replay هم بودجه مصرف می‌کنند؛ 429 همراه Retry-After.
- شمارش تلاش در تراکنش مستقل پیش از validation است؛ شکست عملیات تجاری budget را پاک نمی‌کند.
  این تضمین در endpointهای non_atomic_requests برقرار است، نه در caller دلخواه که خودش
  charge_attempt را زیر تراکنش والد اجرا کند.
- X-Forwarded-For دلخواه اعتماد نمی‌شود. تنظیم REMOTE_ADDR صحیح در reverse proxy و rate limit
  لبه ضروری است. کاربران پشت NAT بودجه مشترک دارند. این کنترل CAPTCHA، مقابله کامل با botnet
  یا تضمین DDoS نیست. پاک‌سازی bucketها از ابزار موجود purge_login_buckets انجام می‌شود؛
  retention را با پنجره onboarding هماهنگ کنید. مقادیر کمِ retention محدودیت را زود پاک می‌کنند.
- ثبت‌نام و security event اتمیک‌اند. حساب جدید هیچ مجوز staff، عضویت یا subscription ضمنی ندارد.
  endpointها no-store هستند؛ به‌جز login/register عمومی، mutationها CSRF دارند؛ هیچ JWT صادر نمی‌شود.

## نگاشت شناسه‌ها

دو مدل مستقل در Integrations اضافه شده‌اند:

| مدل | نگاشت |
| --- | --- |
| UserServiceIdentity | User UUID مرکزی ↔ external_id کاربر در یک Product |
| OrganizationServiceIdentity | Organization UUID مرکزی ↔ external_id سازمان/tenant در یک Product |

برای هر محصول، هر کاربر مرکزی حداکثر یک حساب محلی و هر سازمان مرکزی حداکثر یک tenant محلی
دارد. external_id نیز در همان product و همان نوع entity یکتاست؛ کاربر و سازمان namespace
جدا دارند. برای دو محصول متفاوت، external_id یکسان مجاز است. شناسه‌ها case-sensitive،
opaque و ۱–۱۶۰ ASCII از حروف/عدد و `-_.:` هستند؛ ایمیل، URL یا secret قابل قبول نیست.

این قرارداد فرض می‌کند زیرسرویس نیز **هویت سراسری کاربر** دارد، نه حساب کاربری متفاوت برای
هر tenant. عضویت User در tenant از Membership و مجوزهای محصول می‌آید. اگر یک محصول چند
deployment مستقل یا user tenant-local دارد، باید namespace/instance را صریح به مدل و تمام
uniqueها اضافه کنیم؛ این تفاوت با حدس‌زدن یا چسباندن ایمیل رفع نمی‌شود.

مثال مفهومی: پلتفرم UUID مرکزی کاربر را دارد و mapping محصول hiflow مقدار external_id واقعی
را نگه می‌دارد. در HiFlow آینده فیلد platform_user_id باید همان UUID مرکزی و unique باشد؛
برای organization هم platform_organization_id لازم است. **فقط نیمه مرکزی اکنون ساخته شده**؛
درخواست و پاسخ HiFlow، ایجاد حساب و uniqueness آن سمت بدون کد HiFlow تأیید نشده است.

ثبت binding صرفاً گزارش اپراتور مورداعتماد است؛ شبکه برای تأیید وجود remote account فراخوانی
نمی‌شود. نه status ساختگی synchronized داریم، نه شناسه تولیدی به نام HiFlow. identity link
مدرک احراز هویت، حق استفاده، فعال‌بودن حساب خارجی یا مجوز دیدن پروژه نیست.

### ثبت امن و مدیریت

binding فقط با actor فعال staff دارای `integrations.manage_service_identities` مجاز است؛
مالک سازمان حق claim شناسهٔ محلی کاربر دیگر را ندارد. این مرحله هیچ write API یا کلید سرویس
برای آن ندارد. قبل از فرمان، اپراتور باید مالکیت و تطابق واقعی را مستقلاً بررسی کند:

```bash
python manage.py bind_service_identity \
  --operator central-admin --kind user --central-id "$PLATFORM_USER_ID" \
  --product "$HIFLOW_PRODUCT_ID" --external-id "$REAL_HIFLOW_USER_ID"

python manage.py bind_service_identity \
  --operator central-admin --kind organization --central-id "$PLATFORM_ORG_ID" \
  --product "$HIFLOW_PRODUCT_ID" --external-id "$REAL_HIFLOW_ORG_ID"
```

--operator برای کنترل مجوز و ثبت provenance است، نه احراز هویت در برابر صاحب shell.
کاربر مرکزی باید فعال باشد. exact replay همان mapping است؛ تعویض remote ID یا اتصال remote
ID موجود به شخص/سازمان دیگر با 409 service_identity_conflict رد می‌شود. در رقابت، unique DB
از دزدیده‌شدن mapping جلوگیری می‌کند. actor و زمان binding ذخیره و FKها PROTECT می‌شوند.
مدل‌ها در admin ثبت نشده‌اند. rebind/unlink/merge/recycle عمدی نداریم؛ اصلاح باید با فرایند
مجاز، تاریخچه، بررسی مالکیت و ابطال نشست محصول در مرحله جدا انجام شود، نه ویرایش raw SQL.

binding کاربر رویداد security از نوع service_linked می‌سازد؛ سازمان ندارد که Audit tenant جعلی
برای آن ثبت شود. binding سازمان action service_identity.organization_bound را با target_id
mapping و metadata خالی در Audit/Outbox ثبت می‌کند. شناسه خارجی در broker کپی نمی‌شود.
شکست history، binding را هم rollback می‌کند؛ replay history تکراری نمی‌سازد.

### APIهای خواندن

| روش | مسیر | دسترسی |
| --- | --- | --- |
| GET | `/api/v1/accounts/service-identities/` | فقط mapping خود کاربر؛ بدون نیاز به عضویت سازمان |
| GET | `/api/v1/organizations/{org}/service-identities/` | فقط owner فعال همان سازمان؛ بدون staff bypass |

خروجی صفحه‌بندی ۵۰تایی و no-store است. user response شامل platform_user_id و service_user_id
و product_id است؛ org response مشابه با platform_organization_id و service_organization_id.
شناسه اپراتور binding منتشر نمی‌شود. این‌ها لیست است، نه endpoint عمومی reverse lookup افراد.
اپراتور/adapter مجاز در داخل سرور می‌تواند با product + external_id از unique mapping مرکزی
استفاده کند؛ مرورگر برای یافتن حساب دیگران endpoint ندارد.

## تست و استقرار

```bash
python manage.py migrate
pytest tests/test_onboarding.py tests/test_onboarding_concurrency.py tests/test_openapi.py -q
```

migrationهای افزایشی: SecurityEvent choices، receipt ساخت سازمان و جدول‌های mapping؛ به حساب
یا سازمان قبلی mapping ساختگی/عضویت تازه داده نمی‌شود. فرمان provision_organization قبلی
برای عملیات مرکزی باقی است و حفاظت مجوز آن حذف نشده است. subscriberها پیش از دریافت action
جدید service_identity.organization_bound باید allowlist ارتقایافته داشته باشند.

Swagger تمام تغییرها را شامل می‌شود: **۴۷ مسیر / ۵۴ عملیات HTTP**؛ register، دو GET mapping و
POST روی organizations اضافه شده‌اند. تست‌ها CSRF واقعی، field injection، رمز، rollback،
محدودیت تلاش، idempotency، flow کامل خرید دستی و رقابت PostgreSQL را پوشش می‌دهند.

برای HiFlow واقعی مرحله بعد به authenticated service adapter، قرارداد provisioning دوطرفه،
idempotency و retry، snapshot/reconciliation، تصمیم حذف/تعلیق و SSO نیاز داریم. انتقال mapping
با ایمیل/نام مشابه، ذخیره شناسه دلخواه کاربر یا فراخوان شبکه زیر قفل انجام نمی‌دهیم.

نگاشت feature و desired-state تجاری سازمان اکنون در [مرز تجاری](commercial-boundary.md) تعریف شده؛ نگاشت کاربر مبنای تخصیص permission در پلتفرم نیست.

## فرد دعوت‌شده بدون حساب

مسیر معمول register دست‌نخورده است. برای پیوستن مستقیم هنگام ساخت حساب،
`POST /api/v1/invitations/register/` را با token، username، password، password_confirm
و CSRF فراخوانی کنید. ثبت user عادی، membership=member، مصرف token و تاریخچه یک تراکنش‌اند؛
هیچ سازمان شخصی اضافی ساخته نمی‌شود و ورود خودکار نیست. با login بعدی سازمان در فهرست حساب
قابل مشاهده است. حساب مقصد موجود باید از login + accept استفاده کند، نه ساخت هویت تکراری.
لینک دستی و ایمیلی هر دو صفحهٔ `/join/` دارند؛ SMTP/worker و تفاوت اعتماد به لینک در
[راهنمای دعوت](invitation-onboarding.md) توضیح داده شده است.
