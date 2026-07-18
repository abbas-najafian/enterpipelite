<div dir="rtl" lang="fa">

# ساخت datasource plugin

یک datasource plugin یک `ResourceProvider` نام‌گذاری‌شده است که `ResourceOperation`ها را اجرا می‌کند. دیتابیس، Web API، Redis cache provider داخلی، Kafka، log، Sentry و integrationهای آینده همگی باید همین قرارداد مشترک را رعایت کنند و با همان block واحد `resources` به app معرفی شوند.

## اسکلت Provider

<div dir="ltr">

```python
from collections.abc import Mapping
from typing import Any

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation, ResourceProvider

class MyProvider(ResourceProvider):
    def validate_operation(self, operation: ResourceOperation) -> None:
        if operation.action not in {"read", "write"}:
            raise ResourceConfigurationError("Unsupported MyProvider action")

    async def connect(self) -> None:
        ...  # ساخت pool/client به‌صورت lazy

    async def close(self) -> None:
        ...  # بستن pool/client
        await super().close()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        await self.ensure_connected()
        try:
            ...
        except Exception as exc:
            raise ResourceError("My provider operation failed") from exc
```

</div>

`validate_operation()` hook پیکربندی provider در زمان build است. EnterPipeLite هنگام build شدن app و پیش از هر connection یا اجرای request آن را برای operationهای تعریف‌شده در decorator فراخوانی می‌کند. actionهای پشتیبانی‌شده، نام پارامترهای لازم، فیلدهای mutually exclusive و سایر بررسی‌هایی را که بدون secret یا network ممکن‌اند در این hook validate کنید. برای config نامعتبر `ResourceConfigurationError` با جزئیات امن بدهید. خواندن credential، دسترسی runtime به فایل یا network و validation مقدارهای map‌شده request باید در `execute()` بماند؛ این hook نباید به سیستم خارجی connect شود یا secret را آشکار کند.

## Entry point

packageهای plugin می‌توانند یک factory معرفی کنند:

<div dir="ltr">

```python
def create_provider(name: str, config: Mapping[str, Any]) -> MyProvider:
    return MyProvider(name, ...)

plugin = create_provider
```

</div>

`pyproject.toml`:

<div dir="ltr">

```toml
[project.entry-points."enterpipelite.resource_providers"]
myprovider = "my_package.provider:plugin"
```

</div>

## پیکربندی app

کاربر plugin را با افزودن یک resource که `type` آن با نام entry point یکی است فعال می‌کند:

<div dir="ltr">

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "events": {
                "type": "myprovider",
                "client_config_env": "EVENTS_CONFIG",
            }
        }
    }
).build()
```

</div>

برای providerها top-level section جداگانه نسازید؛ همه integrationها از همان block واحد `resources` استفاده می‌کنند.

## Redis cache provider داخلی

کش پاسخ مبتنی بر Redis به‌عنوان یک پیاده‌سازی داخلی از `CacheProvider` در دسترس است. extra مربوط به Redis را نصب کنید و فقط نام environment variable حاوی URL Redis را در config قرار دهید:

<div dir="ltr">

```bash
python -m pip install -e .[redis]
```

</div>

<div dir="ltr">

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "response_cache": {
                "type": "redis_cache",
                "url_env": "ENTERPIPE_REDIS_URL",
                "ttl_seconds": 60,
            }
        }
    }
).build()
```

</div>

Decoratorهای endpoint همان metadata قبلی cache را استفاده می‌کنند؛ برای مثال `cache={"provider": "response_cache", "ttl": 30}`. مقدارهای cache در Redis به‌صورت JSON ذخیره می‌شوند و عملیات `clear()` فقط کلیدهای زیر prefix تنظیم‌شده provider را حذف می‌کند.

## Redis و Kafka به‌عنوان data source داخلی

وقتی Redis یک data source عمومی برای operationهای endpoint است از `redis_data` یا `redis_datasource` استفاده کنید. وقتی Redis برای response cache است از `redis_cache` استفاده کنید. alias قدیمی `redis` برای سازگاری همچنان cache-compatible باقی می‌ماند، مگر اینکه `mode: "datasource"` تنظیم شود.

برای publish event و bounded read از Kafka از `kafka` استفاده کنید. config مربوط به Kafka فقط نام env varهایی مانند `bootstrap_servers_env`, `sasl_username_env` و `sasl_password_env` را نگه می‌دارد؛ credential واقعی را در source قرار ندهید.

callbackهای `before` و `after` در سطح operation یک pipeline کوچک دور فراخوانی data source می‌سازند. این callbackها می‌توانند قبل از اجرا پارامترهای map‌شده provider را تغییر دهند و بعد از اجرا نتیجه provider را normalize کنند.

## pluginهای امنیتی

امنیت از pluginهای datasource جداست و سه entry point مستقل دارد: `enterpipelite.auth_providers`، `enterpipelite.consumer_stores` و `enterpipelite.rate_limiters`. هرکدام factory نام‌دار خود را دارند و در `security_config` زیر بخش‌های `auth_providers`، `stores` و `rate_limiters` با همان `type` فعال می‌شوند. قرارداد `AuthProvider`، `ConsumerStore`/`MutableConsumerStore` و `RateLimiter`، OpenAPI security scheme، lifecycle lazy و خطاهای fail-closed را در [pluginهای امنیتی](auth-plugins.md) ببینید.

برای plugin امنیتی، secret یا کلید خام را در config نپذیرید: فیلدهای inline مانند `secret`، `api_key` و `client_secret` توسط config داخلی رد می‌شوند و plugin نیز باید به نام‌هایی مانند `secret_env` یا `url_env` تکیه کند. API key store باید digest را نگه دارد، نه مقدار plaintext. مسیرهای built-in امنیت و نمونه‌های `api_key`، JWT/OIDC و Redis limiter در [امنیت](security.md) فهرست شده‌اند.

## قواعد

- کتابخانه‌های optional client را هنگام import پکیج اصلی import نکنید.
- برای بررسی deterministic و network-free زمان build، `validate_operation()` را پیاده‌سازی کنید.
- قبل از اجرای operation از `ensure_connected()` استفاده کنید.
- secretها در env باشند؛ config فقط نام env var را نگه دارد.
- برای config ناقص یا driver نصب‌نشده `ResourceConfigurationError` بدهید.
- برای خطاهای runtime datasource از `ResourceError` استفاده کنید.

</div>
