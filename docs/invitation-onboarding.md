# دعوت، ثبت‌نام و عضویت مستقیم — قرارداد و تصمیم معماری

## تصمیم

خرید محصول/قابلیت برای یک سازمان فقط توسط **مالک فعال همان سازمان** مجاز است.
این شرط در `billing.require_owner`، API و service ثبت سفارش برقرار است؛ admin، staff یا داشتن
همه overrideهای پلتفرم جای owner را نمی‌گیرد. اپراتور مالی فقط تسویهٔ دستی سفارش ثبت‌شده را
تأیید می‌کند؛ این اختیار با خرید مشتری یا عضویت در سازمان یکی نیست. قابلیت‌ها از طریق پلن فروخته
می‌شوند؛ API خرید مستقلی که این مرز را دور بزند اضافه نشده است.

برای پیوستن به سازمان دیگر، دو مسیر تحویل دعوت داریم: **لینک دستی** و **ایمیل مقصد**.
ساخت حساب بدون دعوت همچنان آزاد و username/password است؛ تأیید ایمیل عمومی اجباری نشده.
ساخت حساب از دعوت معتبر، مصرف دعوت، ثبت عضویت member و Audit/Outbox یک تراکنش‌اند.
ثبت‌نام از دعوت هیچ سازمان جدیدی برای دعوت‌شده نمی‌سازد و هیچ مجوز خرید یا permission محصول
نمی‌دهد. کاربر می‌تواند در سازمان دیگری owner باشد و اینجا صرفاً member بماند.

## مقایسه با سرویس‌های بزرگ

- [Auth0: Invite Organization Members](https://auth0.com/docs/manage-users/organizations/configure-organizations/invite-members):
  دعوت برای افراد دارای حساب یا بدون حساب؛ لینک، کاربر را به ورود/ثبت‌نام و سپس عضویت می‌رساند.
  تحویل ایمیلی یا تولید URL برای تحویل توسط برنامه از هم جدا هستند.
- [GitHub: Inviting users to join your organization](https://docs.github.com/en/organizations/managing-membership-in-your-organization/inviting-users-to-join-your-organization):
  دعوت با نام کاربری یا ایمیل؛ دعوت ایمیلی به ایمیل تأییدشدهٔ حساب مقید است و دعوت منقضی می‌شود.

اصل مشترکِ مناسب پروژه: **دعوت، هویت حساب و عضویت سه مفهوم جدا هستند**؛ لینک باطل/مصرف‌شده
یا صرف ادعای یک آدرس ایمیل، مجوز عضویت ایجاد نمی‌کند. پیاده‌سازی حاضر کپی کامل این سرویس‌ها
نیست: ثبت‌نام عمومی ما همچنان بدون ایمیل است؛ open link دستی عمداً قابل‌انتقال به دارندهٔ لینک
است، در حالی که حالت user-bound به حساب مشخص و حالت email به شواهد مالکیت صندوق مقید است.
این تفاوت باید در UI مدیر روشن باشد؛ برای دعوت حساس، user_id یا حالت ایمیلی ترجیح دارد.

## سه نوع هدف، دو روش تحویل

`POST /api/v1/organizations/{org}/invitations/` با نشست، CSRF و `members.invite`:

### ۱. حساب مرکزی موجود، لینک دستیِ مقید به کاربر

```json
{"user_id":"actual-user-uuid","delivery":"link"}
```

برای سازگاری، حذف delivery معادل link است. فقط همان حساب فعال می‌تواند دعوت را با login
بپذیرد؛ ثبت‌نام حساب دوم یا پذیرش توسط حساب دیگر رد می‌شود. حساب موجود را می‌توان حتی بدون
ثبت ایمیل دعوت کرد. نام کاربری عمومی در این endpoint جای UUID نیست.

### ۲. فرد جدید یا نامشخص، لینک دستیِ قابل‌انتقال

```json
{"delivery":"link"}
```

پاسخ 201 شامل id، expires_at، token و `invitation_url` است. مدیر لینک را شخصاً ارسال می‌کند.
دارندهٔ لینک می‌تواند حساب بسازد و همان لحظه member شود، یا با حساب موجود وارد و قبول کند.
این لینک فقط یک بار قابل مصرف است، نه لینک عضویت نامحدود. چون شخص به‌طور قطعی شناسایی
نشده، نباید آن را به ایمیل دلخواه نسبت داد یا با مصرف آن ایمیلی را verified علامت زد.
هر صدور open link یک دعوت مستقل است؛ برای جایگزینی لینک گم‌شده، ابتدا قبلی را revoke کنید.

### ۳. دعوت ایمیلی، بدون افشای secret به دعوت‌کننده

```json
{"email":"person@example.com","delivery":"email"}
```

پاسخ 201 با `delivery_status=queued` و `token=null`, `invitation_url=null` است.
دعوت‌کننده هرگز secret ایمیلی را از API نمی‌گیرد؛ در غیر این صورت اثبات مالکیت صندوق ایمیل
قابل جعل توسط دعوت‌کننده می‌شد. ایمیل با trim/lowercase normalize می‌شود؛ این پروژه آدرس‌ها
را برای این کاربرد case-insensitive می‌داند. `email` همراه `delivery=link` یا همراه user_id رد می‌شود.

`User.email` موجود لزوماً تأییدشده یا یکتا نیست، پس هیچ حسابی صرف تطبیق آن attach نمی‌شود.
`VerifiedInvitationEmail` تنها پس از مصرف یک دعوت ایمیلی معتبر ایجاد می‌شود و هر آدرس به
یک حساب تعلق دارد. این جدول مستقل از User.email است؛ فیلد قدیمی را تغییر نمی‌دهد و API عمومی
برای ثبت/تغییر این مدرک وجود ندارد. اگر آدرس قبلاً به حسابی تأییدشده مقید باشد، آن حساب باید
login کند؛ نه ساخت حساب دیگر و نه attach به حساب فرد دیگر مجاز است. اگر آدرس هنوز تأییدشده
نیست، دریافت‌کنندهٔ لینک می‌تواند با حساب موجود خود آن را بپذیرد یا حساب تازه بسازد.

صدور مجدد دعوت ایمیلی همان مقصد در همان سازمان، قبلی را revoke و ایمیل queued قبلی را
cancel می‌کند. بازگشت عضو غیرفعال همواره با نقش member و بدون overrideهای قبلی است.

## لینک واقعاً قابل استفاده است

صفحهٔ عمومی `/join/` فرم ورود، پذیرش با نشست فعلی و ثبت‌نام همراه پذیرش دارد.
لینک به‌شکل `https://your-platform.example/join/#token=...` است:

- secret در fragment است، نه query/path؛ مرورگر fragment را برای سرور ارسال نمی‌کند.
- صفحه ابتدا fragment را فقط در حافظه می‌گیرد و با `history.replaceState` از URL حذف می‌کند.
- نه localStorage، نه منبع ثالث و نه redirect به آدرس ورودی کاربر داریم؛ Referrer-Policy=no-referrer.
- GET صفحه هرگز عضو نمی‌کند؛ پیش‌نمایش با دکمه و POST انجام می‌شود، بنابراین بازکردن لینک
  توسط scanner ایمیل آن را مصرف نمی‌کند.
- تمام mutationها CSRF دارند؛ بعد از login، توکن جاری CSRF از cookie خوانده می‌شود.
- ثبت‌نام و عضویت بدون login خودکار است؛ صفحه پیام موفقیت می‌دهد و ورود بعدی جداست. حساب
  از همان commit عضو سازمان است و نیازی به تأیید مجدد دعوت ندارد.
- refresh صفحه، token حافظه را پاک می‌کند؛ برای ادامه باید لینک اصلی دوباره باز شود.
- origin لینک از `INVITATION_PUBLIC_BASE_URL` مورداعتماد می‌آید، نه Host درخواست یا return_url مشتری.
  اگر origin خالی باشد، فقط لینک دستی نسبی `/join/#token=...` قابل تولید است و باید روی دامنهٔ
  پلتفرم resolve شود؛ برای لینک قابل اشتراک بیرونی، origin مطلق را تنظیم کنید.

این صفحه، UI عمومی کامل پلتفرم نیست و تغییری در HiFlow/SSO نمی‌دهد.

## APIهای پذیرش و مدیریت

| روش | مسیر | قرارداد |
| --- | --- | --- |
| POST | `/api/v1/invitations/inspect/` | عمومی+CSRF؛ بدنه token؛ نام سازمان، نوع و امکان ثبت‌نام؛ بدون ایمیل/شناسه مقصد؛ دعوت را مصرف نمی‌کند |
| POST | `/api/v1/invitations/register/` | عمومی+CSRF؛ token، username، password، password_confirm؛ ساخت حساب و عضویت اتمیک؛ 201 شامل user و membership |
| POST | `/api/v1/invitations/accept/` | حساب واردشده؛ token در بدنه؛ پذیرش با هویت مجاز |
| GET | `/api/v1/organizations/{org}/invitations/` | members.invite؛ فهرست صفحه‌بندی با نوع، هدف و state/delivery_status؛ هیچ token یا لینک secret برنمی‌گرداند |
| POST | `/api/v1/organizations/{org}/invitations/{id}/revoke/` | members.invite؛ بدون بدنه؛ 204 و idempotent؛ بعد از پذیرش 409 و باید عضویت را تعلیق کرد |

state دعوت: pending/accepted/revoked/expired؛ وضعیت تحویل جداست:
manual/queued/sent/failed/cancelled. **sent یعنی پذیرش توسط mail backend، نه رسیدن به inbox،
تأیید ایمیل، ساخت حساب یا عضویت**. فهرست manager شامل ایمیل مقصد است؛ endpointهای عمومی
این اطلاعات را نمی‌دهند. نشانی سازمان دیگر 404 و عضو بدون مجوز 403 است؛ superuser bypass ندارد.

دعوت ۷ روزه و یک‌بارمصرف است؛ token نامعتبر، مصرف‌شده، لغوشده یا منقضی 404 می‌دهد.
شناسهٔ کاربری تکراری 409 username_unavailable؛ هدف دارای حساب تأییدشده
409 invitation_login_required؛ هیچ حساب/مدرک ایمیل/عضویت ناقصی در شکست باقی نمی‌ماند.
تمام پاسخ‌ها no-store هستند. درخواست‌های inspect/register فقط POST هستند؛ secret را در GET
query، لاگ درخواست/پاسخ، analytics، trace، گزارش خطا یا ابزار ثالث قرار ندهید.

## ارسال ایمیل عملیاتی

ارسال ایمیلی به‌صورت پیش‌فرض **غیرفعال** است؛ درخواست بدون تنظیمات لازم 503 می‌گیرد، نه
موفقیت ساختگی. در محیط استقرار، بدون ذخیرهٔ credential در مخزن:

```dotenv
INVITATION_PUBLIC_BASE_URL=https://your-platform.example
INVITATION_EMAIL_ENABLED=1
EMAIL_HOST=your-smtp-host
EMAIL_PORT=587
EMAIL_HOST_USER=your-smtp-user
EMAIL_HOST_PASSWORD=your-smtp-password
EMAIL_USE_TLS=1
EMAIL_USE_SSL=0
DEFAULT_FROM_EMAIL=invitations@your-platform.example
```

origin در production باید HTTPS و بدون path/query/fragment/credential باشد. backend پیش‌فرض
SMTP، timeout ده ثانیه است. TLS/SSL هم‌زمان فعال نشوند. پس از backup و migrate، فرمان زیر
را با scheduler محیط (مثلاً cron) دوره‌ای اجرا کنید؛ صرفاً اجرای web server، worker را اجرا نمی‌کند:

```bash
python manage.py send_invitation_emails --limit 100
```

InvitationMail در همان تراکنش ساخت دعوت persist می‌شود؛ worker فقط داده commit‌شده را می‌بیند.
در queue فقط شناسه دعوت، وضعیت و شمار تلاش است، نه raw token یا body. token ایمیلی با HMAC
از secret سرور و UUID تصادفی دعوت بازتولید و digest آن پیش از ارسال تطبیق داده می‌شود؛
manual token تصادفی است و تنها hash آن ذخیره می‌شود. با تغییر SECRET_KEY، ایمیل queued قدیمی
اگر token بازتولیدشده مطابق نباشد ارسال نمی‌شود؛ برای آن دعوت تازه صادر کنید. لینک ارسال‌شده
قبلی تا انقضا/مصرف/ابطال همچنان با digest ذخیره‌شده اعتبارسنجی می‌شود.

خطای ارسال فقط با نام کلاس، بدون متن حساس ثبت می‌شود؛ retry خودکار با backoff و سقف ۵ تلاش
است. failed را با صدور دعوت تازه بازیابی کنید. worker روی Organization و سپس mail lock می‌گیرد؛
دو worker یک job را هم‌زمان نمی‌فرستند، ولی crash پس از پذیرش SMTP و قبل از commit می‌تواند
همان ایمیل را دوباره بفرستد. تضمین exactly-once یا رسیدن به inbox نداریم؛ token یک‌بارمصرف
اثر تکرار را محدود می‌کند. نگه‌داشتن قفل tenant در ارسال محدود به timeout است و برای بار بسیار
بالا باید به lease/claim و تحویل مستقل ارتقا یابد.

تنظیم SPF/DKIM/DMARC، bounce، اعتبار دامنه، مانیتور jobهای failed، retention دادهٔ ایمیل و
rate limit لبه برای production لازم‌اند. در این مرحله اتصال واقعی به SMTP بیرونی/تحویل inbox
آزموده نشده است؛ آزمون‌ها از backend حافظه‌ای و خطای کنترل‌شده استفاده می‌کنند.
ارسال این ایمیل بخشی از invitation است؛ Notifications محصول همچنان فقط in-app باقی می‌ماند.

## هم‌زمانی و مهاجرت

- همه writerهای دعوت، پذیرش، revoke و worker از قفل Organization استفاده می‌کنند؛ accept حساب
  موجود قبل از آن user را قفل می‌کند. uniqueness سراسری مدرک ایمیل، رقابت دو سازمان برای
  claim همان صندوق را حل می‌کند؛ بازنده بدون حساب نیمه‌کاره باید با حساب صاحب آدرس login کند.
- محدودیت DB پایدار API: issue به‌ازای کاربر ۵۰، inspect/accept/register به‌ازای IP مجموعاً ۳۰
  و registration budget معمول ۱۰ در پنجرهٔ موجود یک‌ساعته. ورودی خراب بودجه را rollback نمی‌کند؛
  خطای 429 با Retry-After. IP از REMOTE_ADDR است، نه XFF دلخواه. تنظیمات deployment را بازبینی کنید.
- migration `organizations/0006_invitation_onboarding` دعوت‌های قبلی را به kind=user با همان
  target/digest/time نگه می‌دارد؛ هیچ مدرک ایمیل یا پیام جعلی backfill نمی‌شود. rollback با داده‌های
  نوع جدید نیازمند بررسی/backup است چون schema قبلی target اجباری داشت.
- تست‌ها signup هم‌زمان، accept در برابر signup، revoke در برابر signup، claim ایمیل در دو
  سازمان و دو worker را روی PostgreSQL اجرا می‌کنند. آزمون migration قدیمی در SQLite ایزوله است.
- هیچ تغییر کد/داده یا permission در HiFlow انجام نشده است.
