from __future__ import annotations

from collections.abc import Sequence
from typing import Generic, TypeVar

from enterpipelite.core.exceptions import SecurityLifecycleError

from .auth.base import AuthProvider
from .lifecycle import SecurityComponent
from .limits.base import RateLimiter
from .stores.base import ConsumerStore

ComponentT = TypeVar("ComponentT", bound=SecurityComponent)


class ComponentRegistry(Generic[ComponentT]):
    """Typed name registry for one category of security component."""

    def __init__(self, component_kind: str) -> None:
        self.component_kind = component_kind
        self._components: dict[str, ComponentT] = {}
        self._all_cache: tuple[ComponentT, ...] | None = None

    def register(self, component: ComponentT) -> None:
        if not component.name:
            raise ValueError(f"{self.component_kind} name cannot be empty")
        if component.name in self._components:
            msg = f"{self.component_kind} already registered: {component.name}"
            raise ValueError(msg)
        self._components[component.name] = component
        self._all_cache = None

    def get(self, name: str) -> ComponentT:
        return self._components[name]

    def get_optional(self, name: str) -> ComponentT | None:
        return self._components.get(name)

    def contains(self, name: str) -> bool:
        return name in self._components

    def names(self) -> tuple[str, ...]:
        return tuple(self._components)

    def all(self) -> tuple[ComponentT, ...]:
        if self._all_cache is None:
            self._all_cache = tuple(self._components.values())
        return self._all_cache

    def clear(self) -> None:
        self._components.clear()
        self._all_cache = None


class AuthProviderRegistry(ComponentRegistry[AuthProvider]):
    def __init__(self) -> None:
        super().__init__("Auth provider")


class ConsumerStoreRegistry(ComponentRegistry[ConsumerStore]):
    def __init__(self) -> None:
        super().__init__("Consumer store")


class RateLimiterRegistry(ComponentRegistry[RateLimiter]):
    def __init__(self) -> None:
        super().__init__("Rate limiter")


class SecurityRegistry:
    """Aggregate security registry with dependency-ordered lifecycle management."""

    def __init__(self) -> None:
        self.consumer_stores = ConsumerStoreRegistry()
        self.auth_providers = AuthProviderRegistry()
        self.rate_limiters = RateLimiterRegistry()
        self.stores = self.consumer_stores
        self.auth = self.auth_providers
        self.limiters = self.rate_limiters

    async def connect_all(self) -> None:
        connected: list[SecurityComponent] = []
        try:
            for component in self._components_in_dependency_order():
                await component.ensure_connected()
                connected.append(component)
        except Exception:
            await self.close_all(connected)
            raise

    async def close_all(self, components: Sequence[SecurityComponent] | None = None) -> None:
        selected = list(components or self._components_in_dependency_order())
        errors: list[Exception] = []
        for component in reversed(selected):
            try:
                await component.close()
            except Exception as exc:  # pragma: no cover - defensive lifecycle cleanup
                errors.append(exc)
        if errors:
            raise SecurityLifecycleError(
                "One or more security components failed to close",
                details={"errors": [str(error) for error in errors]},
            )

    async def disconnect_all(self) -> None:
        await self.close_all()

    def clear(self) -> None:
        self.limiters.clear()
        self.auth.clear()
        self.stores.clear()

    def _components_in_dependency_order(self) -> tuple[SecurityComponent, ...]:
        return (*self.stores.all(), *self.auth.all(), *self.limiters.all())


security = SecurityRegistry()
