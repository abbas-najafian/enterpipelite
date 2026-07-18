from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast

from enterpipelite.core.exceptions import SecurityConfigurationError
from enterpipelite.security.models import Consumer, ConsumerCredential, Credential

from .base import ConsumerStore

_PLAINTEXT_FIELDS = {
    "api_key",
    "api-key",
    "apikey",
    "key",
    "plaintext",
    "raw_key",
    "secret",
    "token",
    "value",
}
_CONSUMER_FIELDS = {"id", "display_name", "enabled", "scopes", "metadata", "roles", "credentials"}
_CREDENTIAL_FIELDS = {
    "id",
    "consumer_id",
    "kind",
    "digest",
    "status",
    "scopes",
    "not_before",
    "expires_at",
    "metadata",
}


class EnvironmentConsumerStore(ConsumerStore):
    """Read named consumers and digested credentials from one JSON environment variable."""

    def __init__(self, name: str, *, consumers_env: str) -> None:
        super().__init__(name)
        normalized_env = consumers_env.strip()
        if not normalized_env:
            raise ValueError("consumers_env cannot be empty")
        self.consumers_env = normalized_env
        self._raw_snapshot: str | None = None
        self._consumers: dict[str, Consumer] = {}
        self._credentials_by_digest: dict[str, ConsumerCredential] = {}

    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        self._reload_if_changed()
        return self._consumers.get(consumer_id)

    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        if kind != "api_key":
            return None
        self._reload_if_changed()
        return self._credentials_by_digest.get(identifier)

    def _reload_if_changed(self) -> None:
        raw = os.getenv(self.consumers_env, "")
        if raw == self._raw_snapshot:
            return
        if not raw.strip():
            raise SecurityConfigurationError(
                "Consumer environment variable is not set",
                details={"store": self.name, "env": self.consumers_env},
            )
        consumers, credentials = _parse_snapshot(raw, store_name=self.name)
        self._consumers = consumers
        self._credentials_by_digest = credentials
        self._raw_snapshot = raw


def create_store(name: str, config: Mapping[str, Any]) -> EnvironmentConsumerStore:
    consumers_env = config.get("consumers_env")
    if consumers_env is None:
        raise SecurityConfigurationError(
            "Environment consumer store requires consumers_env",
            details={"store": name},
        )
    return EnvironmentConsumerStore(name, consumers_env=str(consumers_env))


def _parse_snapshot(
    raw: str, *, store_name: str
) -> tuple[dict[str, Consumer], dict[str, ConsumerCredential]]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SecurityConfigurationError(
            "Consumer environment variable must contain valid JSON",
            details={"store": store_name},
        ) from exc
    _reject_plaintext_fields(parsed, path=())
    records = _consumer_records(parsed, store_name=store_name)
    consumers: dict[str, Consumer] = {}
    credentials_by_id: dict[str, Credential] = {}
    credentials_by_digest: dict[str, ConsumerCredential] = {}
    for raw_consumer in records:
        consumer, raw_credentials = _parse_consumer(raw_consumer, store_name=store_name)
        if consumer.id in consumers:
            raise _schema_error(store_name, "Duplicate consumer id")
        consumers[consumer.id] = consumer
        for raw_credential in raw_credentials:
            credential = _parse_credential(
                raw_credential,
                expected_consumer_id=consumer.id,
                store_name=store_name,
            )
            if credential.id in credentials_by_id:
                raise _schema_error(store_name, "Duplicate credential id")
            if credential.digest in credentials_by_digest:
                raise _schema_error(store_name, "Duplicate credential digest")
            pair = ConsumerCredential(consumer=consumer, credential=credential)
            credentials_by_id[credential.id] = credential
            credentials_by_digest[credential.digest] = pair
    return consumers, credentials_by_digest


def _consumer_records(parsed: Any, *, store_name: str) -> list[Mapping[str, Any]]:
    if isinstance(parsed, Mapping):
        if set(parsed) != {"consumers"}:
            raise _schema_error(store_name, "Consumer JSON root must contain only 'consumers'")
        parsed = parsed["consumers"]
    if not _is_sequence(parsed):
        raise _schema_error(store_name, "Consumer JSON must contain a consumers array")
    records: list[Mapping[str, Any]] = []
    for item in parsed:
        if not isinstance(item, Mapping):
            raise _schema_error(store_name, "Each consumer must be an object")
        records.append(cast(Mapping[str, Any], item))
    return records


def _parse_consumer(raw: Mapping[str, Any], *, store_name: str) -> tuple[Consumer, Sequence[Any]]:
    _reject_unknown_fields(raw, _CONSUMER_FIELDS, store_name=store_name, record="consumer")
    consumer_id = _required_text(raw, "id", store_name=store_name, record="consumer")
    display_name = _optional_text(raw, "display_name", store_name=store_name, record="consumer")
    enabled = _optional_bool(raw, "enabled", True, store_name=store_name, record="consumer")
    scopes = _string_set(raw.get("scopes", []), store_name=store_name, field="consumer.scopes")
    roles = _string_set(raw.get("roles", []), store_name=store_name, field="consumer.roles")
    metadata = _metadata(raw.get("metadata", {}), store_name=store_name, field="consumer.metadata")
    raw_credentials = raw.get("credentials", [])
    if not _is_sequence(raw_credentials):
        raise _schema_error(store_name, "consumer.credentials must be an array")
    return (
        Consumer(
            id=consumer_id,
            display_name=display_name,
            enabled=enabled,
            scopes=scopes,
            roles=roles,
            metadata=metadata,
        ),
        raw_credentials,
    )


def _parse_credential(raw: Any, *, expected_consumer_id: str, store_name: str) -> Credential:
    if not isinstance(raw, Mapping):
        raise _schema_error(store_name, "Each credential must be an object")
    raw = cast(Mapping[str, Any], raw)
    _reject_unknown_fields(raw, _CREDENTIAL_FIELDS, store_name=store_name, record="credential")
    consumer_id = _optional_text(raw, "consumer_id", store_name=store_name, record="credential")
    if consumer_id is not None and consumer_id != expected_consumer_id:
        raise _schema_error(store_name, "Credential consumer_id does not match its consumer")
    kind = str(raw.get("kind", "api_key"))
    if kind != "api_key":
        raise _schema_error(store_name, "Credential kind must be 'api_key'")
    status = str(raw.get("status", "active"))
    if status not in {"active", "retiring", "revoked"}:
        raise _schema_error(store_name, "Credential status is invalid")
    try:
        return Credential(
            id=_required_text(raw, "id", store_name=store_name, record="credential"),
            consumer_id=expected_consumer_id,
            kind="api_key",
            digest=_required_text(raw, "digest", store_name=store_name, record="credential"),
            status=cast(Any, status),
            scopes=_string_set(
                raw.get("scopes", []), store_name=store_name, field="credential.scopes"
            ),
            not_before=_optional_datetime(
                raw, "not_before", store_name=store_name, record="credential"
            ),
            expires_at=_optional_datetime(
                raw, "expires_at", store_name=store_name, record="credential"
            ),
            metadata=_metadata(
                raw.get("metadata", {}), store_name=store_name, field="credential.metadata"
            ),
        )
    except ValueError as exc:
        raise _schema_error(store_name, str(exc)) from exc


def _reject_plaintext_fields(value: Any, *, path: tuple[str, ...]) -> None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key).strip().lower()
            if key in _PLAINTEXT_FIELDS:
                raise SecurityConfigurationError(
                    "Plaintext API keys are not allowed in consumer configuration",
                    details={"field": ".".join((*path, str(raw_key)))},
                )
            _reject_plaintext_fields(child, path=(*path, str(raw_key)))
    elif _is_sequence(value):
        for index, child in enumerate(value):
            _reject_plaintext_fields(child, path=(*path, str(index)))


def _reject_unknown_fields(
    value: Mapping[str, Any], allowed: set[str], *, store_name: str, record: str
) -> None:
    unknown = sorted(str(key) for key in value if key not in allowed)
    if unknown:
        raise SecurityConfigurationError(
            f"Unknown {record} fields",
            details={"store": store_name, "fields": unknown},
        )


def _required_text(value: Mapping[str, Any], field: str, *, store_name: str, record: str) -> str:
    result = _optional_text(value, field, store_name=store_name, record=record)
    if result is None:
        raise _schema_error(store_name, f"{record}.{field} is required")
    return result


def _optional_text(
    value: Mapping[str, Any], field: str, *, store_name: str, record: str
) -> str | None:
    raw = value.get(field)
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip() or raw != raw.strip():
        raise _schema_error(store_name, f"{record}.{field} must be non-empty trimmed text")
    return raw


def _optional_bool(
    value: Mapping[str, Any],
    field: str,
    default: bool,
    *,
    store_name: str,
    record: str,
) -> bool:
    raw = value.get(field, default)
    if not isinstance(raw, bool):
        raise _schema_error(store_name, f"{record}.{field} must be a boolean")
    return raw


def _string_set(value: Any, *, store_name: str, field: str) -> frozenset[str]:
    if not _is_sequence(value):
        raise _schema_error(store_name, f"{field} must be an array of strings")
    result: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip() or item != item.strip():
            raise _schema_error(store_name, f"{field} must contain non-empty trimmed strings")
        if item in result:
            raise _schema_error(store_name, f"{field} contains a duplicate value")
        result.add(item)
    return frozenset(result)


def _metadata(value: Any, *, store_name: str, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _schema_error(store_name, f"{field} must be an object")
    return cast(Mapping[str, Any], value)


def _optional_datetime(
    value: Mapping[str, Any], field: str, *, store_name: str, record: str
) -> datetime | None:
    raw = value.get(field)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise _schema_error(store_name, f"{record}.{field} must be an ISO-8601 string")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _schema_error(store_name, f"{record}.{field} must be an ISO-8601 string") from exc


def _is_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _schema_error(store_name: str, message: str) -> SecurityConfigurationError:
    return SecurityConfigurationError(message, details={"store": store_name})


plugin = create_store
