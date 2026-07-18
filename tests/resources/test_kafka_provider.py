from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

import pytest

from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError
from enterpipelite.resources.base import ResourceOperation
from enterpipelite.resources.kafka import KafkaProvider, create_provider


@dataclass
class FakeMetadata:
    topic: str
    partition: int
    offset: int
    timestamp: int


@dataclass
class FakeMessage:
    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None
    headers: list[tuple[str, bytes]]


class FakeProducer:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.started = False
        self.stopped = False
        self.sent: list[dict[str, Any]] = []

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def send_and_wait(self, topic: str, **kwargs: Any) -> FakeMetadata:
        self.sent.append({"topic": topic, **kwargs})
        return FakeMetadata(topic=topic, partition=1, offset=42, timestamp=123456)

    async def send(self, topic: str, **kwargs: Any) -> None:
        self.sent.append({"topic": topic, **kwargs})


class FailingProducer(FakeProducer):
    async def send_and_wait(self, topic: str, **kwargs: Any) -> FakeMetadata:
        raise RuntimeError("kafka unavailable")


class FakeConsumer:
    def __init__(self, topic: str, **kwargs: Any) -> None:
        self.topic = topic
        self.kwargs = kwargs
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def getmany(self, *, timeout_ms: int, max_records: int) -> dict[int, list[FakeMessage]]:
        return {
            0: [
                FakeMessage(
                    topic=self.topic,
                    partition=0,
                    offset=3,
                    key=b'"one"',
                    value=b'{"id":1}',
                    headers=[("source", b'"test"')],
                )
            ]
        }


class KafkaModule:
    def __init__(self) -> None:
        self.producers: list[FakeProducer] = []
        self.consumers: list[FakeConsumer] = []

    def AIOKafkaProducer(self, **kwargs: Any) -> FakeProducer:
        producer = FakeProducer(**kwargs)
        self.producers.append(producer)
        return producer

    def AIOKafkaConsumer(self, topic: str, **kwargs: Any) -> FakeConsumer:
        consumer = FakeConsumer(topic, **kwargs)
        self.consumers.append(consumer)
        return consumer


@pytest.mark.asyncio
async def test_kafka_provider_connect_starts_and_close_stops_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kafka_module = KafkaModule()
    monkeypatch.setenv("KAFKA_BOOTSTRAP", "localhost:9092")
    monkeypatch.setattr(importlib, "import_module", lambda name: kafka_module)
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP", client_id="api")

    await provider.connect()

    assert kafka_module.producers[0].started is True
    assert kafka_module.producers[0].kwargs["bootstrap_servers"] == "localhost:9092"
    assert kafka_module.producers[0].kwargs["client_id"] == "api"

    await provider.close()

    assert kafka_module.producers[0].stopped is True


@pytest.mark.asyncio
async def test_kafka_reconnect_after_injected_producer_closes_new_owned_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    injected = FakeProducer()
    kafka_module = KafkaModule()
    monkeypatch.setenv("KAFKA_BOOTSTRAP", "localhost:9092")
    monkeypatch.setattr(importlib, "import_module", lambda name: kafka_module)
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP", producer=injected)

    await provider.close()
    assert injected.stopped is False

    await provider.connect()
    await provider.close()

    assert kafka_module.producers[0].stopped is True


@pytest.mark.asyncio
async def test_kafka_provider_send_json_encodes_value_key_and_headers() -> None:
    producer = FakeProducer()
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP", producer=producer)

    result = await provider.execute(
        ResourceOperation("send"),
        {
            "topic": "orders.created",
            "key": "order-1",
            "value": {"id": 1},
            "headers": {"source": "api"},
        },
    )

    assert result == {"topic": "orders.created", "partition": 1, "offset": 42, "timestamp": 123456}
    sent = producer.sent[0]
    assert sent["topic"] == "orders.created"
    assert sent["key"] == b'"order-1"'
    assert sent["value"] == b'{"id":1}'
    assert sent["headers"] == [("source", b'"api"')]


@pytest.mark.asyncio
async def test_kafka_provider_send_without_ack_returns_queued() -> None:
    producer = FakeProducer()
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP", producer=producer)

    result = await provider.execute(
        ResourceOperation("publish"),
        {"topic": "events", "value": {"id": 1}, "wait_for_ack": False},
    )

    assert result == {"topic": "events", "queued": True}
    assert producer.sent[0]["value"] == b'{"id":1}'


@pytest.mark.asyncio
async def test_kafka_provider_consume_returns_decoded_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kafka_module = KafkaModule()
    monkeypatch.setenv("KAFKA_BOOTSTRAP", "localhost:9092")
    monkeypatch.setattr(importlib, "import_module", lambda name: kafka_module)
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP")

    records = await provider.execute(
        ResourceOperation("consume", timeout_seconds=0.5),
        {"topic": "orders", "group_id": "reader", "max_records": 1},
    )

    assert records == [
        {
            "topic": "orders",
            "partition": 0,
            "offset": 3,
            "key": "one",
            "value": {"id": 1},
            "headers": {"source": "test"},
        }
    ]
    assert kafka_module.consumers[0].started is True
    assert kafka_module.consumers[0].stopped is True


@pytest.mark.asyncio
async def test_kafka_provider_missing_dependency_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing_import(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(importlib, "import_module", missing_import)
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_kafka_provider_missing_bootstrap_env_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("KAFKA_BOOTSTRAP", raising=False)
    provider = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP")

    with pytest.raises(ResourceConfigurationError):
        await provider.connect()


@pytest.mark.asyncio
async def test_kafka_provider_runtime_send_error_is_wrapped() -> None:
    provider = KafkaProvider(
        "events",
        bootstrap_servers_env="KAFKA_BOOTSTRAP",
        producer=FailingProducer(),
    )

    with pytest.raises(ResourceError):
        await provider.execute(ResourceOperation("send"), {"topic": "events", "value": {"id": 1}})


def test_kafka_provider_defaults_to_tls_transport() -> None:
    direct = KafkaProvider("events", bootstrap_servers_env="KAFKA_BOOTSTRAP")
    configured = create_provider(
        "events", {"type": "kafka", "bootstrap_servers_env": "KAFKA_BOOTSTRAP"}
    )

    assert direct.security_protocol == "SSL"
    assert configured.security_protocol == "SSL"


def test_kafka_provider_factory_parses_config() -> None:
    provider = create_provider(
        "events",
        {
            "type": "kafka",
            "bootstrap_servers_env": "KAFKA_BOOTSTRAP",
            "client_id": "api",
            "security_protocol": "SASL_SSL",
            "sasl_mechanism": "PLAIN",
            "sasl_username_env": "KAFKA_USERNAME",
            "sasl_password_env": "KAFKA_PASSWORD",
        },
    )

    assert provider.bootstrap_servers_env == "KAFKA_BOOTSTRAP"
    assert provider.client_id == "api"
    assert provider.security_protocol == "SASL_SSL"
    assert provider.sasl_mechanism == "PLAIN"


def test_kafka_provider_factory_requires_bootstrap_env() -> None:
    with pytest.raises(ResourceConfigurationError):
        create_provider("events", {"type": "kafka"})
