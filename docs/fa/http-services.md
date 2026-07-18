<div dir="rtl" lang="fa">

# providerهای HTTP / Web API

EnterPipeLite می‌تواند چند Web API بیرونی را با resourceهای HTTP نام‌گذاری‌شده فراخوانی کند. هر provider می‌تواند base URL، timeout، headerها، env var مخصوص API key و header مخصوص خودش را داشته باشد.

## چند Web API

همه resourceها با block واحد `resources` در سطح app معرفی می‌شوند. Web APIها جای جداگانه ندارند؛ آن‌ها resourceهایی با `type: "http"` هستند:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp

app = EnterPipeApp(
    resources_config={
        "resources": {
            "billing_api": {
                "type": "http",
                "base_url": "https://billing.example.com",
                "api_key_env": "BILLING_API_KEY",
                "api_key_header": "X-API-Key",
            },
            "crm_api": {
                "type": "http",
                "base_url": "https://crm.example.com",
                "api_key_env": "CRM_TOKEN",
                "api_key_header": "Authorization",
                "api_key_prefix": "Bearer ",
            },
        }
    }
).build()
```

</div>

در کد فقط نام env var قرار می‌گیرد. مقدار واقعی key باید در `.env` یا environment deployment باشد.

## فراخوانی Web API از endpoint

<div dir="ltr">

```python
from enterpipelite import post

@post(
    "/orders/forward",
    body={"order_id": int, "amount": float},
    operations=[{
        "resource": "billing_api",
        "action": "POST",
        "result_name": "billing_response",
        "params": {
            "path": "/orders",
            "json": {"id": "payload.order_id", "total": "payload.amount"},
        },
    }],
)
async def forward_order(billing_response: dict):
    return billing_response
```

</div>

با `pass_full_body=True` کل JSON ورودی به‌عنوان body خروجی Web API ارسال می‌شود.

</div>
