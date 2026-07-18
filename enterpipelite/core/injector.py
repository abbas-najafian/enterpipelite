from __future__ import annotations

from enterpipelite.resources.registry import ResourceRegistry, resources


def get_resource_registry() -> ResourceRegistry:
    return resources
