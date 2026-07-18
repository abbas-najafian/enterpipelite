<div dir="rtl" lang="fa">

# API keyها، consumerها و rotation

provider داخلی `api_key` یک consumer نام‌گذاری‌شده را از طریق یک consumer store نام‌گذاری‌شده authenticate می‌کند. این provider هرگز API key را به‌صورت plaintext ذخیره یا مقایسه نمی‌کند. key با استفاده از pepper مشخص‌شده توسط `pepper_env` به یک digest نسخه‌دار و domain-separated از نوع HMAC-SHA256 تبدیل می‌شود؛ شکل ذخیره‌شده شامل `v1:` و پس از آن hex حروف کوچک SHA-256 است.

## consumerهای مبتنی بر environment

environment store یک مقدار JSON را می‌خواند و هر زمان مقدار محیطی تغییر کند آن را دوباره بارگذاری می‌کند. pepper و مقدار JSON را در محیط deployment تنظیم کنید، نه در source مربوط به endpoint:

<div dir="ltr">

```text
ENTERPIPE_API_KEY_PEPPER=<long-random-secret>
PARTNER_CONSUMERS={"consumers":[{"id":"orders","display_name":"Orders service","enabled":true,"scopes":["orders:read","orders:write"],"roles":["partner"],"credentials":[{"id":"orders-key-1","digest":"v1:<digest>","status":"active"}]}]}
```

</div>

digest را در یک فرایند provisioning قابل اعتماد تولید کنید که raw key و pepper در آن در دسترس باشند. raw key را چاپ نکنید، commit نکنید و در snapshot مربوط به JSON قرار ندهید.

<div dir="ltr">

```python
from enterpipelite import api_key_digest

# Reads ENTERPIPE_API_KEY_PEPPER by default.
stored_digest = api_key_digest(raw_key)
```

</div>

ریشه JSON یا یک object به‌شکل `{"consumers": [...]}` است یا یک آرایه از consumerها. هر consumer دارای `id`، و در صورت نیاز `display_name`، `enabled`، `scopes`، `roles`، `metadata` و `credentials` است. هر credential دارای `id`، `digest`، و در صورت نیاز `scopes`، مقدارهای ISO-8601 برای `not_before`/`expires_at`، `metadata` و یکی از statusهای زیر است:

- `active` key را می‌پذیرد.
- `retiring` نیز key را می‌پذیرد و در زمان rotation یک بازه هم‌پوشانی فراهم می‌کند.
- `revoked` key را رد می‌کند.

scopeهای مؤثر یک credential برابر با اشتراک scopeهای consumer و credential است. اگر credential هیچ scopeی نداشته باشد، همه scopeهای consumer را به ارث می‌برد. consumerهای غیرفعال، credentialهای revoked، credentialهایی که زمان اعتبارشان هنوز شروع نشده و credentialهای منقضی‌شده رد می‌شوند.

store نام فیلدهای plaintext key، فیلدهای ناشناخته و شناسه‌ها یا digestهای تکراری consumer و credential را رد می‌کند. به این ترتیب خطاهای پیکربندی به‌صورت fail closed عمل می‌کنند.

## provider و endpoint

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/partner/orders", auth={"provider": "partner-keys", "scopes": ["orders:read"]})
async def orders(principal: Principal):
    return {"consumer": principal.consumer_id}

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {"type": "env", "consumers_env": "PARTNER_CONSUMERS"}
        },
        "auth_providers": {
            "partner-keys": {
                "type": "api_key",
                "store": "partners",
                "header": "X-API-Key",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
                "openapi_name": "PartnerApiKey",
            }
        },
    }
).build()
```

</div>

مقدار پیش‌فرض `header` برابر با `X-API-Key` است؛ `openapi_name` اختیاری است. credential مفقود یا نامعتبر یک `401 authentication_error` عمومی همراه با `WWW-Authenticate: ApiKey header="X-API-Key"` برمی‌گرداند، بدون اینکه مشخص کند consumer یا key پیدا شده است یا نه.

## Rotation

برای consumerی با snapshot مبتنی بر environment یا process-local:

1. یک raw key جدید از طریق کانالی امن صادر کنید و digest آن را با pepper فعلی محاسبه کنید.
2. یک credential جدید با وضعیت `active` اضافه کنید، یا آن را `active` کنید و credential فعلی را در وضعیت `retiring` نگه دارید.
3. به clientها فرصت دهید به key جدید منتقل شوند؛ credential IDها یا metadata مربوط به consumer را در سامانه audit خودتان monitor کنید و هرگز raw keyها را ثبت نکنید.
4. پس از پایان بازه هم‌پوشانی، credential قدیمی را `revoked` کنید.

هر دو key به همان consumer نگاشت می‌شوند و provider مربوط به API key از `consumer:<id>` به‌عنوان partition کش principal استفاده می‌کند. بنابراین entryهای امن response cache پس از rotation معمول key حفظ می‌شوند، بدون آنکه از مرز consumer عبور کنند.

تغییر pepper همه digestهای موجود را نامعتبر می‌کند. این تغییر را به‌عنوان یک migration جداگانه برنامه‌ریزی کنید: پیش از تغییر pepper، همه raw keyهای نگه‌داشته‌شده را دوباره digest کنید یا keyهای جایگزین صادر کنید.

## Redis consumer store

زمانی از Redis استفاده کنید که consumerها و credentialها به provisioning در runtime یا اشتراک میان چند process نیاز دارند:

<div dir="ltr">

```python
app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {
                "type": "redis",
                "url_env": "ENTERPIPE_REDIS_URL",
                "key_prefix": "enterpipelite:security:",
            }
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

`RedisConsumerStore` یک `MutableConsumerStore` است و متدهای تغییر داده در آن async هستند:

<div dir="ltr">

```python
await store.upsert_consumer(Consumer(...))
await store.put_credential(Credential(...))
await store.revoke_credential(credential_id)
```

</div>

این فراخوانی‌ها را در یک command یا سرویس مدیریتی async اجرا کنید، نه هنگام import ماژول. Redis هنگام افزودن، جایگزینی یا revoke شدن credential، digest index را به‌صورت atomic نگهداری می‌کند. URL مربوط به Redis را از طریق `url_env` پیکربندی و `enterpipelite[redis]` را نصب کنید.

قطعی Redis یک `503 auth_provider_unavailable` است، نه response مربوط به key نامعتبر. این رفتار مانع از آن می‌شود که خرابی identity store بی‌صدا به‌عنوان خطای authentication از سمت client در نظر گرفته شود.

</div>
