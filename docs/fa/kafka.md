<div dir="rtl" lang="fa">

# Kafka به‌عنوان data source

Kafka می‌تواند به‌عنوان data source در operationهای EnterPipeLite استفاده شود. کاربرد اصلی در چرخه request/response، publish کردن event است؛ خواندن از Kafka داخل HTTP endpoint فقط به‌صورت bounded polling پشتیبانی می‌شود.

extra مربوط به Kafka را نصب کنید:

<div dir="ltr">

```bash
python -m pip install -e .[kafka]
```

</div>

Kafka را با همان block واحد `resources` معرفی کنید. bootstrap serverها و credentialها باید در environment باشند:

<div dir="ltr">

```python
app = EnterPipeApp(
    resources_config={
        "resources": {
            "events": {
                "type": "kafka",
                "bootstrap_servers_env": "ENTERPIPE_KAFKA_BOOTSTRAP_SERVERS",
                "client_id": "orders-api",
                "security_protocol": "SASL_SSL",
                "sasl_mechanism": "PLAIN",
                "sasl_username_env": "ENTERPIPE_KAFKA_USERNAME",
                "sasl_password_env": "ENTERPIPE_KAFKA_PASSWORD",
            }
        }
    }
).build()
```

</div>

publish کردن event از endpoint:

<div dir="ltr">

```python
@post(
    "/orders",
    body={"order_id": int, "amount": float},
    operations=[{
        "resource": "events",
        "action": "send",
        "result_name": "event_ack",
        "params": {
            "parameters": {
                "topic": {"literal": "orders.created"},
                "key": "payload.order_id",
                "value": "payload",
            }
        },
    }],
)
async def create_order(event_ack: dict):
    return {"published": event_ack}
```

</div>

actionهای نوشتن شامل `send`, `publish` و `produce` هستند. actionهای خواندن bounded شامل `consume` و `read` هستند؛ هنگام خواندن از Kafka داخل HTTP request همیشه `max_records` و timeout مشخص کنید.

</div>
