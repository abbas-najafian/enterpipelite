<div dir="rtl" lang="fa">

# مهاجرت پیکربندی plaintext مربوط به API key

در EnterPipeLite `1.0.0a2` مسیر قدیمی پیکربندی plaintext مربوط به API key حذف شده است. `ENTERPIPE_CLIENTS` و mapping مربوط به `auth` که دقیقاً یک provider نام‌گذاری‌شده را انتخاب نکند دیگر پشتیبانی نمی‌شوند. alias منسوخ‌شده و تک‌مقداری `providers=["name"]` در دوره مهاجرت 1.x همراه با warning پذیرفته می‌شود؛ کد جدید باید از `provider` مفرد استفاده کند. application باید پیش از upgrade از security provider و consumer store نام‌گذاری‌شده استفاده کند.

## شکل حذف‌شده

این environment variable یا declaration مربوط به endpoint را نگه ندارید:

<div dir="ltr">

```text
ENTERPIPE_CLIENTS=raw-key-one,raw-key-two
```

```python
@get("/orders", auth={"scopes": ["orders:read"]})
async def orders():
    return []
```

</div>

فرمت حذف‌شده credential قابل‌استفاده را در config به‌صورت plaintext نگه می‌داشت. پس از migration آن را از `.env`، manifestهای deployment، secret manager، variableهای CI و config تولیدشده حذف کنید.

## شکل الزامی

1. inventory مربوط به raw keyهای فعلی client را فقط در سامانه provisioning امن نگه دارید.
2. یک pepper طولانی و تصادفی در `ENTERPIPE_API_KEY_PEPPER` بسازید.
3. برای هر key که باید معتبر بماند `api_key_digest(raw_key)` را محاسبه کنید.
4. فقط metadata مربوط به consumer و digest نسخه‌دار را در environment store یا Redis consumer store نگه دارید.
5. یک provider نام‌گذاری‌شده از نوع `api_key` تعریف کنید و همه endpointهای محافظت‌شده را با `provider` تک‌مقداری به آن ارجاع دهید.
6. پیش از upgrade runtime به `1.0.0a2`، config مربوط به named provider را deploy و test کنید.

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get

@get("/orders", auth={"provider": "partner-keys", "scopes": ["orders:read"]})
async def orders():
    return []

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {"type": "environment", "consumers_env": "PARTNER_CONSUMERS"}
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
            }
        },
    }
).build()
```

</div>

یک document حداقلی برای `PARTNER_CONSUMERS`:

<div dir="ltr">

```json
{
  "consumers": [
    {
      "id": "orders-client",
      "enabled": true,
      "scopes": ["orders:read"],
      "credentials": [
        {"id": "orders-client-key-1", "digest": "v1:<digest>", "status": "active"}
      ]
    }
  ]
}
```

</div>

client می‌تواند همان raw value قبلی را در `X-API-Key` ارسال کند؛ فقط storage سمت server تغییر می‌کند. برای جایگزینی اجباری، credential دوم را اضافه کنید، credential قدیمی را برای بازه هم‌پوشانی محدود در وضعیت `retiring` نگه دارید و سپس revoke کنید. جزئیات در [API keyها، consumerها و rotation](api-keys.md) آمده است.

## بررسی‌های upgrade

- همه deployment configها را برای `ENTERPIPE_CLIENTS` جست‌وجو و تمام occurrenceها را حذف کنید.
- decoratorهای endpoint را برای `auth={...}` بدون `provider` و کلید حذف‌شده `providers` بررسی کنید.
- هنگام build شدن app وجود همه providerها و storeهای referenced را تأیید کنید.
- `401 authentication_error`، `403 authorization_error`، security schemeهای OpenAPI، enforcement مربوط به scope/role و injection مربوط به principal را test کنید.
- consumer-isolated بودن response cache احراز هویت‌شده را تأیید کنید. partition کش consumer هنگام credential rotation پایدار می‌ماند.
- raw key، pepper، secret مربوط به JWT یا credential مربوط به Redis را در source یا decorator metadata قرار ندهید.

برای مدل componentها به [امنیت](security.md) و هنگام جایگزینی API key با bearer token به [JWT/OIDC](jwt-oidc.md) مراجعه کنید.

</div>
