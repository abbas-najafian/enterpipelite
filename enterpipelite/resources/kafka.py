from __future__ import annotations

import importlib
import json
import os
from collections.abc import Mapping
from typing import Any

from fastapi.encoders import jsonable_encoder

from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import ResourceConfigurationError, ResourceError

from .base import ResourceOperation, ResourceProvider


class KafkaProvider(ResourceProvider):
    """Kafka datasource provider for producing events and bounded reads."""

    def __init__(
        self,
        name: str,
        *,
        bootstrap_servers_env: str,
        client_id: str | None = None,
        security_protocol: str = "SSL",
        sasl_mechanism: str | None = None,
        sasl_username_env: str | None = None,
        sasl_password_env: str | None = None,
        producer: Any | None = None,
        consumer_factory: Any | None = None,
    ) -> None:
        super().__init__(name)
        if not bootstrap_servers_env:
            msg = "bootstrap_servers_env is required for KafkaProvider"
            raise ValueError(msg)
        self.bootstrap_servers_env = bootstrap_servers_env
        self.client_id = client_id
        self.security_protocol = security_protocol
        self.sasl_mechanism = sasl_mechanism
        self.sasl_username_env = sasl_username_env
        self.sasl_password_env = sasl_password_env
        self._producer: Any | None = producer
        self._consumer_factory = consumer_factory
        self._owns_producer = producer is None
        self._aiokafka: Any | None = None
        if producer is not None:
            self._connected = True

    async def connect(self) -> None:
        if self._producer is not None:
            return
        try:
            self._aiokafka = importlib.import_module("aiokafka")
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise ResourceConfigurationError(
                "Install enterpipelite[kafka] to use KafkaProvider",
                details={"resource": self.name},
            ) from exc

        producer = self._aiokafka.AIOKafkaProducer(**self._client_kwargs())
        await producer.start()
        self._producer = producer
        self._owns_producer = True

    async def close(self) -> None:
        if self._producer is not None and self._owns_producer:
            await self._producer.stop()
        self._producer = None
        self.mark_disconnected()

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        action = operation.action.lower()
        if action in {"send", "publish", "produce"}:
            return await self._send(operation, params)
        if action in {"consume", "read"}:
            return await self._consume(operation, params)
        raise ResourceConfigurationError(
            "Unsupported Kafka operation",
            details={"resource": self.name, "action": operation.action},
        )

    async def _send(
        self, operation: ResourceOperation, params: Mapping[str, Any]
    ) -> dict[str, Any]:
        await self.ensure_connected()
        producer = self._configured_producer()
        try:
            topic = str(params.get("topic", operation.params.get("topic")))
            if topic == "None":
                raise KeyError("topic")
            wait_for_ack = bool(
                params.get("wait_for_ack", operation.params.get("wait_for_ack", True))
            )
            key = self._encode_optional(params.get("key", operation.params.get("key")))
            value = self._encode(params.get("value", operation.params.get("value")))
            headers = self._headers(params.get("headers", operation.params.get("headers")))
            partition = params.get("partition", operation.params.get("partition"))
            timestamp_ms = params.get("timestamp_ms", operation.params.get("timestamp_ms"))
            if wait_for_ack:
                metadata = await producer.send_and_wait(
                    topic,
                    value=value,
                    key=key,
                    headers=headers,
                    partition=None if partition is None else int(partition),
                    timestamp_ms=None if timestamp_ms is None else int(timestamp_ms),
                )
                return self._metadata(metadata, topic)
            await producer.send(
                topic,
                value=value,
                key=key,
                headers=headers,
                partition=None if partition is None else int(partition),
                timestamp_ms=None if timestamp_ms is None else int(timestamp_ms),
            )
            return {"topic": topic, "queued": True}
        except KeyError as exc:
            raise ResourceConfigurationError(
                "Kafka send operation parameter is required",
                details={"resource": self.name, "action": operation.action, "parameter": str(exc)},
            ) from exc
        except ResourceConfigurationError:
            raise
        except Exception as exc:
            raise ResourceError(
                "Kafka send operation failed",
                details={"resource": self.name, "action": operation.action},
            ) from exc

    async def _consume(
        self, operation: ResourceOperation, params: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        consumer = self._consumer(operation, params)
        try:
            await consumer.start()
            timeout_ms = int(
                params.get(
                    "timeout_ms",
                    operation.params.get(
                        "timeout_ms",
                        1000
                        if operation.timeout_seconds is None
                        else operation.timeout_seconds * 1000,
                    ),
                )
            )
            max_records = int(params.get("max_records", operation.params.get("max_records", 10)))
            batches = await consumer.getmany(timeout_ms=timeout_ms, max_records=max_records)
            records: list[dict[str, Any]] = []
            for batch in batches.values():
                for message in batch:
                    records.append(self._message(message))
            return records
        except ResourceConfigurationError:
            raise
        except Exception as exc:
            raise ResourceError(
                "Kafka consume operation failed",
                details={"resource": self.name, "action": operation.action},
            ) from exc
        finally:
            await consumer.stop()

    def _consumer(self, operation: ResourceOperation, params: Mapping[str, Any]) -> Any:
        topic = params.get("topic", operation.params.get("topic"))
        if topic is None:
            raise ResourceConfigurationError(
                "Kafka consume operation requires topic",
                details={"resource": self.name, "action": operation.action},
            )
        group_id = params.get("group_id", operation.params.get("group_id"))
        group_id_env = params.get("group_id_env", operation.params.get("group_id_env"))
        if group_id is None and group_id_env is not None:
            group_id = os.getenv(str(group_id_env))
        auto_offset_reset = str(
            params.get("auto_offset_reset", operation.params.get("auto_offset_reset", "latest"))
        )
        kwargs = {
            **self._client_kwargs(),
            "group_id": None if group_id is None else str(group_id),
            "auto_offset_reset": auto_offset_reset,
        }
        if self._consumer_factory is not None:
            return self._consumer_factory(str(topic), **kwargs)
        if self._aiokafka is None:
            try:
                self._aiokafka = importlib.import_module("aiokafka")
            except ImportError as exc:  # pragma: no cover - depends on optional extra
                raise ResourceConfigurationError(
                    "Install enterpipelite[kafka] to use KafkaProvider",
                    details={"resource": self.name},
                ) from exc
        return self._aiokafka.AIOKafkaConsumer(str(topic), **kwargs)

    def _client_kwargs(self) -> dict[str, Any]:
        bootstrap_servers = os.getenv(self.bootstrap_servers_env, "").strip()
        if not bootstrap_servers:
            raise ResourceConfigurationError(
                "Kafka bootstrap servers environment variable is not set",
                details={"resource": self.name, "env": self.bootstrap_servers_env},
            )
        kwargs: dict[str, Any] = {
            "bootstrap_servers": bootstrap_servers,
            "security_protocol": self.security_protocol,
        }
        if self.client_id is not None:
            kwargs["client_id"] = self.client_id
        if self.sasl_mechanism is not None:
            kwargs["sasl_mechanism"] = self.sasl_mechanism
        if self.sasl_username_env is not None:
            kwargs["sasl_plain_username"] = _required_env(self.sasl_username_env, self.name)
        if self.sasl_password_env is not None:
            kwargs["sasl_plain_password"] = _required_env(self.sasl_password_env, self.name)
        return kwargs

    def _configured_producer(self) -> Any:
        if self._producer is None:
            raise ResourceConfigurationError(
                "Kafka producer is not configured",
                details={"resource": self.name},
            )
        return self._producer

    def _encode(self, value: Any) -> bytes:
        encoded = jsonable_encoder(value)
        return json.dumps(encoded, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )

    def _encode_optional(self, value: Any) -> bytes | None:
        if value is None:
            return None
        return self._encode(value)

    def _decode(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        try:
            return json.loads(str(value))
        except json.JSONDecodeError:
            return value

    def _headers(self, value: Any) -> list[tuple[str, bytes]] | None:
        if value is None:
            return None
        if not isinstance(value, Mapping):
            raise ResourceConfigurationError(
                "Kafka headers must be a mapping",
                details={"resource": self.name},
            )
        return [(str(key), self._encode(header_value)) for key, header_value in value.items()]

    def _metadata(self, metadata: Any, topic: str) -> dict[str, Any]:
        return {
            "topic": str(getattr(metadata, "topic", topic)),
            "partition": getattr(metadata, "partition", None),
            "offset": getattr(metadata, "offset", None),
            "timestamp": getattr(metadata, "timestamp", None),
        }

    def _message(self, message: Any) -> dict[str, Any]:
        headers = getattr(message, "headers", None) or []
        return {
            "topic": getattr(message, "topic", None),
            "partition": getattr(message, "partition", None),
            "offset": getattr(message, "offset", None),
            "key": self._decode(getattr(message, "key", None)),
            "value": self._decode(getattr(message, "value", None)),
            "headers": {str(key): self._decode(value) for key, value in headers},
        }


def _required_env(env_name: str, resource: str) -> str:
    value = os.getenv(env_name, "").strip()
    if not value:
        raise ResourceConfigurationError(
            "Kafka environment variable is not set",
            details={"resource": resource, "env": env_name},
        )
    return value


def create_provider(name: str, config: Mapping[str, Any]) -> KafkaProvider:
    bootstrap_servers_env = config.get("bootstrap_servers_env", config.get("brokers_env"))
    if bootstrap_servers_env is None:
        raise ResourceConfigurationError(
            "Kafka provider requires bootstrap_servers_env",
            details={"resource": name},
        )
    return KafkaProvider(
        name,
        bootstrap_servers_env=str(bootstrap_servers_env),
        client_id=None if config.get("client_id") is None else str(config["client_id"]),
        security_protocol=str(config.get("security_protocol", "SSL")),
        sasl_mechanism=None
        if config.get("sasl_mechanism") is None
        else str(config["sasl_mechanism"]),
        sasl_username_env=None
        if config.get("sasl_username_env") is None
        else str(config["sasl_username_env"]),
        sasl_password_env=None
        if config.get("sasl_password_env") is None
        else str(config["sasl_password_env"]),
    )


plugin = create_provider
