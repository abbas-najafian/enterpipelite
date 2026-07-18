from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar, cast

from enterpipelite.security.models import AuthRequirement, RateLimitPolicy

from .registry import (
    BodyField,
    CacheConfig,
    CategoryDefinition,
    EndpointDefinition,
    EndpointRegistry,
    OperationDefinition,
)
from .registry import (
    registry as default_registry,
)

F = TypeVar("F", bound=Callable[..., Any])

_TYPE_MAP: dict[str, type[Any]] = {
    "str": str,
    "string": str,
    "int": int,
    "integer": int,
    "float": float,
    "number": float,
    "bool": bool,
    "boolean": bool,
    "dict": dict,
    "object": dict,
    "list": list,
    "array": list,
}


def _type_from_value(value: Any) -> type[Any]:
    if isinstance(value, type):
        return value
    if isinstance(value, str):
        return _TYPE_MAP.get(value.lower(), str)
    return type(value)


def normalize_body_schema(
    body: Mapping[str, Any] | Sequence[BodyField] | None,
) -> tuple[BodyField, ...]:
    if body is None:
        return ()
    if isinstance(body, Sequence) and not isinstance(body, (Mapping, str, bytes)):
        return tuple(body)

    fields: list[BodyField] = []
    for name, raw in dict(body).items():
        if isinstance(raw, BodyField):
            fields.append(raw)
            continue
        if isinstance(raw, Mapping):
            field_type = _type_from_value(raw.get("type", str))
            fields.append(
                BodyField(
                    name=name,
                    field_type=field_type,
                    required=bool(raw.get("required", True)),
                    default=raw.get("default"),
                    description=raw.get("description"),
                    min=raw.get("min"),
                    max=raw.get("max"),
                    min_length=raw.get("min_length"),
                    max_length=raw.get("max_length"),
                    regex=raw.get("regex") or raw.get("pattern"),
                    choices=raw.get("choices"),
                )
            )
        else:
            fields.append(BodyField(name=name, field_type=_type_from_value(raw)))
    return tuple(fields)


def normalize_categories(
    category: str | CategoryDefinition | None = None,
    categories: Sequence[str | CategoryDefinition] | None = None,
) -> tuple[str, ...]:
    raw_categories: list[str | CategoryDefinition] = []
    if category is not None:
        raw_categories.append(category)
    if categories is not None:
        raw_categories.extend(categories)

    normalized: list[str] = []
    seen: set[str] = set()
    for raw in raw_categories:
        name = raw.name if isinstance(raw, CategoryDefinition) else str(raw)
        if name and name not in seen:
            normalized.append(name)
            seen.add(name)
    return tuple(normalized)


def merge_tags_and_categories(
    tags: Sequence[str] | None,
    categories: tuple[str, ...],
) -> tuple[str, ...]:
    merged: list[str] = []
    seen: set[str] = set()
    for raw in (*categories, *(tags or ())):
        tag = str(raw)
        if tag and tag not in seen:
            merged.append(tag)
            seen.add(tag)
    return tuple(merged)


def _string_values(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)


_AUTH_MAPPING_FIELDS = frozenset({"provider", "providers", "scopes", "roles", "optional"})


def normalize_auth(
    auth: Mapping[str, Any] | AuthRequirement | None,
) -> AuthRequirement | None:
    if auth is None or isinstance(auth, AuthRequirement):
        return auth

    unknown_fields = set(auth).difference(_AUTH_MAPPING_FIELDS)
    if unknown_fields:
        fields = ", ".join(sorted(str(field) for field in unknown_fields))
        raise ValueError(f"Endpoint auth mapping contains unsupported fields: {fields}")

    requirement: dict[str, Any] = {
        "scopes": frozenset(_string_values(auth.get("scopes"))),
        "roles": frozenset(_string_values(auth.get("roles"))),
        "optional": bool(auth.get("optional", False)),
    }
    if "provider" in auth:
        provider = auth.get("provider")
        requirement["provider"] = None if provider is None else str(provider)
    if "providers" in auth:
        requirement["providers"] = _string_values(auth.get("providers"))
    return AuthRequirement(**requirement)


def normalize_rate_limit(
    rate_limit: Mapping[str, Any] | RateLimitPolicy | None,
) -> RateLimitPolicy | None:
    if rate_limit is None or isinstance(rate_limit, RateLimitPolicy):
        return rate_limit
    requests = rate_limit.get("requests", rate_limit.get("limit"))
    return RateLimitPolicy(
        requests=None if requests is None else int(requests),
        window_seconds=float(rate_limit.get("window_seconds", rate_limit.get("window", 60.0))),
        partition_by=cast(Any, rate_limit.get("partition_by", rate_limit.get("key", "consumer"))),
        bucket=(None if rate_limit.get("bucket") is None else str(rate_limit["bucket"])),
        metadata=cast(Mapping[str, Any], rate_limit.get("metadata", {})),
        name=None if rate_limit.get("name") is None else str(rate_limit["name"]),
        limiter=str(rate_limit.get("limiter", "default")),
    )


def normalize_cache(cache: bool | Mapping[str, Any] | CacheConfig | None) -> CacheConfig | None:
    if cache is None or cache is False:
        return None
    if cache is True:
        return CacheConfig(enabled=True)
    if isinstance(cache, CacheConfig):
        return cache

    key_fields = cache.get("key_fields", ())
    if isinstance(key_fields, str):
        key_fields = (key_fields,)

    ttl_raw = cache.get("ttl_seconds") if "ttl_seconds" in cache else cache.get("ttl")
    ttl_seconds = None if ttl_raw is None else int(ttl_raw)
    if ttl_seconds is not None and ttl_seconds < 0:
        msg = "cache ttl_seconds must be greater than or equal to zero"
        raise ValueError(msg)

    return CacheConfig(
        enabled=bool(cache.get("enabled", True)),
        ttl_seconds=ttl_seconds,
        provider=str(cache.get("provider", "default")),
        key_fields=tuple(str(field) for field in key_fields),
    )


def _operation_result_name(raw: Mapping[str, Any]) -> str | None:
    value = raw.get("result_name", raw.get("name", raw.get("as")))
    return None if value is None else str(value)


def _operation_timeout(raw: Mapping[str, Any]) -> float | None:
    value = raw.get("timeout_seconds", raw.get("timeout"))
    return None if value is None else float(value)


def _operation_callback(raw: Mapping[str, Any], *keys: str) -> Callable[..., Any] | None:
    for key in keys:
        value = raw.get(key)
        if value is None:
            continue
        if not callable(value):
            msg = f"operation {key} must be callable"
            raise ValueError(msg)
        return cast(Callable[..., Any], value)
    return None


def normalize_operations(
    operations: Sequence[Mapping[str, Any] | OperationDefinition] | None,
) -> tuple[OperationDefinition, ...]:
    if operations is None:
        return ()
    normalized: list[OperationDefinition] = []
    for raw in operations:
        if isinstance(raw, OperationDefinition):
            normalized.append(raw)
        else:
            normalized.append(
                OperationDefinition(
                    resource=str(raw["resource"]),
                    action=str(raw["action"]),
                    params=raw.get("params", {}),
                    pass_full_body=bool(raw.get("pass_full_body", False)),
                    result_name=_operation_result_name(raw),
                    timeout_seconds=_operation_timeout(raw),
                    before=_operation_callback(raw, "before", "before_operation"),
                    after=_operation_callback(raw, "after", "after_operation"),
                )
            )
    return tuple(normalized)


def ep(
    method: str,
    path: str,
    *,
    status_code: int = 200,
    tags: Sequence[str] | None = None,
    category: str | CategoryDefinition | None = None,
    categories: Sequence[str | CategoryDefinition] | None = None,
    summary: str | None = None,
    description: str | None = None,
    body: Mapping[str, Any] | Sequence[BodyField] | None = None,
    body_arg: str = "payload",
    validation: Mapping[str, Mapping[str, Any]] | None = None,
    auth: Mapping[str, Any] | AuthRequirement | None = None,
    rate_limit: Mapping[str, Any] | RateLimitPolicy | None = None,
    cache: bool | Mapping[str, Any] | CacheConfig | None = None,
    operations: Sequence[Mapping[str, Any] | OperationDefinition] | None = None,
    registry: EndpointRegistry = default_registry,
) -> Callable[[F], F]:
    """Register a function as an EnterPipeLite endpoint."""

    def decorator(func: F) -> F:
        normalized_categories = normalize_categories(category, categories)
        endpoint = EndpointDefinition(
            path=path,
            method=method,
            handler=func,
            status_code=status_code,
            tags=merge_tags_and_categories(tags, normalized_categories),
            categories=normalized_categories,
            summary=summary,
            description=description,
            body_schema=normalize_body_schema(body),
            body_arg=body_arg,
            validation=validation or {},
            auth=normalize_auth(auth),
            rate_limit=normalize_rate_limit(rate_limit),
            cache=normalize_cache(cache),
            operations=normalize_operations(operations),
        )
        registry.register(endpoint)
        cast(Any, func).__enterpipe_endpoint__ = endpoint
        return func

    return decorator


def get(path: str, **kwargs: Any) -> Callable[[F], F]:
    return ep("GET", path, **kwargs)


def post(path: str, **kwargs: Any) -> Callable[[F], F]:
    return ep("POST", path, **kwargs)


def put(path: str, **kwargs: Any) -> Callable[[F], F]:
    return ep("PUT", path, **kwargs)


def delete(path: str, **kwargs: Any) -> Callable[[F], F]:
    return ep("DELETE", path, **kwargs)


def patch(path: str, **kwargs: Any) -> Callable[[F], F]:
    return ep("PATCH", path, **kwargs)
