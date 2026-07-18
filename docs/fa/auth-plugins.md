<div dir="rtl" lang="fa">

# pluginهای امنیتی

extensionهای امنیتی از pluginهای datasource جدا هستند. EnterPipeLite هنگام پیکربندی امنیت، سه گروه entry point را discover می‌کند:

| مؤلفه | گروه entry point | قرارداد factory |
| --- | --- | --- |
| Consumer store | `enterpipelite.consumer_stores` | `create_store(name, config) -> ConsumerStore` |
| Auth provider | `enterpipelite.auth_providers` | `create_provider(name, config[, stores]) -> AuthProvider` |
| Rate limiter | `enterpipelite.rate_limiters` | `create_limiter(name, config) -> RateLimiter` |

یک entry point می‌تواند مستقیماً یک factory callable یا module/objectی را load کند که method نام‌گذاری‌شده factory را ارائه می‌کند. نام typeها به lowercase تبدیل می‌شود. نام‌های داخلی محافظت می‌شوند؛ بنابراین plugin نمی‌تواند در محل مربوطه نام‌های `api_key`، `jwt`، `oidc`/`oauth2`، `env`/`environment`، `redis` یا `in_memory`/`memory` را override کند.

## metadata مربوط به package

<div dir="ltr">

```toml
[project.entry-points."enterpipelite.auth_providers"]
signed-request = "my_security.auth:create_provider"

[project.entry-points."enterpipelite.consumer_stores"]
partner-db = "my_security.store:create_store"

[project.entry-points."enterpipelite.rate_limiters"]
sliding-window = "my_security.limits:create_limiter"
```

</div>

app به‌صورت پیش‌فرض entry pointها را discover می‌کند. فقط زمانی `include_security_entry_points=False` را روی `EnterPipeApp` تنظیم کنید که discovery باید غیرفعال شود، برای مثال در یک محیط test کاملاً کنترل‌شده.

## قرارداد auth provider

<div dir="ltr">

```python
from collections.abc import Mapping
from fastapi import Request

from enterpipelite.security import AuthRequirement, Principal
from enterpipelite.security.auth.base import AuthProvider

class SignedRequestProvider(AuthProvider):
    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        # Return None only when this provider's credentials are absent.
        # Raise AuthenticationError for present but invalid credentials.
        return Principal(subject="subject", provider=self.name, scopes={"orders:read"})

    async def authorize(self, principal: Principal, requirement: AuthRequirement) -> bool:
        return True

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": "SignedRequest"}


def create_provider(name: str, config: Mapping[str, object]) -> AuthProvider:
    return SignedRequestProvider(name)
```

</div>

یک auth factory می‌تواند آرگومان سوم `stores` یعنی registry پیکربندی‌شده consumer store را نیز بپذیرد. EnterPipeLite سازگاری با auth factoryهای دوآرگومانی را حفظ می‌کند. manager پس از authentication بررسی مشترک scope و role را انجام می‌دهد و سپس `authorize` را فراخوانی می‌کند. زمانی که یک provider باید در OpenAPI نمایش داده شود، `openapi_definition()` را برای برگرداندن `AuthOpenAPIDefinition` پیاده‌سازی کنید و در صورت نیاز `capabilities` را override کنید.

## قراردادهای store و limiter

یک consumer store، methodهای asynchronous با نام‌های `get_consumer(consumer_id)` و `get_credential(kind, identifier)` را پیاده‌سازی می‌کند. یک store قابل نوشتن باید از `MutableConsumerStore` ارث ببرد و برای provisioning و rotation، `upsert_consumer`، `put_credential` و `revoke_credential` را پیاده‌سازی کند.

یک limiter، method asynchronous با signature برابر با `check(RateLimitRequest) -> RateLimitDecision` را پیاده‌سازی می‌کند. decision باید مشخص کند request مجاز است یا نه و limit، requestهای باقی‌مانده، زمان reset و headerهای اختیاری را ارائه کند. زمانی که service پشتیبان قادر به اجرای policy نیست، `RateLimiterUnavailableError` را raise کنید تا requestها به‌صورت fail closed با `503` پاسخ داده شوند.

## پیکربندی یک plugin

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp

app = EnterPipeApp(
    security_config={
        "stores": {"partners": {"type": "partner-db", "dsn_env": "PARTNER_DSN"}},
        "auth_providers": {
            "signed": {"type": "signed-request", "store": "partners"}
        },
        "rate_limiters": {"fair": {"type": "sliding-window", "url_env": "REDIS_URL"}},
    }
).build()
```

</div>

`type` مربوط به entry point یک factory را مشخص می‌کند، نه یک instance یکتا را. همان factory می‌تواند برای چند entry با نام‌های متفاوت در `auth_providers` و settingهای مستقل استفاده شود. endpointهای مختلف می‌توانند این نام‌ها را مستقل انتخاب کنند، اما هر endpoint حداکثر یک provider انتخاب می‌کند.

factoryها باید settingهای non-secret خود را اعتبارسنجی کنند و secretها را از متغیرهای محیطی نام‌گذاری‌شده بگیرند. مؤلفه‌های امنیتی یک lifecycle تنبل و concurrency-safe دارند: `ensure_connected()` در نخستین استفاده اجرا می‌شود و `EnterPipeApp` در زمان shutdown مؤلفه‌ها را به‌ترتیب معکوس وابستگی می‌بندد. برای اتصال همه storeها، providerها و limiterهای پیکربندی‌شده در زمان startup، مقدار `eager_security=True` را تنظیم کنید.

برای pluginهای datasource/resource به [نوشتن pluginهای datasource](plugins.md) و برای پیکربندی providerهای داخلی به [امنیت](security.md) مراجعه کنید.

</div>
