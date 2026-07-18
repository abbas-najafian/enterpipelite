<div dir="rtl" lang="fa">

# Redis به‌عنوان data source

EnterPipeLite از Redis در دو نقش جداگانه پشتیبانی می‌کند:

- `redis_cache` برای cache کردن پاسخ endpointها.
- `redis_data` یا `redis_datasource` برای عملیات عمومی خواندن/نوشتن Redis در `operations` endpoint.

extra مربوط به Redis را نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[redis]
```

</div>

Redis را با همان block واحد `resources` معرفی کنید. URL واقعی Redis باید در `.env` یا environment باشد:

<div dir="ltr">

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "redis_store": {
                "type": "redis_data",
                "url_env": "ENTERPIPE_REDIS_URL",
                "key_prefix": "app:",
            }
        }
    }
).build()
```

</div>

استفاده در operationهای endpoint:

<div dir="ltr">

```python
@get(
    "/profiles/{user_id}",
    operations=[{
        "resource": "redis_store",
        "action": "get",
        "result_name": "profile",
        "params": {"parameters": {"key": "user_id"}},
    }],
)
async def read_profile(profile: dict | None):
    return profile
```

</div>

actionهای اولیه شامل `get`, `set`, `delete`, `exists`, `expire`, `incr`, `decr`, `hget`, `hset`, `hgetall`, `lpush`, `rpush`, `lrange` و `publish` هستند.

برای response cache از `redis_cache` استفاده کنید. alias قدیمی `redis` برای سازگاری همچنان cache-compatible باقی مانده است؛ برای عملیات عمومی data source از `redis_data` استفاده کنید.

</div>
