# عضویت دعوت‌محور، سکشن‌های محصول و دسترسی پلتفرم

## تصمیم تأییدشده

- هر شخص یک User مرکزی دارد و می‌تواند عضو چند سازمان باشد.
- ورود عضو عادی به سازمان **فقط با پذیرش دعوت** است؛ ثبت‌نام و ساخت سازمان خود کاربر آزاد است.
- مجوزهای پلتفرم از نقش آماده و allow/denyهای جزئی **روی همان Membership** محاسبه می‌شوند.
- HiFlow یک Product مشترک در کاتالوگ است، نه واحد سازمانی؛ حق استفاده هر سازمان از قابلیت‌های آن
  در FeatureGrant نگهداری می‌شود؛ تخصیص کاربر و permissionها فقط در محصول است.
- مجوز مدیریت پلتفرم، حق استفاده تجاری و permission منابع محصول سه لایه متفاوت‌اند.

```text
User
 ├── Membership در سازمان A: owner
 │    ├── مجوزهای مدیریتی پلتفرم در A
 │    └── خرید سازمان A مستقل از مجوز کاربران HiFlow است
 └── Membership در سازمان B: member + مجوزهای جزئی B
      └── مستقل از مالک بودن شخص در A
```

ForeignKey سازمان مستقیم به User اضافه نشده است؛ این کار چندسازمانی را از بین می‌برد.
`MembershipPermission` فقط به Membership وصل است تا tenant متناقض دومی نداشته باشد.
از Django Groups یا `is_staff` برای مجوز سازمانی استفاده نمی‌کنیم.

## حساب بدون عضویت

وجود هویت بدون عضویت فعال برای bootstrap حساب و پذیرش دعوت لازم است، اما این حالت
**مجوز استفاده از کسب‌وکار نیست**. کاربر می‌تواند وارد حساب شود، پروفایل/رمز/نشست خود را مدیریت
کند، سازمان خودش را بسازد یا دعوت مختص خودش را بپذیرد.
کاتالوگ داخلی برای کاربر بدون هیچ عضویت فعال 403 می‌دهد؛ مسیرهای یک سازمان بدون عضویت 404.
این محدودیت در backend اعمال می‌شود، نه فقط منوهای فرانت.

حساب بدون عضویت اکنون می‌تواند سازمان خودش را از POST سازمان‌ها بسازد؛ عضویت جعلی ساخته
نمی‌شود. ثبت‌نام username/password آزاد است؛ فرد فاقد حساب هم با لینک دستی یا ایمیل دعوت می‌شود
و از مسیر ثبت‌نام دعوت، مستقیم member می‌شود. User.email تأییدنشده مبنای هویت نیست. [قرارداد جدید](onboarding-and-identities.md).

## نقش‌های آماده

| نقش | مجوزهای پیش‌فرض پلتفرم |
| --- | --- |
| owner | همه مجوزهای تعریف‌شده؛ غیرقابل محدودسازی با override |
| admin | همه، به‌جز `access.manage` |
| member | `sections.view` |
| member_manager | `members.view`, `members.invite`, `members.manage`, `sections.view` |
| product_manager | `members.view`, `sections.view`, `entitlements.view` |
| auditor | `sections.view`, `audit.view` |

مجوزها در `apps/organizations/policy.py` نسخه‌بندی می‌شوند. نقش سفارشی قابل ایجاد در UI نداریم؛
شخصی‌سازی فعلاً با override مجوزهاست. نقش مالی هنگام پیاده‌سازی billing با مجوزهای واقعی آن
اضافه می‌شود؛ permission مالیِ بدون endpoint اجرایی، قابلیت تکمیل‌شده محسوب نمی‌شود.

### کاتالوگ مجوزها

- `members.view`: مشاهده اعضای همان سازمان.
- `members.invite`: صدور، مشاهده و ابطال دعوت حساب موجود یا فرد جدید؛ لینک دستی یا صف ایمیل.
- `members.manage`: تعلیق اعضای عادی در حدود اختیار؛ فعال‌سازی مجدد از این مسیر ممنوع است.
- `access.manage`: خواندن/تنظیم نقش و مجوزهای اعضا در حدود اختیار.
- `sections.view`: مشاهدهٔ وضعیت خرید قابلیت‌های سازمان، نه مجوز فردی محصول.
- `entitlements.view`: خواندن grantهای تجاری سازمان.
- `seats.manage` بازنشسته است؛ نه در گزینه‌هاست و نه اثر مجوزی دارد.
- `audit.view`: مشاهده گزارش تغییرات سازمان.

مشاهده هویت پایه سازمانی که شخص عضو آن است، وابسته به مجوز مدیریتی نیست.
`GET /products/` صرفاً متادیتای کاتالوگ جهانی است و حداقل یک عضویت فعال می‌خواهد؛
مشاهده آن نه مجوز `sections.view` می‌دهد و نه grant/داده خصوصی سازمان دیگری را نشان می‌دهد.

### قواعد override و تفویض اختیار

مجوز مؤثر = پیش‌فرض نقش + allowها − denyها؛ برای نقش owner همیشه همه مجوزهاست.
حذف یک کلید از snapshot override، آن مجوز را به پیش‌فرض نقش بازمی‌گرداند.

- تنها owner به‌طور پیش‌فرض `access.manage` دارد و تنها owner مجاز به مدیریت owner/admin است.
- owner می‌تواند به عضو عادی `access.manage` بدهد، ولی مدیر تفویض‌شده نمی‌تواند دسترسی خودش را
  تغییر دهد، owner/admin بسازد/ویرایش کند، یا مجوزی بیش از اختیارات فعلی خودش بدهد.
- مدیر غیرمالک نمی‌تواند عضوی با اختیاراتی خارج از محدوده خودش را تغییر دهد یا تعلیق کند.
- تعلیق از مسیر قدیمی PATCH، `members.manage` می‌خواهد؛ اگر role هم عوض شود، `access.manage`
  هم لازم است. تغییر صرف role/override را می‌توان از مسیر access انجام داد.
- آخرین مالک فعال را نمی‌توان با تغییر role یا تعلیق حذف کرد؛ owner هیچ overrideای نمی‌پذیرد.
- تغییر role از PATCH قدیمی، overrideهای قبلی را پاک می‌کند؛ PUT دسترسی، کل snapshot را جایگزین می‌کند.
- تعلیق، overrideهای پلتفرم را پاک می‌کند ولی legacy seatها را برای تاریخچه نگه می‌دارد. بازگرداندن `is_active=true` از PATCH رد می‌شود؛
  عضو باید دعوت جدید بپذیرد و با نقش member و بدون مجوزهای پلتفرم قبلی برگردد؛ محصول تصمیم مجوز خودش را می‌گیرد.

مجوزها در هر درخواست از DB خوانده می‌شوند؛ در session/JWT یا کش بلندمدت ذخیره نشده‌اند.
همه تغییرهای دسترسی پلتفرم و grant، قفل Organization یکسانی دارند. تغییر دسترسی با audit/outbox
هم‌تراکنش است و رویداد `membership.access_changed` تولید می‌کند. retry بدون تغییر event جدید نمی‌سازد.
درخواست خواندنی در حال اجرا قابل پس‌گرفتن نیست؛ درخواست بعدی مجوز جدید را می‌بیند.

## APIهای جدید/تغییریافته

### سازمان‌های حساب فعلی

`GET /api/v1/accounts/organizations/`، پاسخ صفحه‌بندی‌شده و `no-store`:

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [{
    "membership_id": "uuid",
    "organization_id": "uuid",
    "organization_name": "سازمان نمونه",
    "role": "member",
    "permissions": ["sections.view"]
  }]
}
```

فرانت از این پاسخ برای انتخاب سازمان و منوها استفاده می‌کند. سازمان روی هر URL صریح است؛
مجوز سازمان انتخابی را از نقش همان شخص در سازمان دیگر استنتاج نکنید. `count=0` یعنی می‌توان سازمان ساخت یا دعوت پذیرفت.
این endpoint مدل User را با لیست ثابت سازمان‌ها یا role سراسری آلوده نمی‌کند.

### تنظیم دسترسی عضو

`GET/PUT /api/v1/organizations/{org}/memberships/{membership}/access/`

ورودی کامل PUT:

```json
{
  "role": "member",
  "overrides": {
    "audit.view": true,
    "sections.view": false
  }
}
```

پاسخ شامل `membership_id`, `role`, `overrides`, `effective_permissions` است.
مجوز ناشناخته و فیلد اضافی رد می‌شود؛ شناسه عضو سازمان دیگر 404 می‌دهد.
این endpoint نه مجوز User سراسری را عوض می‌کند و نه صندلی محصول را خودکار تخصیص می‌دهد.

`GET /api/v1/organizations/{org}/access-options/` کاتالوگ مجوزها و پیش‌فرض نقش‌ها را به
دارنده `access.manage` می‌دهد. دیدن گزینه owner/admin به معنی مجازبودن به تخصیص آن نیست؛
محدودیت تفویض سمت سرور دوباره بررسی می‌شود.

### سکشن‌های محصول

`GET /api/v1/organizations/{org}/sections/` فقط با `sections.view`.
پاسخ یک آرایه کوچک از محصولات دارای grant در همان سازمان است (این endpoint صفحه‌بندی ندارد):

```json
[{
  "product_id": "uuid",
  "code": "hiflow",
  "name": "HiFlow",
  "licensed": true,
  "product_authorization_required": true,
  "features": [{
    "id": "uuid",
    "code": "projects",
    "name": "Projects",
    "service_feature_id": "actual-service-feature-id",
    "description": "توضیح تجاری قابلیت",
    "licensed": true
  }]
}]
```

`licensed` قابلیت یعنی grant سازمان اکنون معتبر است؛ در سطح محصول وجود حداقل یک grant
معتبر آن را true می‌کند، نه مجوز همه قابلیت‌ها. محصولات بدون هیچ grant در لیست نیستند؛
grantهای منقضی/باطل با licensed=false باقی می‌مانند. `assigned/can_access` حذف شده‌اند.
این خروجی اثبات اجازهٔ هیچ کاربر یا اعمال در HiFlow نیست؛ خود محصول مالک تعریف قابلیت،
نقش و permission کاربران است. [قرارداد جدید و مهاجرت](commercial-boundary.md).

## ایجاد سازمان: self-service و عملیات مدیریتی مرکزی

`POST /api/v1/organizations/` برای کاربر فعال با name و UUID idempotency_key فعال است؛
caller مالک اولیه می‌شود. GET حفظ شده. روش زیر برای provisioning مدیریتی جدا باقی می‌ماند.
برای bootstrap، اپراتور باید فعال و staff باشد و مجوز **سراسری و محدود**
`accounts.provision_organization` را داشته باشد؛ superuser فعال هم این مجوز را دارد.
این مجوز فقط اجازه provisioning می‌دهد، نه عضویت یا اختیار ضمنی در tenant ساخته‌شده.
مالک اولیه باید حساب موجود و فعال باشد.

روی محیط مدیریتی مورداعتماد، پس از migrate و ایجاد حساب‌های اپراتور و مالک:

```bash
python manage.py provision_organization \
  --operator central-admin --owner organization-owner --name 'Example Organization'
```

این دستور نیازمند دسترسی مورداعتماد به میزبان برنامه است؛ `--operator` جایگزین ورود کاربر
در یک API اینترنتی نیست. عملیات در service هم مجوز را بررسی می‌کند. API عمومی مدیریتی جدیدی نداریم.
داده demo هم اکنون اپراتور صریح می‌خواهد:

```bash
python manage.py bootstrap_demo --operator central-admin --service-feature-id "$HIFLOW_PROJECTS_FEATURE_ID"
```

## migration و سازگاری

```bash
python manage.py migrate
```

در مرزبندی جدید `seats.view` با حفظ allow/deny به `entitlements.view` تبدیل می‌شود.
`seats.manage` ذخیره‌شده حفظ ولی بی‌اثر است و در ورودی جدید پذیرفته نمی‌شود. نقش‌های موجود
حذف نمی‌شوند؛ product_manager فقط حق خواندن وضعیت تجاری دارد، نه تخصیص کاربران محصول.
ساخت سازمان توسط کاربر فعال است؛ بازگشت عضو تعلیق‌شده همچنان دعوت تازه می‌خواهد.
هیچ داده/permission واقعی HiFlow در این migration منتقل نمی‌شود.

## دعوت همراه ثبت‌نام و خرید owner-only

`POST invitations/` اکنون علاوه بر user_id، لینک باز با delivery=link و دعوت مقصد ایمیلی با
email + delivery=email می‌پذیرد. `GET invitations/` تاریخچه/وضعیت بدون secret می‌دهد؛
`POST invitations/{id}/revoke/` دعوت مصرف‌نشده را لغو می‌کند. مدیر برای هر سه members.invite می‌خواهد.
در حالت لینک بدون هدف، دارندهٔ لینک مجاز به claim است؛ برای مقصد مشخص از user_id یا email
استفاده کنید. ثبت‌نام از دعوت فقط نقش member می‌دهد و override قدیمی را احیا نمی‌کند.
خرید فقط توسط owner همان سازمان است، حتی اگر عضو همهٔ مجوزهای پلتفرم را داشته باشد.
[قرارداد و صفحهٔ پذیرش و راه‌اندازی SMTP](invitation-onboarding.md).


## به‌روزرسانی ابلاغیه رسمی

Notifications اکنون `official_notice` الزامی با اولویت بالا و پین تا خواندن دارد. مجوز
`notices.send` برای owner/admin پیش‌فرض و برای سایر اعضا قابل اعطا با override است؛ همان مجوز
فقط گزارش خواندن ابلاغیه‌های سازمان را باز می‌کند، نه صندوق خصوصی دیگران. API انتشار و
گزارش زیر `/api/v1/organizations/{organization_id}/notices/` است؛ جزئیات، حدود audience،
idempotency و rollback در [قرارداد Notifications](notifications.md). رویداد `notice.sent`
فقط recipient_count دارد؛ consumer allowlist باید به‌روز باشد. read اثبات حقوقی نیست.


## اعلان زنده، انتشار سرویس و حاکمیت

WebSocket read-only با session و Origin هم‌مبدأ برای صندوق خود کاربر اضافه شد؛ ASGI/Daphne
لازم است و فرانت‌اند به RabbitMQ وصل نمی‌شود. API انتشار category عادی/رسمی، ارسال به
کاربران mapped سرویس، access سازمانی در me، انتقال مالکیت در دو سطح و تعیین مدیر سرویس
در سطح سازمان/سراسری پیاده شده‌اند. هیچ permission داخلی HiFlow یا SSO ایجاد نشده است.
قرارداد فعلی و محدودیت‌های sampling/سقف audience/rollout در
[اعلان زنده و حاکمیت](realtime-and-governance.md) بر اشاره‌های تاریخی نبود WebSocket مقدم است.
