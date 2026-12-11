# دسته‌های اعلان و تیکت یک‌بارمصرف WebSocket

این سند، قرارداد جدید افزوده‌شده به [اعلان زنده](realtime-and-governance.md) است.
هیچ اتصال RabbitMQ از مرورگر، JWT عمومی یا تغییر CORS/SSO در این تغییر وجود ندارد.

## GET دسته‌ها

```http
GET /api/v1/organizations/{organization_id}/notifications/categories/
```

ورود و عضویت فعال همان سازمان لازم است؛ staff/superuser bypass ندارد. پاسخ ثابت و کوچک
بدون pagination، no-store و بدون side effect است. query parameter پذیرفته نمی‌شود (400).

```json
{
  "categories": [
    {
      "code": "official_notice",
      "label": "ابلاغیه",
      "mandatory": true,
      "priority": "high",
      "pinned_until_read": true,
      "supports_read_receipts": true,
      "internal_only": false,
      "send_permission": "notices.send",
      "can_send_to_organization": true
    },
    {
      "code": "activity",
      "label": "اعلان عادی",
      "mandatory": false,
      "priority": "normal",
      "pinned_until_read": false,
      "supports_read_receipts": false,
      "internal_only": false,
      "send_permission": "notifications.send",
      "can_send_to_organization": true
    },
    {
      "code": "administrative",
      "label": "اعلان سیستمی",
      "mandatory": true,
      "priority": "normal",
      "pinned_until_read": false,
      "supports_read_receipts": false,
      "internal_only": true,
      "send_permission": null,
      "can_send_to_organization": false
    }
  ]
}
```

مثال بالا برای دارنده هر دو مجوز ارسال سازمانی است. can_send_to_organization با role/override
فعلی محاسبه می‌شود، نه صرفاً نقش اسمی. تمام دسته‌ها حتی برای گیرنده معمولی برمی‌گردند، اما
bool ارسال او می‌تواند false باشد. این فیلد مجوز scope مستقل مدیریت محصول را خلاصه نمی‌کند؛
برای ارسال سرویس، managed_service_ids و قواعد scope همان API را لحاظ کنید. administrative
برای ارسال داخلی مورداعتماد است و در dropdown انتشار عادی کاربر قابل انتخاب نیست.
این metadata تضمین دسترسی گزارش به یک publication دلخواه نیست؛ API گزارش مجوز را مجدد می‌سنجد.

## POST صدور تیکت

```http
POST /api/v1/organizations/{organization_id}/notifications/ws-ticket/
Content-Type: application/json
X-CSRFToken: <current-token>
Cookie: <browser-session-cookie>

{}
```

پاسخ **201** و no-store:

```json
{
  "ticket": "<single-use-opaque-secret>",
  "expires_in": 30,
  "expires_at": "<UTC expiry timestamp>",
  "websocket_path": "/ws/v1/organizations/<organization_id>/notifications/",
  "subprotocol": "notifications.ticket.v1"
}
```

- فقط DB-backed session معتبر و عضویت فعال؛ احراز هویت صرفاً با force-auth، Basic/Bearer یا
  نام کاربر داخل body کافی نیست. هدف همیشه همان کاربر جاری و سازمان URL است.
- بدنه فقط {} یا خالی؛ فیلد اضافه مثل recipient_id/user_id/origin پذیرفته نمی‌شود.
- CSRF از middleware مرکزی اعمال می‌شود؛ استثنای login/register این endpoint را معاف نمی‌کند.
- ۱۲۰ تلاش صدور برای هر کاربر در پنجره onboarding (یک ساعت پیش‌فرض)، مستقل از بودجه ارسال
  اعلان؛ ورودی نامعتبر هم هزینه دارد. 429 دارای Retry-After است. این سقف جایگزین rate limit لبه نیست.
- تیکت ۲۵۶بیت تصادفی، فقط digest در DB، یک‌بارمصرف اتمیک و اعتبار ۳۰ ثانیه پیش‌فرض دارد.
- به نشست صادرکننده، کاربر، سازمان و Origin دقیق مقید است. با logout/انقضا/تغییر رمز یا
  session_version یا تعلیق/غیرفعال‌سازی، قابل استفاده نیست؛ backend نشست DB الزامی است.
- Origin از header درخواست یا در نبود آن scheme/Host معتبر درخواست گرفته می‌شود؛ پس پراکسی
  TLS و Host باید درست تنظیم شوند. هیچ origin دلخواهی در body پذیرفته نمی‌شود.
- policy همان هم‌مبدأ قبلی است؛ API ticket به‌تنهایی اتصال از دامنه/پورت دیگر را مجاز نمی‌کند.
  تیکت وسیله دورزدن CORS/Origin نیست. ارتباط فرانت مستقل هنوز به proxy/BFF هم‌مبدأ یا طراحی
  صریح آتی cross-origin نیاز دارد.

## پروتکل WebSocket تیکتی

برای سازگاری، اتصال قبلی بدون subprotocol همچنان cookie-auth است. برای استفاده از تیکت،
حتماً **فقط** subprotocol `notifications.ticket.v1` را پیشنهاد کنید. این حالت حتی با cookie معتبر،
خودکار وارد نمی‌شود و قبل از تیکت داده‌ای دریافت نمی‌کند. subprotocol ناشناخته رد می‌شود.

اولین پیام حداکثر ظرف ۵ ثانیه:

```json
{"type":"authenticate","ticket":"<issued-secret>"}
```

پیام باید فقط همین دو فیلد داشته باشد و کمتر یا مساوی ۱۰۲۴ بایت باشد. بعد از تأیید، همان
`notifications.resync` قبلی می‌آید و سپس `notifications.changed` در زمان تغییر وضعیت صندوق.
وجود ticket mode یعنی WebSocket به ارسال cookie توسط مرورگر متکی نیست، ولی نشست صادرکننده
هنوز مرجع اعتبار آن است و در طول اتصال، هر بازه بررسی دوباره کنترل می‌شود.
پس از احراز هویت، پیام اضافی کلاینت مثل mark_read یا subscribe مجاز نیست؛ همان API read را مصرف کنید.

```javascript
async function openNotificationSocket(organizationId, csrfToken) {
  const response = await fetch(
    `/api/v1/organizations/${organizationId}/notifications/ws-ticket/`,
    {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: '{}',
      cache: 'no-store',
    }
  );
  if (!response.ok) throw new Error(`Ticket request failed: ${response.status}`);
  const auth = await response.json();
  const url = new URL(auth.websocket_path, location.origin);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const socket = new WebSocket(url, auth.subprotocol);
  socket.onopen = () => {
    socket.send(JSON.stringify({ type: 'authenticate', ticket: auth.ticket }));
    delete auth.ticket; // دیگر نگه ندارید؛ برای reconnect تیکت جدید لازم است.
  };
  socket.onmessage = ({data}) => {
    const event = JSON.parse(data);
    if (['notifications.resync', 'notifications.changed'].includes(event.type)) {
      refreshInboxAndCount(); // در UI با debounce و کنترل خطا پیاده شود.
    }
  };
  // خطا/close/cleanup/reconnect با backoff سقف‌دار و jitter باید در lifecycle UI اضافه شوند.
  // auth، ticket و پیام authenticate را در console/telemetry ذخیره نکنید.
  return socket;
}
```

در reconnect هر بار POST جدید؛ تیکت قدیمی قابل retry برای اتصال دوم نیست. اگر اتصال بعد از
مصرف تیکت قطع شود، مصرف برنمی‌گردد. تیکت را در URL، localStorage، analytics یا log قرار ندهید.
خطاهای تیکت نامعتبر/منقضی/مصرف‌شده با جزئیات متمایز افشا نمی‌شوند.

| close code | معنی |
| --- | --- |
| 4403 | تیکت/نشست/عضویت/Origin نامعتبر؛ بدون افشای علت جزئی |
| 4408 | تیکت در مهلت احراز هویت ارسال نشد |
| 4400 | subprotocol یا شکل پیام نامعتبر/پیام پس از احراز هویت |
| 1009 | پیام اولیه بیش از سقف |
| 1011 | خطای داخلی؛ کلاینت هیچ traceback دریافت نمی‌کند |
| 4000 | چرخه عمر اتصال تمام شده؛ با تیکت جدید reconnect کنید |

پذیرش handshake در ticket mode به معنی احراز هویت موفق نیست؛ منتظر resync بمانید.
دریافت اعلان هنوز proof خواندن نیست و هیچ تغییر حقوقی در read receipts ایجاد نشده است.
دیتابیس-sampling سه‌ثانیه‌ای فعلی، HTTP inbox و نقش RabbitMQ عوض نشده‌اند.

## تنظیمات، migration و نگهداری

```python
NOTIFICATION_WS_TICKET_TTL_SECONDS = 30  # 1..120
NOTIFICATION_WS_AUTH_TIMEOUT_SECONDS = 5  # 1..30
NOTIFICATION_WS_TICKET_USER_LIMIT = 120  # 1..10000
```

system checkهای accounts.E005/E006 مقادیر نامعتبر و SESSION_ENGINE غیر DB را گزارش می‌دهند.
قبل deploy، migration `notifications/0005_websocketticket` را پس از backup اجرا کنید. داده قبلی
اعلان/خواندن تغییر نمی‌کند. rollback این جدول همه تیکت‌های صادرشده را از اعتبار می‌اندازد؛
قبل downgrade صدور را متوقف و اتصال‌های ticket-mode را drain/ببندید و کلاینت را هماهنگ کنید.

پاک‌سازی دوره‌ای یک batch محدود از تیکت‌های مصرف‌شده یا منقضی:

```bash
python manage.py purge_ws_tickets --limit 1000
```

کلید نشست فقط به‌صورت FK به Session موجود ارجاع می‌شود، در پاسخ نیست. logout که ردیف نشست
را حذف کند، تیکت‌هایش نیز cascade حذف می‌شوند. purge تیکت مصرف‌شده، اتصال احرازهویت‌شده را
نمی‌بندد؛ بررسی نشست زنده همچنان ادامه دارد. تیکت/محتوا در Audit یا Outbox کپی نمی‌شود و
credential مورداعتماد هیچ زیرسرویسی صادر نمی‌شود.

اتصال‌های ناشناسِ منتظر ticket به محافظت لبه در برابر تعداد اتصال/handshake flood نیاز دارند؛
مهلت پنج‌ثانیه‌ای و سقف پیام در اپ جایگزین ظرفیت‌سنجی و محدودیت فریم/اتصال در سرور و proxy نیستند.
این تحویل UI جدید، CORS آزاد، آزمون بار یا تأیید مرورگر/proxy production را ادعا نمی‌کند.


این دو مسیر، سطح HTTP پروژه را به **۶۲ مسیر / ۷۵ عملیات** می‌رسانند؛ در Swagger عمومی
`/api/docs` ثبت شده‌اند. قرارداد پیام‌های WebSocket خارج از OpenAPI است. رد قبل از پذیرش
handshake در مرورگر ممکن است به‌صورت خطای عمومی/1006 دیده شود، نه close frame با کد
داخلی 4403؛ کلاینت باید شکست اتصال را هم مدیریت کند، نه فقط کدهای close پس از پذیرش.
