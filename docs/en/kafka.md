# Kafka data sources

Kafka can be used as an EnterPipeLite data source for endpoint operations. Producing events is the primary request/response use case; consuming inside HTTP endpoints is supported only as bounded polling.

Install the Kafka extra:

```bash
python -m pip install -e .[kafka]
```

Configure Kafka through the unified `resources` block. Keep bootstrap servers and credentials in environment variables:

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

Publish an event from an endpoint:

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

Supported write actions are `send`, `publish`, and `produce`. Supported bounded read actions are `consume` and `read`; always set `max_records` and timeout when reading from Kafka inside an HTTP request.
