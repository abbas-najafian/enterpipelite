<div dir="rtl" lang="fa">

# توکن‌های Bearer مبتنی بر JWT و OIDC

providerهای JWT و OIDC اعتبارسنج‌های resource server هستند. آن‌ها credential از نوع HTTP `Authorization: Bearer <token>` را می‌پذیرند، token را اعتبارسنجی می‌کنند و یک `Principal` تزریق می‌کنند. این providerها browser login، authorization-code flow، redirect callback، token issuance، refresh-token exchange یا client-secret authentication را پیاده‌سازی نمی‌کنند. این flowها را به identity provider یا یک client application اختصاصی بسپارید.

وابستگی اختیاری verifier را نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[security]
```

</div>

هر دو provider به یک allowlist صریح در `algorithms` نیاز دارند. آن‌ها signature و claimهای زمانی استاندارد JWT را اعتبارسنجی می‌کنند و هر زمان issuer/audience پیکربندی شده یا الزامی باشد، آن‌ها را نیز اعتبارسنجی می‌کنند. به‌صورت پیش‌فرض scopeها از `scope` و `scp` جمع‌آوری می‌شوند؛ برای تغییر این فهرست از `scope_claims` استفاده کنید. `consumer_claim` می‌تواند یک claim مربوط به token را برای rate limitهای مبتنی بر consumer به `Principal.consumer_id` نگاشت کند.

## JWT با key ثابت

یک JWT provider دقیقاً یکی از sourceهای key شامل `verification_key_env`، `secret_env` یا JWKS (`jwks_url` یا `jwks_url_env`) را پیکربندی می‌کند. دو فیلد نخست نام متغیرهای محیطی را مشخص می‌کنند و به‌ترتیب برای public verification key یا symmetric secret مناسب هستند.

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/me", auth={"provider": "access-token", "scopes": ["profile:read"]})
async def me(principal: Principal):
    return {"subject": principal.subject}

app = EnterPipeApp(
    security_config={
        "auth_providers": {
            "access-token": {
                "type": "jwt",
                "algorithms": ["RS256"],
                "verification_key_env": "ACCESS_TOKEN_PUBLIC_KEY",
                "issuer_env": "ACCESS_TOKEN_ISSUER",
                "audiences_env": "ACCESS_TOKEN_AUDIENCES",
                "consumer_claim": "tenant_id",
                "scheme_name": "AccessToken",
            }
        }
    }
).build()
```

</div>

اگر `issuer` secret نیست، می‌توان آن را مستقیم یا از طریق `issuer_env` ارائه کرد. به همین ترتیب، یکی از `audiences` یا `audiences_env` را استفاده کنید؛ هر دو شکل یک option را هم‌زمان ارائه نکنید.

## JWT مبتنی بر JWKS و rotation کلید

برای issuerی که یک سند JWKS ارائه می‌کند، به‌جای key ثابت URL آن را پیکربندی کنید:

<div dir="ltr">

```python
security_config = {
    "auth_providers": {
        "access-token": {
            "type": "jwt",
            "algorithms": ["RS256"],
            "jwks_url_env": "ACCESS_TOKEN_JWKS_URL",
            "issuer_env": "ACCESS_TOKEN_ISSUER",
            "audiences": ["orders-api"],
            "jwks_ttl_seconds": 300,
            "request_timeout_seconds": 10,
        }
    }
}
```

</div>

keyهای JWKS به‌صورت پیش‌فرض 300 ثانیه cache می‌شوند. یک `kid` ناشناخته باعث یک‌بار refresh می‌شود تا rotation معمول key توسط issuer پیش از انقضای TTL اعمال شود. خرابی‌های زیرساختی مربوط به retrieval یا validation مقدار `503 auth_provider_unavailable` برمی‌گردانند؛ tokenهای malformed، منقضی‌شده، دارای issuer یا audience اشتباه، یا دارای algorithm غیرمجاز یک `401` `authentication_error` عمومی همراه با `WWW-Authenticate: Bearer error="invalid_token"` برمی‌گردانند.

## OIDC discovery

OIDC اطلاعات issuer و JWKS را از OpenID Connect discovery به‌دست می‌آورد. دقیقاً یکی از `discovery_url` یا `discovery_url_env`، یکی از `audiences` یا `audiences_env` و یک allowlist صریح برای algorithm لازم است.

<div dir="ltr">

```python
security_config = {
    "auth_providers": {
        "company-oidc": {
            "type": "oidc",
            "discovery_url_env": "COMPANY_OIDC_DISCOVERY_URL",
            "audiences": ["orders-api"],
            "algorithms": ["RS256"],
            "scope_claims": ["scope", "scp"],
            "discovery_ttl_seconds": 300,
            "jwks_ttl_seconds": 300,
        }
    }
}
```

</div>

`oauth2` یک alias برای type داخلی `oidc` است. OIDC discovery، issuer اعلام‌شده و URL اعلام‌شده برای JWKS باید از HTTPS استفاده کنند. `allow_insecure_http: true` فقط برای محیط‌های local/test کنترل‌شده وجود دارد و نباید در deploymentها استفاده شود. سندهای discovery و JWKS cache می‌شوند؛ یک `kid` ناشناخته JWKS را یک‌بار refresh می‌کند.

## requirementهای endpoint و OpenAPI

<div dir="ltr">

```python
@get(
    "/reports",
    auth={"provider": "company-oidc", "scopes": ["reports:read"], "roles": ["analyst"]},
)
async def reports(principal: Principal):
    return {"subject": principal.subject}
```

</div>

همه scopeها و roleهای فهرست‌شده الزامی هستند. roleهای JWT و OIDC خالی هستند، مگر آنکه یک provider سفارشی آن‌ها را اضافه کند؛ بنابراین برای providerهای داخلی JWT/OIDC role requirement تعریف نکنید، مگر اینکه این رفتار را خودتان فراهم کرده باشید.

providerهای JWT یک security scheme از نوع HTTP Bearer با `bearerFormat: JWT` منتشر می‌کنند. providerهای OIDC یک scheme از نوع `openIdConnect` منتشر می‌کنند که URL آن برابر با discovery URL پیکربندی‌شده است؛ تولید OpenAPI، metadata مربوط به discovery را fetch نمی‌کند. برای رفتار مشترک خطاها به [امنیت](security.md) و برای زمانی که claimهای token به منطق authorization سفارشی نیاز دارند به [providerهای سفارشی](auth-plugins.md) مراجعه کنید.

</div>
