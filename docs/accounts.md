# Accounts — مدیریت حساب و نشست، مرحله اول

مرحله اولیه این راهنما مربوط به توسعه `accounts` است. سپس طبق تصمیم تأییدشده، عضویت
چندسازمانی دعوت‌محور و مجوزهای پلتفرم نیز به آن متصل شدند؛ جزئیات در
[organization-access.md](organization-access.md). ورود، حساب کاربر را خودکار عضو سازمان نمی‌کند.
این ماژول ورود محلی هم‌مبدأ را فراهم می‌کند، **نه SSO چندمحصولی**.

## مسئولیت‌ها و ساختار

- `models.py`: هویت UUID، نسخه ابطال نشست، bucket محدودیت ورود و تاریخچه امنیتی حساب.
- `serializers.py`: قرارداد ورودی/خروجی و رد فیلدهای غیرمجاز، بدون تصمیم دامنه.
- `services.py`: ویرایش پروفایل، تغییر رمز و ابطال نشست با تراکنش و قفل User.
- `backends.py`: تنها backend رمز عبور، با محدودیت مشترک میان همه workerها در DB.
- `api.py` / `urls.py`: Session/CSRF، مدیریت cookie/session و endpointها.
- `management/commands/purge_login_buckets.py`: پاک‌سازی bucketهای قدیمی.
- `tests/accounts/`: تست‌های مستقل این مرحله؛ تست‌های قبلی پروژه هم اجرا می‌شوند.

حساب مرکزی هیچ role سازمانی یا دسترسی محصولی به خودی خود ندارد. ایجاد یا ویرایش حساب
عضویت، سازمان یا صندلی نمی‌سازد. خاموش‌کردن/حذف حساب نیازمند lifecycle چندسازمانی است
و هنوز API ندارد؛ محدودیت قبلی ادمین روی حذف و `is_active` حفظ شده است.

## API

پیشوند: `/api/v1/accounts/`؛ پاسخ‌ها `Cache-Control: no-store` دارند.
عملیات تغییردهنده به‌جز login و ثبت‌نام عمومی، هدر `X-CSRFToken` می‌خواهند.

| روش | مسیر | رفتار |
| --- | --- | --- |
| GET | `csrf/` | عمومی؛ تنظیم cookie CSRF و بازگرداندن `csrf_token` |
| POST | `login/` | عمومی و بدون نیاز به CSRF؛ ورود با username/password |
| POST | `logout/` | CSRF اجباری؛ خروج نشست فعلی؛ تکرار بعد از خروج هم 204 |
| GET | `me/` | هویت جاری: id، username، first_name، last_name |
| GET | `organizations/` | عضویت‌های فعال خود کاربر، نقش و مجوزهای مؤثر در هر سازمان |
| PATCH | `me/` | فقط first_name و last_name؛ حداقل یک فیلد و حداکثر ۱۵۰ کاراکتر |
| POST | `password/change/` | بررسی رمز فعلی، تطبیق تأیید رمز جدید و password validators جنگو |
| POST | `sessions/revoke-all/` | ابطال همه نشست‌های Django کاربر، از جمله درخواست‌کننده |
| GET | `security-events/` | تاریخچه امنیتی فقط همین کاربر؛ صفحه‌بندی ۵۰تایی |

`/api/v1/me/` برای سازگاری حفظ شده و به همان GET/PATCH متصل است.
هیچ endpoint فهرست عمومی کاربران، تغییر role سراسری، تغییر username/email یا حذف حساب اضافه نشده است.
نقش و مجوز سازمانی فقط روی Membership و از مسیر کنترل‌شده سازمان قابل تنظیم است.

### ورود

```json
{"username": "your-username", "password": "your-password"}
```

پاسخ 200:

```json
{
  "user": {"id": "uuid", "username": "your-username", "first_name": "", "last_name": ""},
  "csrf_token": "new-csrf-token-after-login"
}
```

Django هنگام ورود session key و CSRF را می‌چرخاند؛ پس از ورود حتماً از **توکن جدید** استفاده کنید.
رمز اشتباه، کاربر ناموجود، غیرفعال و رمز غیرقابل‌استفاده همگی پاسخ عمومی یکسان 400 دارند:

```json
{"code": "invalid_credentials", "detail": "Invalid username or password."}
```

پس از رسیدن به حد تلاش، درخواست بعدی 429 با هدر `Retry-After` می‌گیرد؛ حتی اگر رمز درست باشد.
فرم‌های `/api-auth/login/` و `/admin/login/` هم backend محدودشده را استفاده می‌کنند؛
آن‌ها به‌جای JSON/429، خطای عمومی فرم را نشان می‌دهند و وارد حساب نمی‌شوند.

### تغییر رمز

```json
{
  "current_password": "current-password",
  "new_password": "new-strong-password",
  "new_password_confirm": "new-strong-password"
}
```

موفقیت 204 است. رمز جدید باید متفاوت باشد و validatorهای تنظیم‌شده Django را بگذراند.
رمز فعلی اشتباه، تأیید نامطابق و ضعف رمز 400 می‌شوند. رشته رمز trim نمی‌شود.
نشست فعلی حفظ می‌شود ولی کلیدش می‌چرخد؛ نشست‌های دیگر با بررسی hash در درخواست بعدی رد می‌شوند.
این مسیر برای حسابی با unusable password راه ساخت رمز جدید نیست؛ جریان IdP جدا خواهد بود.

### ابطال نشست‌ها

`POST sessions/revoke-all/` شمارنده `User.session_version` را زیر قفل افزایش می‌دهد و
نشست جاری را flush می‌کند. همه sessionهای قدیمی در مراجعه بعدی نامعتبرند، حتی cookie کپی‌شده.
نیازی به اسکن جدول session نیست؛ ردیف‌های منقضی/نامعتبر را `clearsessions` طبق برنامه پاک می‌کند.
درخواست‌های در حال اجرا متوقف نمی‌شوند. این قابلیت tokenهای خارجی یا نشست IdP
محصولی که هنوز یکپارچه نشده را ابطال نمی‌کند. ورود مجدد با رمز معتبر مجاز باقی می‌ماند.

### کنترل ویرایش پروفایل

فیلدهای اضافی مثل `is_staff`, `is_superuser`, `email`, `username`, `password`, `groups`,
`user_permissions` و `session_version` خطای 400 دارند، نه اینکه بی‌صدا نادیده گرفته شوند.
فقط نام‌ها قابل تغییرند؛ ارسال نام خالی مجاز است و فاصله پیرامونی نام حذف می‌شود.
تغییر پروفایل از روی user جاری انجام می‌شود، نه user_id ارسالی کلاینت.

## نمونه استفاده frontend هم‌مبدأ

```javascript
const base = '/api/v1/accounts';
const response = await fetch(`${base}/login/`, {
  method: 'POST',
  credentials: 'same-origin',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ username, password }), // مقادیر فرم؛ هرگز log نشوند
});
if (!response.ok) throw new Error(`Sign-in failed (${response.status})`);
const loginResult = await response.json();
// توکن را در حافظه نگه دارید؛ نیازی به localStorage/JWT نیست.
const nextToken = loginResult.csrf_token;
```

cookie نشست HttpOnly است؛ در production Secure هم هست. CSRF به‌تنهایی احراز هویت نیست.
فرانت مجزا باید BFF/proxy هم‌مبدأ داشته باشد؛ CORS آزاد یا اشتراک cookie میان دامنه‌ها نداریم.
خطای CSRF از middleware جنگو ممکن است HTML باشد؛ کلاینت باید status را قبل از parse JSON بررسی کند.

## محدودیت تلاش ورود

پیش‌فرض‌های قابل تغییر در settings:

- `ACCOUNTS_LOGIN_WINDOW_SECONDS = 900`
- `ACCOUNTS_LOGIN_PAIR_LIMIT = 5` شکست برای ترکیب username/IP
- `ACCOUNTS_LOGIN_IP_LIMIT = 30` شکست از یک IP، حتی روی usernameهای متفاوت

مقادیر باید عدد صحیح مثبت باشند؛ system check با `accounts.E001` تنظیم ناسالم را رد می‌کند.
افزودن backend احراز هویت دیگر هم تا بازبینی صریح طراحی، خطای `accounts.E002` می‌دهد.
bucketها HMAC با SECRET_KEY هستند و IP/username خام در آن‌ها ذخیره نمی‌شود.
username برای شمارنده NFKC/casefold می‌شود، اما احراز هویت واقعی case-sensitive باقی می‌ماند.
موفقیت فقط شمارنده ترکیبی را صفر می‌کند، نه خطاهای IP را. منقضی‌شدن پنجره خودکار است.
تلاش‌های نامعتبر commit می‌شوند و خطای 400 API آن‌ها را rollback نمی‌کند؛ LoginView عمداً
non-atomic است. اگر سرویس احراز هویت را از جای دیگری فراخواندید، آن را در تراکنش rollbackشونده
قرار ندهید. افزودن ModelBackend دوم به تنظیمات می‌تواند محدودیت را دور بزند و مجاز نیست.

قفل‌ها به ترتیب IP سپس username/IP گرفته می‌شوند؛ هش‌کردن رمز داخل این تراکنش کوتاه است.
این کار صحت چند-worker را تضمین می‌کند ولی تلاش‌های یک IP مشترک/NAT را سریالی می‌کند.
SQLite فقط برای توسعه است؛ صحت رقابت قفل‌ها روی PostgreSQL تست می‌شود.

IP فقط از `REMOTE_ADDR` گرفته می‌شود؛ هدر X-Forwarded-For دلخواه کلاینت پذیرفته نمی‌شود.
در استقرار proxyدار، **زیرساخت مورداعتماد باید IP واقعی را امن تنظیم کند**؛ وگرنه همه کاربران
ممکن است سهمیه IP یک proxy را شریک شوند. شکست محدودشده می‌تواند موقتاً ورود مشروع از همان
IP را هم مسدود کند. این لایه جای rate limit لبه، دفاع حمله توزیع‌شده، MFA یا تشخیص bot را نمی‌گیرد.
با تغییر SECRET_KEY bucketهای قبلی دیگر متناظر نیستند؛ این اثر را در برنامه key rotation لحاظ کنید.

پاک‌سازی روزانه:

```bash
python manage.py purge_login_buckets  # پیش‌فرض: قدیمی‌تر از ۲۴ ساعت
python manage.py clearsessions
```

بازه پاک‌سازی bucket نباید از پنجره فعال کوتاه‌تر باشد؛ command آن را کنترل می‌کند.
DB برنامه نباید به کاربران عادی اجازه reset یا حذف bucket بدهد.

## تاریخچه امنیتی و حریم خصوصی

`SecurityEvent` فقط نوع رخداد، کاربر و زمان را ثبت می‌کند؛ رمز، token، IP، نام و ایمیل ندارد.
رخدادها: login، logout، profile_updated، password_changed و sessions_revoked.
نوشتن پروفایل/رمز/نسخه نشست و رخداد مربوطه اتمیک است؛ failure ثبت رخداد تغییر را rollback می‌کند.
این تاریخچه، audit کامل IdP یا همه عملیات admin نیست: رخداد ورود/خروج در API جدید ثبت می‌شود؛
فرم‌های قدیمی صرفاً محدودیت ورود را به اشتراک می‌گذارند. لاگ شکست‌ها در همین مرحله به شمارنده
محدود شده تا وجود حساب یا داده حساس در یک تاریخچه عمومی افشا نشود.
این جدول WORM یا ضد‌دستکاری رمزنگاری‌شده نیست؛ سیاست نگهداری مستقل آن هنوز باید تعیین شود.

فیلدهای رمز write-only و frameهای حساس API/service در گزارش خطای production علامت‌گذاری شده‌اند.
با این حال لاگ‌کردن body/headerهای احراز هویت در proxy/APM ممنوع است؛ DEBUG هم در اینترنت خاموش باشد.

## نصب و سازگاری

```bash
python manage.py migrate
```

migration جدید فقط مدل‌های accounts را تغییر می‌دهد؛ تغییر destructive هویتی نداریم.
تغییر backend و الگوریتم hash نشست **نشست‌های نسخه قبلی را نامعتبر می‌کند**؛ کاربران باید
پس از این انتشار دوباره وارد شوند. خود رمزهای ذخیره‌شده معتبر می‌مانند.
`SECRET_KEY_FALLBACKS` برای hash نشست پشتیبانی و تست شده است.
قبل از انتشار، migration را به‌عنوان release job اجرا کنید، نه هم‌زمان با هر worker.

## عمداً خارج از این مرحله

- تأیید/تغییر ایمیل و بازیابی رمز با ایمیل. ثبت‌نام نام کاربری/رمز اکنون اضافه شده است.
- OIDC/SSO، اتصال شبکه اجتماعی، MFA و ورود بدون رمز.
- حذف/تعطیلی حساب، انتقال مالکیت سازمان‌ها و گردش‌کار پشتیبانی.
- فهرست دستگاه‌ها، بستن انتخابی یک نشست، اعلان ایمیلی امنیتی و UI.

هیچ IdP یا آدرس ایمیل تأییدشده‌ای انتخاب نشده است؛ برای کامل نشان‌دادن اپ، endpoint ناامن
برای این جریان‌ها اضافه نمی‌کنیم. توسعه عضویت و مجوز سازمانی بر اساس انتخاب تأییدشده انجام شده؛ سایر جریان‌ها با دستور بعدی توسعه داده می‌شوند.

## ثبت‌نام و شناسه زیرسرویس

POST register بدون نیاز به CSRF و با محدودیت DB تلاش، حساب عادی فعال می‌سازد؛ login جدا لازم است.
GET service-identities فقط نگاشت خود کاربر را می‌دهد، نه احراز هویت HiFlow. جزئیات، ورودی‌ها و
تغییر ایجاد سازمان در [راهنمای onboarding](onboarding-and-identities.md) آمده است.

## ثبت‌نام از دعوت

ثبت‌نام عمومی سه‌فیلدی تغییری نکرده و خودکار عضو سازمانی نمی‌شود. مسیر جداگانه
`/api/v1/invitations/register/` با دعوت معتبر، ساخت حساب و عضویت member همان سازمان را
اتمیک انجام می‌دهد؛ login خودکار ندارد و قواعد username/password همان register_user است.
مدرک ایمیل فقط در دعوت ایمیلیِ تحویل‌داده‌شده به مقصد قابل ایجاد است، نه تطبیق User.email.
[قرارداد کامل](invitation-onboarding.md).


## me و اتصال زنده

GET/PATCH هر دو alias me اکنون access read-only با مجوزهای مؤثر هر سازمان و نقش‌های
حاکمیتی/مدیریت سرویس دارند؛ مجوزهای محصول مستقل نیستند. خروجی login تغییر نکرده است.
WebSocket اعلان‌ها نشست/session_version و عضویت را هر سه ثانیه مجدد بررسی می‌کند؛ logout،
تغییر رمز، revoke و تعلیق در بازه بعدی اتصال را می‌بندند.
[قرارداد کامل](realtime-and-governance.md).


## استثنای صریح CSRF برای ورود و ثبت‌نام عمومی

طبق درخواست محصول، فقط POST /api/v1/accounts/login/ و POST /api/v1/accounts/register/
نیاز به CSRF ندارند؛ حتی با cookie نشست قبلی یا CSRF نامعتبر. bootstrap قبل از این دو لازم
نیست. ورود همچنان cookie/session و CSRF را می‌چرخاند و csrf_token جدید را برای عملیات
محافظت‌شدهٔ بعدی برمی‌گرداند؛ پاسخ ثبت‌نام تغییر نکرده و auto-login ندارد.

این تصمیم حفاظت CSRF و بررسی Origin ناشی از آن را برای همین دو endpoint حذف می‌کند؛
به‌ویژه خطر login CSRF/session swapping پذیرفته شده است. CORS باز نشده و cookieها همچنان
HttpOnly/SameSite و در production Secure هستند، اما CORS یا rate limit جایگزین حفاظت
login CSRF نیستند. محدودیت تلاش ورود/ثبت‌نام، اعتبارسنجی رمز، ورودی strict و no-store حفظ شده‌اند.
logout، ویرایش پروفایل، تغییر رمز، ابطال نشست، ساخت سازمان، اعلان‌ها، انتقال مالکیت، تمام
مسیرهای دعوت (از جمله invitations/register) و صفحات HTML /api-auth/login/ و admin همچنان
CSRF دارند. GET csrf حذف نشده است؛ Swagger و callerهای دیگر می‌توانند از آن استفاده کنند.


## کنترل متمرکز CSRF در settings و middleware

کنترل CSRF از decoratorهای API برداشته و در `config.csrf.PlatformCsrfViewMiddleware`
متمرکز شده است. این کلاس از middleware رسمی Django ارث می‌برد؛ بررسی token، Origin،
Referer، کوکی و چرخش همان پیاده‌سازی Django است. علت subclass آن است که DRF callbackها
را csrf_exempt می‌کند و SessionAuthentication تنها برای کاربر احرازهویت‌شده CSRF را بررسی
می‌کند؛ middleware معمول Django به‌تنهایی POST ناشناسِ API را پوشش نمی‌دهد.

پیکربندی فعلی در settings:

```python
MIDDLEWARE = [
    # ... SessionMiddleware باید پیش از CSRF باشد.
    "config.csrf.PlatformCsrfViewMiddleware",
    # ... به‌جای django.middleware.csrf.CsrfViewMiddleware، نه همراه آن.
]
API_CSRF_EXEMPT_VIEWS = {
    "apps.accounts.api.LoginView": ("POST",),
    "apps.accounts.api.RegisterView": ("POST",),
}
```

فقط دو استثنای قبلی محصول حفظ شده‌اند. برای الزام CSRF حتی روی login/register، mapping
را `{}` کنید؛ نیازی به تغییر viewها نیست. این استثنا با نام کامل کلاس و روش دقیق HTTP
است، نه پیشوند URL یا wildcard. هم middleware و هم OpenAPI از همین policy استفاده می‌کنند.
APIView جدید به‌صورت پیش‌فرض برای همه روش‌های unsafe محافظت می‌شود، حتی با AllowAny و
authentication_classes خالی. سیاست HTML/admin معمول Django تغییری نکرده؛ decorator
ensure_csrf_cookie در صفحه Swagger/دعوت فقط برای صدور cookie است، نه مجوز یا استثنای API.

SessionAuthentication استاندارد DRF حفظ شده و برای درخواست تأییدشده دوباره بررسی نمی‌کند؛
مسیر اصلی کنترل در middleware است. نبود/ترتیب اشتباه middleware یا پیکربندی نامعتبر استثناها
با system checkهای accounts.E003/E004 گزارش می‌شود. middleware ردکردن CSRF را قبل از view
انجام می‌دهد؛ ممکن است بدنه 403 از نوع HTML باشد و برای APIها no-store تنظیم می‌شود.
این جابه‌جایی نیاز به ارسال token توسط کلاینت را حذف نمی‌کند؛ فرانت‌اند هنوز برای عملیات
محافظت‌شده X-CSRFToken می‌فرستد، ترجیحاً از HTTP interceptor مشترک. CORS، Session و
کنترل Origin WebSocket عوض نشده‌اند.
