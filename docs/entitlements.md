# Entitlements — حق استفادهٔ تجاری سازمان

## مرز مسئولیت قطعی

قابلیت مثل TaskManager و permissionهای آن ابتدا **در HiFlow/زیرسرویس** تعریف می‌شوند.
Catalog فقط نمای فروش آن با نام، توضیح و `service_feature_id` واقعی است. خرید قابلیت را
دوباره تعریف نمی‌کند؛ پس از تأیید پرداخت دستی اپراتور، حق استفادهٔ سازمان از قابلیت‌های پلن
در `FeatureGrant` ثبت می‌شود و desired-state برای انتقال به محصول آماده می‌شود.

تعیین کاربران مجاز، نقش‌ها، permissionهای قابلیت/منبع و اعمال ظرفیت خریداری‌شده، تماماً
مسئولیت زیرسرویس است. owner/admin/product_manager پلتفرم هیچ مجوز ضمنی در HiFlow ندارند.
مجوزهای عضویت، خرید، مدیریت سازمان و گزارش پلتفرم مستقل باقی می‌مانند.

## مدل و زمان

- هر `(organization, feature)` فعلاً یک grant دارد؛ چند grant هم‌زمان پشتیبانی نمی‌شود.
- `starts_at <= now < ends_at` و عدم `revoked_at` یعنی حق استفادهٔ تجاری معتبر است.
- status یکی از `scheduled`, `active`, `expired`, `revoked` است؛ ابطال بر زمان اولویت دارد.
- ظرفیت HTTP با نام `licensed_user_limit` عرضه می‌شود؛ نام DB/آرگومان قدیمی `seat_limit`
  برای مهاجرت ایمن و سازگاری ابزارهای مدیریتی حفظ شده، نه برای تخصیص کاربر در پلتفرم.
- پایان حق استفاده داده محصول را حذف نمی‌کند. زیرسرویس باید زمان پایان انحصاری را خودش
  اعمال کند؛ برای انقضا منتظر event ابطال نماند.

## API فقط‌خواندنی

همه مسیرها زیر `/api/v1/organizations/{organization_id}/` هستند:

| مسیر | مجوز پلتفرم | معنی |
| --- | --- | --- |
| `grants/` | `entitlements.view` | فهرست همه grantها، صفحه‌بندی ۵۰تایی |
| `grants/{grant_id}/` | `entitlements.view` | جزئیات با وضعیت محاسبه‌شده و ظرفیت تجاری |
| `feature-access/{feature_id}/` | `sections.view` | فقط وضعیت تجاری سازمان، نه مجوز کاربر |
| `sections/` | `sections.view` | محصولات دارای grant سازمان، بدون تخصیص فردی |
| `entitlement-sync/` | فقط owner | revision مطلوب/اعمال‌شده و وضعیت نگاشت/همگام‌سازی |

نام قدیمی مسیر `feature-access` برای کاهش تغییر URL حفظ شده ولی قرارداد پاسخ عمداً تغییر کرده:

```json
{
  "feature_id": "platform-feature-uuid",
  "service_feature_id": "actual-service-feature-id",
  "licensed": true,
  "product_authorization_required": true,
  "reason": "active"
}
```

`reason`: `unlicensed`, `scheduled`, `active`, `expired`, `revoked`.
قابلیت موجود بدون grant برابر 200/unlicensed و ناشناخته 404 است. `licensed=true` نه اثبات
مجوز کاربر است، نه اثبات اعمال در HiFlow. فیلدهای `assigned`, `can_access`, `seats_used`,
`seats_available` حذف شده‌اند. reference داخلی در خروجی HTTP نیست.

خواندن tenant دیگر یا عضو/هویت غیرفعال 404، عضو بدون مجوز لازم 403؛ staff/superuser bypass ندارد.
پاسخ‌ها حتی خطاها `no-store` هستند. جزئیات Swagger برای همه مسیرها موجود است.

## نوشتن و پرداخت

نوشتن عمومی grant یا API تأیید ساختگی نداریم. Billing پس از تأیید دستی معتبر، grantهای پلن و
revisionهای sync را اتمیک ثبت می‌کند. سفارش pending هیچ حق استفاده‌ای ایجاد نمی‌کند. تمدید
همان پلن از `extend_billing_grant` فقط بازه را تغییر می‌دهد؛ grant باطل‌شده زنده نمی‌شود.
خرید/تمدید هرگز تعریف Feature یا permission/کاربر محصول نمی‌سازد.

ابزارهای مدیریتی trusted همچنان موجودند و نیازمند staff فعال با
`entitlements.manage_entitlements` هستند (مالک سازمان صرفاً به‌دلیل مالک بودن مجاز نیست):

```bash
python manage.py provision_entitlement --operator central-admin \
  --organization "$ORGANIZATION_ID" --feature "$FEATURE_ID" \
  --reference "manual:unique-approval" --seat-limit 5 \
  --starts-at "2026-11-30T00:00:00Z" --ends-at "2026-12-30T00:00:00Z"
python manage.py revoke_entitlement --operator central-admin \
  --organization "$ORGANIZATION_ID" --grant "$GRANT_ID"
```

شناسه‌ها واقعی و بازه/ظرفیت مصوب باشند. این فرمان‌ها تأیید پرداخت نیستند؛ shell مدیریتی باید
محدود باشد. wrapperهای `provision_grant_as_operator` و `revoke_grant_as_operator` مجوز را
می‌سنجند؛ writerهای سطح پایین trusted هستند و نباید به redirect/webhook تأییدنشده متصل شوند.

reference جهانی یکتا، غیرخالی، حداکثر ۱۶۰ نویسه و بدون کنترل/فاصله ابتدا/انتهاست.
ظرفیت int واقعی ۱ تا ۲۱۴۷۴۸۳۶۴۷ و زمان‌ها timezone-aware با پایان بزرگ‌تر از شروع‌اند.
replay یکسان هیچ تغییر/event/revision جدید نمی‌سازد؛ ورودی متفاوت `reference_conflict` و
reference جدید برای grant موجود `grant_exists` است. تمدید از Billing سیاست مستقل دارد.
رقابت reference جهانی در savepoint حل می‌شود و خطای نامرتبط DB پنهان نمی‌شود.

تمام mutationهای grant، audit، outbox و افزایش sync revision یک تراکنش‌اند و از قفل
Organization آغاز می‌شوند. صحت هم‌زمانی در PostgreSQL آزموده می‌شود، نه با قفل SQLite.
رویدادهای قدیمی provisioning ممکن است هنوز کلید `seat_limit` داشته باشند؛ قرارداد authoritative
جدید محصول snapshot با `licensed_user_limit` است، نه replay مجوزهای قدیمی seat.

## بازنشستگی تخصیص مرکزی و مهاجرت

- مسیرهای `grants/{grant}/seats/` و `.../seats/{user}/` حذف شده‌اند (404، نه موفقیت بی‌اثر).
- helperهای قدیمی `assign_seat`, `release_seat`, `can_use_feature` خطای 410
  `product_authorization_owned_by_service` می‌دهند تا caller قدیمی ناخواسته مجوز گسترده نگیرد.
- `organization_has_feature` صرفاً predicate تجاری trusted است و جای authorization محصول نیست.
- جدول `SeatAssignment` و تاریخچه قدیمی بدون حذف حفظ می‌شوند؛ نویسنده/خواننده فعال API ندارند.
  تعلیق عضو دیگر این دادهٔ تاریخی را پاک نمی‌کند؛ overrideهای پلتفرم پاک می‌شوند.
- migration، `seats.view` را با حفظ allow/deny به `entitlements.view` تبدیل می‌کند.
  `seats.manage` تاریخی حفظ ولی از مجوزهای مؤثر/گزینه‌ها حذف و ورودی جدید آن رد می‌شود.
- برای grantهای موجود sync pending ساخته می‌شود، نه applied و نه شناسه جعلی محصول.

راهنمای rollout، قرارداد دقیق snapshot و الزامات بعدی HiFlow در
[commercial-boundary.md](commercial-boundary.md) آمده است. در این تغییر هیچ کد/دیتابیس HiFlow
دست‌کاری نشده و هیچ اتصال واقعی یا SSO پیاده‌سازی نشده است.
