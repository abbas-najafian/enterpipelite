from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from enterpipelite.security.models import AuthRequirement, RateLimitPolicy

HttpMethod = Literal["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"]


@dataclass(frozen=True)
class BodyField:
    """A decorator-declared JSON body field."""

    name: str
    field_type: type[Any] = str
    required: bool = True
    default: Any = None
    description: str | None = None
    min: int | float | None = None
    max: int | float | None = None
    min_length: int | None = None
    max_length: int | None = None
    regex: str | None = None
    choices: Sequence[Any] | None = None


@dataclass(frozen=True)
class CacheConfig:
    """Response cache declaration. A provider can decide how to implement it."""

    enabled: bool = False
    ttl_seconds: int | None = None
    provider: str = "default"
    key_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class CategoryDefinition:
    name: str
    description: str | None = None
    external_docs_url: str | None = None
    external_docs_description: str | None = None
    order: int = 0


class CategoryRegistry:
    def __init__(self) -> None:
        self._categories: dict[str, CategoryDefinition] = {}

    def register(self, category: CategoryDefinition) -> None:
        self._categories[category.name] = category

    def get_optional(self, name: str) -> CategoryDefinition | None:
        return self._categories.get(name)

    def all(self) -> tuple[CategoryDefinition, ...]:
        return tuple(sorted(self._categories.values(), key=lambda item: (item.order, item.name)))

    def clear(self) -> None:
        self._categories.clear()


category_registry = CategoryRegistry()


OperationBeforeCallback = Callable[..., Any]
OperationAfterCallback = Callable[..., Any]


@dataclass(frozen=True)
class OperationDefinition:
    """Declarative resource operation hook used by plugins/providers."""

    resource: str
    action: str
    params: Mapping[str, Any] = field(default_factory=dict)
    pass_full_body: bool = False
    result_name: str | None = None
    timeout_seconds: float | None = None
    before: OperationBeforeCallback | None = None
    after: OperationAfterCallback | None = None


@dataclass(frozen=True)
class EndpointDefinition:
    path: str
    method: str
    handler: Callable[..., Any]
    status_code: int = 200
    tags: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    summary: str | None = None
    description: str | None = None
    body_schema: tuple[BodyField, ...] = ()
    body_arg: str = "payload"
    validation: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    auth: AuthRequirement | None = None
    rate_limit: RateLimitPolicy | None = None
    cache: CacheConfig | None = None
    operations: tuple[OperationDefinition, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "method", self.method.upper())


class EndpointRegistry:
    """Process-local endpoint registry used by the app builder and tests."""

    def __init__(self) -> None:
        self._endpoints: list[EndpointDefinition] = []
        self._keys: set[tuple[str, str]] = set()
        self._all_cache: tuple[EndpointDefinition, ...] | None = None

    def register(self, endpoint: EndpointDefinition) -> None:
        key = (endpoint.method, endpoint.path)
        if key in self._keys:
            msg = f"Endpoint already registered: {endpoint.method} {endpoint.path}"
            raise ValueError(msg)
        self._keys.add(key)
        self._endpoints.append(endpoint)
        self._all_cache = None

    def all(self) -> tuple[EndpointDefinition, ...]:
        if self._all_cache is None:
            self._all_cache = tuple(self._endpoints)
        return self._all_cache

    def clear(self) -> None:
        self._endpoints.clear()
        self._keys.clear()
        self._all_cache = None


registry = EndpointRegistry()
