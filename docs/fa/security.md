<div dir="rtl" lang="fa">

# امنیت

امنیت EnterPipeLite به‌صورت مؤلفه‌های نام‌گذاری‌شده پیکربندی می‌شود: consumer storeها رکوردهای API key را نگه می‌دارند، auth providerها یک `Principal` می‌سازند و rate limiterها policyهای endpoint را اعمال می‌کنند. decoratorهای endpoint با نام به provider یا limiter ارجاع می‌دهند؛ secretها و مقدارهای runtime در متغیرهای محیطی باقی می‌مانند.

در صورت نیاز، پشتیبانی JWT/OIDC را نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[security]
```

</div>

هنگام استفاده از Redis consumer store یا limitهای توزیع‌شده، پشتیبانی Redis را جداگانه نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[redis]
```

</div>

## پیکربندی مؤلفه‌های نام‌گذاری‌شده

یک mapping سازگار با JSON را به `EnterPipeApp(security_config=...)` بدهید، یا همان JSON را از طریق `ENTERPIPE_SECURITY` ارائه کنید. به‌جای آن، `ENTERPIPE_SECURITY_FILE` می‌تواند نام یک فایل JSON را مشخص کند. پیکربندی، فیلدهای inline رزروشده با نام‌های `secret`، `pepper`، `api_key`، `api-key`، `apikey`، `client_secret` و `private_key` را رد می‌کند؛ به‌جای آن از یک فیلد `*_env` استفاده کنید که نام متغیر محیطی را مشخص می‌کند. plugin سفارشی باید همین قانون را برای نام‌های secret-bearing دیگری که تعریف می‌کند اعمال کند.

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, Principal, get

@get(
    "/orders",
    auth={"provider": "partner-keys", "scopes": ["orders:read"]},
    rate_limit={"requests": 60, "window_seconds": 60, "limiter": "local"},
)
async def list_orders(principal: Principal):
    return {"consumer": principal.consumer_id, "orders": []}

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {
                "type": "environment",
                "consumers_env": "PARTNER_CONSUMERS",
            }
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
            }
        },
        "rate_limiters": {"local": {"type": "in_memory"}},
    }
).build()
```

</div>

وقتی handler پارامتری با نام `principal` یا annotation برابر با `Principal` داشته باشد، `Principal` تزریق می‌شود؛ این پارامتر در OpenAPI به‌عنوان ورودی request نمایش داده نمی‌شود. principal همچنین از طریق request context به operation callbackها و resource providerها می‌رسد.

یک application می‌تواند چند auth provider نام‌گذاری‌شده تعریف کند؛ حتی چند instance با `type` یکسان. کلید config نام instance است و `type` factory قابل استفاده مجدد را انتخاب می‌کند. endpointهای مختلف می‌توانند instanceهای متفاوتی را انتخاب کنند، اما هر endpoint حداکثر یک provider را با `auth={"provider": "name"}` انتخاب می‌کند. برای endpoint عمومی، `auth` را حذف کنید.

در دوره مهاجرت 1.x، شکل تک‌عضوی `providers=["name"]` با deprecation warning پذیرفته می‌شود. فهرست خالی یا چندعضوی نامعتبر است و EnterPipeLite در یک endpoint میان providerها fallback نمی‌کند. فقط زمانی از `optional: true` استفاده کنید که endpoint در صورت غیبت credential بتواند request anonymous را امن پاسخ دهد؛ credential نامعتبر همچنان `401` برمی‌گرداند.

## رفتار request

چرخه اجرا شامل authentication، rate limiting، validation، caching، operationها و اجرای handler است. بنابراین response کش‌شده نیز همچنان authenticate می‌شود و در rate limit مربوط به endpoint محاسبه می‌شود. کلیدهای response cache احرازشده، partition کش principal را در بر می‌گیرند تا response کش‌شده یک principal به principal دیگری ارائه نشود.

خطاهای امنیتی از envelope معمول response استفاده می‌کنند:

<div dir="ltr">

```json
{
  "success": false,
  "status_code": 401,
  "data": null,
  "error": {"code": "authentication_error", "message": "Authentication credentials are missing or invalid"},
  "meta": {"execution_time_ms": 1.23}
}
```

</div>

نتیجه‌های معمول عبارت‌اند از:

- `401 authentication_error` برای credentialهای مفقود یا نامعتبر، همراه با challenge مربوط به provider در `WWW-Authenticate`.
- `403 authorization_error` زمانی که principal احرازشده scopeها یا roleهای لازم را ندارد.
- `429 rate_limit_exceeded` همراه با headerهای `RateLimit-*` و در صورت کاربرد `Retry-After`.
- `503 auth_provider_unavailable` یا `rate_limiter_unavailable` زمانی که یک وابستگی امنیتی remote قابل استفاده نیست.
- `500 security_configuration_error` برای پیکربندی نامعتبر یا نبودن یک مؤلفه نام‌گذاری‌شده.

## OpenAPI

providerهایی که تعریف OpenAPI ارائه می‌کنند، scheme خود را به `components.securitySchemes` اضافه می‌کنند. API keyها از scheme نوع OpenAPI `apiKey` در header استفاده می‌کنند، JWT از HTTP Bearer/JWT و OIDC از `openIdConnect` استفاده می‌کند. routeهای محافظت‌شده responseهای `401` و `403` را مستند می‌کنند؛ routeهای دارای limit نیز `429` و `503` را مستند می‌کنند. routeها همچنین scopeها/roleهای لازم و metadata مربوط به rate limit را از طریق extensionهای `x-enterpipe-*` ارائه می‌کنند.

## راهنماها

- [API keyها، consumerها و rotation](api-keys.md)
- [توکن‌های Bearer مبتنی بر JWT و OIDC](jwt-oidc.md)
- [Rate limiting](rate-limiting.md)
- [pluginهای سفارشی auth، store و limiter](auth-plugins.md)
- [مهاجرت پیکربندی legacy مربوط به API key](security-migration.md)

</div>
