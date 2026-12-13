# ADR: پلتفرم فروش و حق استفاده، محصول مالک قابلیت و مجوز کاربران

> نسخهٔ اتصال فعلی: [راهنمای نهایی HiFlow با پرداخت دستی و provisioning](hiflow-connection-runbook.md).
> بخش‌های تاریخی این سند دربارهٔ نبود provisioning، رسید یا adapter با این راهنما تکمیل می‌شوند.

وضعیت: پذیرفته‌شده طبق تصمیم کاربر؛ سمت مرکزی پیاده شده، اتصال HiFlow هنوز انجام نشده.

به‌روزرسانی مرحلهٔ اتصال: [API سرویس مستقل](service-integration.md) اکنون export و ack را
با credential محدود محصول/سازمان در شبکه ارائه می‌کند؛ متن «آداپتور آینده» در توضیح تاریخی
پایین، دیگر به نبود این endpointها اشاره ندارد. receiver/worker واقعی HiFlow و reconciliation
هنوز موجود نیستند؛ هیچ API عمومی session-based برای mark-success ساخته نشده است.

## مالکیت

| داده / تصمیم | مرجع |
| --- | --- |
| تعریف قابلیت TaskManager و permissionهای آن | HiFlow/محصول |
| نام و توضیح نمایشی قابلیت برای فروش + شناسه واقعی متناظر | Catalog پلتفرم |
| پلن محصول، قیمت IRR، سفارش و تأیید پرداخت دستی | Billing پلتفرم |
| حق استفادهٔ تجاری سازمان، زمان و ظرفیت مصوب | Entitlements پلتفرم |
| تخصیص کاربران مجاز، نقش‌ها، مجوز عملیات/منابع و اعمال ظرفیت | محصول |
| عضویت و مجوز خرید/مدیریت/گزارش خود پلتفرم | Organizations پلتفرم |

جریان: تعریف در محصول → ثبت نمای تجاری با شناسه واقعی → قرارگیری در پلن → سفارش → تأیید
پرداخت → ثبت grant سازمان + desired revision + outbox در یک commit → انتقال آتی → اعمال در
DB محصول → acknowledgement نسخه و digest دقیق. خرید، تعریف دوبارهٔ قابلیت نیست.

## قرارداد آمادهٔ آداپتور (نه endpoint عمومی)

`apps.integrations.entitlement_sync` سه تابع trusted داخلی دارد:

1. `schedule_entitlement_sync`: قفل سازمان، افزایش revision مستقل `(org, product)` و ثبت
   `commercial.entitlements_changed` در Audit/Outbox. provision/revoke/renewal آن را در همان
   تراکنش فراخوانی می‌کنند. هر تغییر قابلیت ممکن است revision جدا بسازد؛ export بعد از commit
   همیشه کل وضعیت فعلی محصول/سازمان را می‌خواند، نه delta یک قابلیت.
2. `export_product_entitlements`: قفل همان سازمان و خروجی full replace با digest قطعی؛
   بدون نگاشت واقعی سازمان یا هر قابلیت، کل export رد می‌شود (`service_mapping_required`).
3. `acknowledge_product_entitlements`: فقط برای آداپتور مورداعتماد پس از commit واقعی محصول؛
   تنها revision جاری که قبلاً export شده با digest دقیق پذیرفته می‌شود. ack تکراری no-op و
   ack قدیمی/آینده/تغییریافته `stale_sync_ack` است. publish یا receive از broker چنین ackای نیست.

این توابع احراز هویت سرویس از روی رشته ورودی انجام نمی‌دهند؛ به اینترنت متصل نشده‌اند.
آداپتور آینده باید هویت سرویس را تأیید و `product_id` UUID را از تنظیمات/credential معتبر
مقید کند، نه از body مشتری. اکنون endpoint ack فقط در API مخصوص سرویس معتبر وجود دارد؛
هیچ فرمان mark-success یا API عمومی کاربر برای آن نداریم.
هیچ یک از این توابع feature، permission یا حساب remote ایجاد نمی‌کند.

نمونه ساختار (تمام شناسه‌ها در نمونه صرفاً توضیحی‌اند، نه شناسه نصب واقعی):

```json
{
  "snapshot": {
    "schema_version": 1,
    "revision": 7,
    "product_id": "actual-platform-product-uuid",
    "platform_organization_id": "actual-platform-org-uuid",
    "service_organization_id": "actual-hiflow-organization-id",
    "mode": "replace",
    "features": [{
      "platform_feature_id": "actual-platform-feature-uuid",
      "service_feature_id": "actual-hiflow-taskmanager-id",
      "starts_at": "2026-11-30T00:00:00+00:00",
      "ends_at": "2026-12-30T00:00:00+00:00",
      "revoked": false,
      "licensed_user_limit": 5
    }]
  },
  "digest": "sha256-of-canonical-snapshot"
}
```

Hash: SHA-256 رشته UTF-8 حاصل از Python
`json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`؛ ترتیب features
بر پایه `platform_feature_id` است. timestamp تولید تصادفی در snapshot نیست؛ retry همان
revision، خروجی یکسان دارد. metadata نمایشی/کاربران/role/permission در payload نیستند.
بازه‌ها `[starts_at, ends_at)` و ابطال مقدم بر زمان است. این payload شامل grantهای منقضی،
آینده و revoked نیز هست تا محصول خاموش‌سازی را جا نیندازد. نبود یک قابلیت در snapshot کامل
به معنی نبود مجوز تجاری آن در همین product/org است؛ نه دستور حذف داده یا تعریف قابلیت.

revision مربوط به desired commercial state است، نه `aggregate_version` همه رویدادهای سازمان.
رویداد تغییر فقط سیگنال است؛ برای replay مجوزهای `seat.assigned` تاریخی استفاده نشود. consumer
آینده نباید از شکاف نسخهٔ signal به اشتباه شکاف رویداد کامل سازمان را استنتاج کند.

## وضعیت قابل مشاهده

`GET /api/v1/organizations/{org}/entitlement-sync/` فقط owner و بدون bypass staff، صفحه‌بندی
۵۰تایی و `no-store` دارد. وضعیت:

- `blocked_mapping`: نگاشت سازمان یا حداقل یک قابلیت هنوز ثبت نشده؛
- `pending`: desired revision هنوز ack معتبر ندارد؛
- `acknowledged`: آداپتور trusted نسخه جاری exportشده را بعد از commit تأیید کرده است.

`applied_revision`, `revision`, `acknowledged_at` قابل مشاهده‌اند؛ digest، snapshot و شناسه
remote در این endpoint افشا نمی‌شوند. acknowledged اثبات permission هیچ کاربر و health
لحظه‌ای محصول نیست؛ انقضا همچنان باید داخل محصول بررسی شود. نصب فعلی بدون آداپتور واقعی
و بدون فراخوانی trusted نمی‌تواند acknowledged شود؛ RabbitMQ confirm آن را تغییر نمی‌دهد.

## قرارداد لازم برای به‌روزرسانی بعدی HiFlow (خارج از این تغییر)

- تعریف قابلیت‌ها و شناسه پایدارشان در HiFlow؛ ثبت projection با شناسه‌های واقعی در پلتفرم.
- transport معتبر RabbitMQ، credential/ACL/TLS، scope سرویس و tenant؛ consumer بدون هویت
  معتبر نباید بتواند org/product دلخواه را bind یا ack کند.
- اعتبارسنجی strict schema/شناسه/ظرفیت/زمان؛ قابلیت ناشناخته باید reject/quarantine شود، نه
  create خودکار. اعمال replace اتمیک با checkpoint revision/digest و dedupe؛ نسخه قدیمی
  overwrite نکند، همان نسخه با digest متفاوت conflict باشد.
- ذخیرهٔ entitlement سازمان جدا از نقش و permissionهای کاربران؛ ارزیابی زمان و ظرفیت در محصول.
  خرید/تمدید نباید نقش یا permission کاربر را خودکار بسازد یا گسترش دهد.
- ack فقط پس از DB commit؛ شکست ارسال ack با retry امن؛ pull snapshot/reconciliation،
  سیاست قطعی، TTL، تأخیر ابطال، WebSocket و بازیابی backup باید طراحی و آزموده شوند.
- SSO مستقل از این قرارداد است؛ ثبت mapping به معنی ورود یا اثبات وجود remote نیست.

این سند نه ادعای انتقال فعلی به HiFlow دارد و نه نیازمند تغییر فعلی HiFlow توسط این پروژه است.

## rollout و سازگاری

1. backup و فهرست callerهای seat/`can_use_feature` و frontend را تهیه کنید. این تغییر قرارداد
   breaking است و نیازمند استقرار هماهنگ callerهاست؛ اتصال قدیمی را تا اصلاح به این API نبندید.
2. `python manage.py migrate`: افزودن metadata قابلیت؛ rename مجوز view با حفظ deny/allow؛
   حفظ legacy seats/manage؛ ایجاد sync pending برای جفت‌های org/product دارای grant قبلی.
   این migration هیچ داده واقعی HiFlow را کپی یا شناسه‌ای اختراع نمی‌کند.
3. ثبت شناسه واقعی قابلیت و سازمان با ابزار مرکزی؛ کنترل بیرونی انطباق آن‌ها لازم است چون
   ثبت محلی proof وجود remote نیست. Feature binding یک‌بار انجام و سپس immutable است.
4. frontend: حذف UI تخصیص مرکزی، `can_access/assigned/seats_used/seats_available`؛ نمایش
   `licensed` فقط به‌عنوان وضعیت خرید و `licensed_user_limit` ظرفیت. عملیات کاربران محصول
   به خود محصول منتقل شود. `seats.view` → `entitlements.view`؛ `seats.manage` دیگر معتبر نیست.
5. تا آماده‌شدن HiFlow و آداپتور، وضعیت pending/blocked صادقانه نمایش داده شود؛ هیچ fake ack.
6. پیش از production تست چندtenant با DB و broker واقعی، mismatch/replay/gap/expiry/revoke،
   reconciliation و بررسی امنیت/بار لازم است. تست live RabbitMQ در این محیط اجرا نشده است.

rollback schema، جدول sync و metadata جدیدش را برمی‌دارد؛ قبل از rollback backup/export لازم
است. تاریخچه seat را حفظ کرده‌ایم ولی بازگشت به کد قدیمی authorization نیازمند بازبینی امنیتی
و هماهنگی محصول است، نه صرفاً اجرای migrate عقب‌گرد.
