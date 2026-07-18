from __future__ import annotations

import pytest

from enterpipelite.core.registry import category_registry, registry
from enterpipelite.resources.plugins import clear_plugin_cache
from enterpipelite.resources.registry import resources
from enterpipelite.security.auth.plugins import clear_auth_provider_plugin_cache
from enterpipelite.security.limits.plugins import clear_rate_limiter_plugin_cache
from enterpipelite.security.registry import security
from enterpipelite.security.stores.plugins import clear_consumer_store_plugin_cache


@pytest.fixture(autouse=True)
def clear_registries() -> None:
    registry.clear()
    category_registry.clear()
    resources.clear()
    security.clear()
    clear_plugin_cache()
    clear_auth_provider_plugin_cache()
    clear_consumer_store_plugin_cache()
    clear_rate_limiter_plugin_cache()
