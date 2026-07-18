<div dir="rtl" lang="fa">

# شروع سریع EnterPipeLite

برای توسعه، پکیج را به‌صورت editable نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[dev]
```

</div>

endpointها با decorator تعریف می‌شوند:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get

@get("/hello")
async def hello(name: str = "world"):
    return {"message": f"Hello {name}"}

app = EnterPipeApp().build()
```

</div>

اجرای example:

<div dir="ltr">

```bash
python -m uvicorn examples.basic_app:app --reload --env-file .env
```

</div>

EnterPipeLite متغیرهای process environment را می‌خواند و خودش فایل `.env` را load نمی‌کند. پیش از startup متغیرها را export کنید یا مانند دستور بالا از گزینه `--env-file` در Uvicorn استفاده کنید.

تمام endpointها خروجی JSON یکسان با `success`, `status_code`, `data`, `error` و `meta.execution_time_ms` برمی‌گردانند.

## شروع سریع امنیت

برای یک API key نام‌دار، credential خام را در source یا config قرار ندهید. ابتدا pepper و JSON شامل **digest** credentialها را در environment قرار دهید، سپس store و provider را در `security_config` معرفی کنید:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, Principal, get

@get("/me", auth={"provider": "partner_keys", "scopes": ["profile:read"]})
async def me(principal: Principal):
    return {"consumer": principal.consumer_id}

app = EnterPipeApp(
    security_config={
        "stores": {
            "partners": {"type": "environment", "consumers_env": "ENTERPIPE_CONSUMERS"}
        },
        "auth_providers": {
            "partner_keys": {
                "type": "api_key",
                "store": "partners",
                "pepper_env": "ENTERPIPE_API_KEY_PEPPER",
            }
        },
        "rate_limiters": {"default": {"type": "in_memory"}},
    }
).build()
```

</div>

برای endpointهای عمومی از `auth` استفاده نکنید. برای endpoint محافظت‌شده، `principal` به handler inject می‌شود. جزئیات ساخت digest، JSON consumer و rotation در [API key و consumerها](api-keys.md) است. اعتبارسنجی bearer JWT/OIDC فقط به‌صورت resource server در [JWT، JWKS و OIDC](jwt-oidc.md) توضیح داده شده است؛ EnterPipeLite browser login یا token issuance انجام نمی‌دهد.

محدودسازی نرخ نیز در decorator اعلام می‌شود:

<div dir="ltr">

```python
@get("/catalog", rate_limit={"requests": 60, "window_seconds": 60, "partition_by": "ip"})
async def catalog():
    return []
```

</div>

برای این policy باید limiter به نام `default` ثبت شده باشد. limiter پیش از cache اجرا می‌شود و پاسخ‌های مجاز headerهای `RateLimit-*` دارند. راهنمای کامل در [محدودسازی نرخ](rate-limiting.md) است.

## دسته‌بندی endpointها

برای گروه‌بندی endpointها در Swagger/OpenAPI از `category` یا `categories` استفاده کنید:

<div dir="ltr">

```python
from enterpipelite import CategoryDefinition, EnterPipeApp, get

@get("/orders", category="Orders")
async def list_orders():
    return []

app = EnterPipeApp(
    categories=[CategoryDefinition("Orders", description="Order management endpoints")]
).build()
```

</div>

EnterPipeLite این دسته‌بندی‌ها را به OpenAPI tag تبدیل می‌کند. مسیر import عمومی پکیج به‌صورت استاندارد پایتونی و lowercase یعنی `enterpipelite` باقی می‌ماند، هرچند نام محصول EnterPipeLite است.

## شروع سریع دیتابیس

extra مربوط به provider موردنیاز را نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[postgres]
```

</div>

data sourceها را هنگام ساخت app ثبت کنید و در operationهای decorator فقط به نام آن‌ها اشاره کنید:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get

@get(
    "/products/{product_id}",
    operations=[{
        "resource": "main_db",
        "action": "select",
        "result_name": "product",
        "params": {
            "statement": "SELECT id, name FROM products WHERE id = :product_id",
            "parameters": {"product_id": "product_id"},
            "fetch": "one",
        },
    }],
)
async def get_product(product: dict):
    return product

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {"type": "postgres", "dsn_env": "ENTERPIPE_POSTGRES_DSN"}
        }
    }
).build()
```

</div>

مقدار `ENTERPIPE_POSTGRES_DSN` باید در `.env` یا environment باشد؛ credential را داخل decorator قرار ندهید. resourceها به‌صورت خودکار register می‌شوند، به‌صورت lazy هنگام اولین استفاده connect می‌شوند و در shutdown بسته می‌شوند. همچنین می‌توانید JSON config را در `ENTERPIPE_RESOURCES` یا مسیر فایل JSON را در `ENTERPIPE_RESOURCES_FILE` قرار دهید.

## کش پاسخ‌ها

کش پاسخ‌ها برای هر endpoint به‌صورت اختیاری فعال می‌شود. cache provider را در همان block واحد `resources` تعریف کنید و سپس در decorator به آن اشاره کنید:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get

@get("/products/{product_id}", cache={"provider": "response_cache", "ttl": 30, "key_fields": ["product_id"]})
async def cached_product(product_id: int):
    return {"id": product_id}

app = EnterPipeApp(
    resources_config={
        "resources": {
            "response_cache": {"type": "memory_cache", "ttl_seconds": 60}
        }
    }
).build()
```

</div>

`ttl` یا `ttl_seconds` مدت نگهداری پاسخ را مشخص می‌کند. `key_fields` تعیین می‌کند کدام مقدارهای request کلید کش را بسازند؛ مسیرهای تو در تو مانند `payload.customer_id` نیز پشتیبانی می‌شوند. در cache hit، operationهای declarative و handler اجرا نمی‌شوند؛ بنابراین فقط endpointهای خواندنی و بدون side effect را cache کنید. entryهای cache احراز هویت‌شده بر اساس principal/consumer partition می‌شوند و authentication و rate limiting همچنان پیش از cache lookup اجرا می‌شوند. پاسخ‌ها شامل `meta.cache_hit` هستند تا client بداند داده از cache آمده است یا نه. cache درون حافظه process-local است و میان workerها share یا invalidate نمی‌شود؛ برای state مشترک میان worker یا pod از Redis استفاده کنید.

برای cache مبتنی بر Redis، extra مربوط به Redis را نصب کنید و resource کش Redis را در همان block واحد `resources` تعریف کنید. URL واقعی Redis باید در `.env` یا environment باشد:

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

`redis_cache` نوع explicit برای Redis cache provider است. alias قدیمی `redis` برای سازگاری همچنان cache-compatible باقی می‌ماند، مگر اینکه `mode: "datasource"` تنظیم شود.

## Redis، Kafka و operation pipeline

برای عملیات عمومی Redis، یک resource از نوع `redis_data` تعریف کنید و actionهایی مثل `get`, `set`, `hget`, `hset`, `lpush` یا `publish` را در operationهای endpoint استفاده کنید. برای Kafka، یک resource از نوع `kafka` تعریف کنید و از `send`/`publish`/`produce` برای publish کردن event یا از `consume`/`read` به‌صورت bounded استفاده کنید.

هر operation می‌تواند callbackهای `before` و `after` داشته باشد. `before` پارامترهای map‌شده provider را قبل از فراخوانی data source تغییر می‌دهد؛ `after` نتیجه provider را قبل از تزریق به handler یا return مستقیم normalize می‌کند.

</div>
