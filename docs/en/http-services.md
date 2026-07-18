# HTTP / Web API providers

EnterPipeLite can call multiple outbound Web APIs through named HTTP resources. Each provider can have its own base URL, timeout, headers, API-key environment variable, and API-key header.

## Multiple Web APIs

All resources use one app-level `resources` block. HTTP APIs are not configured in a separate place; they are resources with `type: "http"`:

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

Only env-var names are stored in code. Real keys belong in `.env` or deployment environment variables.

## Calling a Web API from an endpoint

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

`pass_full_body=True` forwards the incoming JSON body as the outbound JSON body.
