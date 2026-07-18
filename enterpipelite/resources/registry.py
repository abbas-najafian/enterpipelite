from __future__ import annotations

from collections.abc import Sequence

from enterpipelite.core.exceptions import ResourceError

from .base import ResourceProvider


class ResourceRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, ResourceProvider] = {}
        self._all_cache: tuple[ResourceProvider, ...] | None = None

    def register(self, provider: ResourceProvider) -> None:
        if provider.name in self._providers:
            msg = f"Resource provider already registered: {provider.name}"
            raise ValueError(msg)
        self._providers[provider.name] = provider
        self._all_cache = None

    def get(self, name: str) -> ResourceProvider:
        return self._providers[name]

    def get_optional(self, name: str) -> ResourceProvider | None:
        return self._providers.get(name)

    def contains(self, name: str) -> bool:
        return name in self._providers

    def names(self) -> tuple[str, ...]:
        return tuple(self._providers)

    def all(self) -> tuple[ResourceProvider, ...]:
        if self._all_cache is None:
            self._all_cache = tuple(self._providers.values())
        return self._all_cache

    async def connect_all(self, names: Sequence[str] | None = None) -> None:
        selected = self._select(names)
        connected: list[ResourceProvider] = []
        try:
            for provider in selected:
                await provider.ensure_connected()
                connected.append(provider)
        except Exception:
            await self.close_all(connected)
            raise

    async def close_all(self, providers: Sequence[ResourceProvider] | None = None) -> None:
        selected = list(providers or self.all())
        errors: list[Exception] = []
        for provider in reversed(selected):
            try:
                await provider.close()
            except Exception as exc:  # pragma: no cover - defensive lifecycle cleanup
                errors.append(exc)
        if errors:
            raise ResourceError(
                "One or more resource providers failed to close",
                details={"errors": [str(error) for error in errors]},
            )

    async def disconnect_all(self) -> None:
        await self.close_all()

    def _select(self, names: Sequence[str] | None) -> list[ResourceProvider]:
        if names is None:
            return list(self.all())
        return [self.get(name) for name in names]

    def clear(self) -> None:
        self._providers.clear()
        self._all_cache = None


resources = ResourceRegistry()
