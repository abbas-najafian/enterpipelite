<div dir="rtl" lang="fa">

# Rate limiting

rate limitها policyهای صریح endpoint هستند که یک limiter نام‌گذاری‌شده از آن‌ها پشتیبانی می‌کند. limiterهای داخلی از fixed window استفاده می‌کنند: `in_memory` درون یک process برنامه concurrency-safe است، در حالی که `redis` با یک script اتمیک Redis، اعمال مشترک و توزیع‌شده را فراهم می‌کند.

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get

@get(
    "/search",
    rate_limit={
        "requests": 30,
        "window_seconds": 60,
        "limiter": "local",
        "partition_by": "ip",
        "bucket": "public-search",
    },
)
async def search(q: str):
    return {"query": q}

app = EnterPipeApp(
    security_config={"rate_limiters": {"local": {"type": "in_memory"}}}
).build()
```

</div>

`limit` به‌عنوان alias برای `requests` پذیرفته می‌شود؛ `window` نیز alias مربوط به `window_seconds` است. `bucket` routeها را به‌شکل عمدی گروه‌بندی می‌کند. اگر حذف شود، bucket برابر با `METHOD:/path` مربوط به route است؛ بنابراین routeها counterهای مستقل دارند.

## Partitionها

مقدار پیش‌فرض `partition_by` برابر با `consumer` است و می‌تواند یکی از موارد زیر باشد:

- `consumer` — مقدار `Principal.consumer_id` احرازشده؛ مناسب برای API consumerها یا provider از نوع JWT/OIDC که با `consumer_claim` پیکربندی شده است.
- `principal` — subject احرازشده.
- `ip` — آدرس client مربوط به request؛ برای endpointهای عمومی مناسب است، اما proxyها و پیکربندی trusted forwarding در deployment خود را در نظر بگیرید.
- `global` — همه requestها یک counter مشترک دارند.

`consumer` و `principal` به authentication در endpoint و یک principal متناظر نیاز دارند. برای endpoint عمومی از `ip` یا `global` استفاده کنید. EnterPipeLite مقدارهای consumer و principal را پیش از قرار دادن در کلید limiter hash می‌کند.

## Redis

پشتیبانی Redis را نصب و limiter را به یک متغیر محیطی شامل URL آن متصل کنید:

<div dir="ltr">

```bash
python -m pip install -e .[redis]
```

</div>

<div dir="ltr">

```python
security_config = {
    "rate_limiters": {
        "shared": {
            "type": "redis",
            "url_env": "ENTERPIPE_REDIS_URL",
            "key_prefix": "enterpipelite:rate_limit:",
        }
    }
}
```

</div>

برای بیش از یک worker یا instance برنامه از Redis limiter استفاده کنید. نبودن URL مربوط به Redis، نبودن driver یا خرابی Redis مقدار `503 rate_limiter_unavailable` برمی‌گرداند و requestها را عبور نمی‌دهد. limiter درون حافظه معمولاً برای development یا یک service تک‌process مناسب‌تر است.

## Headerها و ترتیب اجرا

یک response موفق که محدود شده است، شامل موارد زیر است:

- `RateLimit-Limit`
- `RateLimit-Remaining`
- `RateLimit-Reset` (تعداد ثانیه تا reset شدن fixed window فعلی)

response ردشده در envelope معمول response مقدار `429 rate_limit_exceeded` است، همان headerها را دارد و `Retry-After` را اضافه می‌کند. limiterهای سفارشی می‌توانند headerهای خود را ارائه کنند؛ اگر یک denial فاقد headerهای استاندارد باشد، EnterPipeLite در صورت در دسترس بودن `X-RateLimit-Limit`، `X-RateLimit-Remaining`، `X-RateLimit-Reset` و `Retry-After` را اضافه می‌کند.

authentication پیش از limiting اجرا می‌شود و limiting پیش از lookup در response cache اجرا می‌شود. cache hit یک request از limit انتخاب‌شده مصرف می‌کند. این رفتار مانع از آن می‌شود که cache سهمیه را دور بزند.

## OpenAPI

routeهای محدودشده responseهای `429` و `503` را مستند می‌کنند و یک extension با نام `x-enterpipe-rate-limit` شامل `requests`، `window_seconds`، `limiter`، `partition_by` و bucket مؤثر منتشر می‌کنند. برای رفتار مشترک خطاها به [امنیت](security.md) و برای پیاده‌سازی یک algorithm یا backend دیگر به [pluginهای limiter سفارشی](auth-plugins.md) مراجعه کنید.

</div>
