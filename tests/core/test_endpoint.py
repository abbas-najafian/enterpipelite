from __future__ import annotations

import pytest

from enterpipelite import AuthRequirement, RateLimitPolicy, get, post
from enterpipelite.core.registry import CacheConfig, CategoryDefinition, registry


def test_ep_registers_endpoint() -> None:
    @get("/items/{item_id}", tags=["items"], summary="Read item")
    async def read_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    endpoints = registry.all()

    assert len(endpoints) == 1
    assert endpoints[0].path == "/items/{item_id}"
    assert endpoints[0].method == "GET"
    assert endpoints[0].handler is read_item
    assert endpoints[0].tags == ("items",)


def test_body_schema_is_normalized() -> None:
    @post("/items", body={"name": {"type": "str", "min_length": 2}})
    async def create_item(payload: dict[str, object]) -> dict[str, object]:
        return payload

    endpoint = registry.all()[0]

    assert endpoint.body_schema[0].name == "name"
    assert endpoint.body_schema[0].field_type is str
    assert endpoint.body_schema[0].min_length == 2


def test_auth_mapping_normalizes_named_provider_requirement() -> None:
    @get(
        "/named",
        auth={
            "provider": "partner",
            "scopes": "read",
            "roles": ["admin"],
            "optional": True,
        },
    )
    async def named() -> None:
        return None

    assert registry.all()[0].auth == AuthRequirement(
        provider="partner", scopes={"read"}, roles={"admin"}, optional=True
    )


def test_auth_mapping_preserves_deprecated_one_provider_alias() -> None:
    with pytest.warns(DeprecationWarning):

        @get("/alias", auth={"providers": ["partner"]})
        async def alias() -> None:
            return None

    assert registry.all()[0].auth == AuthRequirement(provider="partner")


def test_auth_mapping_rejects_missing_or_ambiguous_provider() -> None:
    invalid_auth: tuple[dict[str, object], ...] = (
        {},
        {"provider": ""},
        {"scopes": ["read"]},
        {"providers": []},
        {"providers": ["first", "second"]},
        {"provider": "first", "providers": ["first"]},
    )
    for auth in invalid_auth:
        with pytest.raises(ValueError, match="one provider"):

            @get("/invalid", auth=auth)
            async def invalid() -> None:
                return None


def test_auth_mapping_rejects_legacy_and_unknown_fields() -> None:
    invalid_auth: tuple[dict[str, object], ...] = (
        {"api_key_header": "X-Legacy-Key"},
        {"clients_env": "ENTERPIPE_CLIENTS"},
        {"scheme_name": "LegacyKey"},
        {"providr": "partner"},
        {"provider": "partner", "scope": ["read"]},
    )
    for auth in invalid_auth:
        with pytest.raises(ValueError, match="unsupported fields"):

            @get("/invalid", auth=auth)
            async def invalid() -> None:
                return None


def test_rate_limit_mapping_is_normalized() -> None:
    @get(
        "/limited",
        rate_limit={
            "limit": 5,
            "window": 30,
            "limiter": "shared",
            "partition_by": "principal",
            "bucket": "read-items",
        },
    )
    async def limited() -> None:
        return None

    assert registry.all()[0].rate_limit == RateLimitPolicy(
        requests=5,
        window_seconds=30,
        limiter="shared",
        partition_by="principal",
        bucket="read-items",
    )


def test_cache_true_uses_default_provider() -> None:
    @get("/cached", cache=True)
    async def cached() -> dict[str, bool]:
        return {"ok": True}

    endpoint = registry.all()[0]

    assert endpoint.cache == CacheConfig(enabled=True)


def test_cache_false_disables_cache() -> None:
    @get("/uncached", cache=False)
    async def uncached() -> dict[str, bool]:
        return {"ok": True}

    assert registry.all()[0].cache is None


def test_cache_mapping_is_normalized() -> None:
    @get(
        "/cached/{item_id}",
        cache={"provider": "redis", "ttl": 60, "key_fields": "item_id"},
    )
    async def cached(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    cache = registry.all()[0].cache

    assert cache == CacheConfig(
        enabled=True,
        ttl_seconds=60,
        provider="redis",
        key_fields=("item_id",),
    )


def test_cache_rejects_negative_ttl() -> None:
    with pytest.raises(ValueError):

        @get("/cached", cache={"ttl_seconds": -1})
        async def cached() -> dict[str, bool]:
            return {"ok": True}


def test_operation_callbacks_are_normalized() -> None:
    def before(params, **kwargs):
        return params

    def after(result, **kwargs):
        return result

    @get(
        "/pipeline",
        operations=[{"resource": "db", "action": "read", "before": before, "after": after}],
    )
    async def pipeline() -> None:
        return None

    operation = registry.all()[0].operations[0]

    assert operation.before is before
    assert operation.after is after


def test_operation_callback_aliases_are_normalized() -> None:
    def before(params, **kwargs):
        return params

    def after(result, **kwargs):
        return result

    @get(
        "/pipeline-aliases",
        operations=[
            {
                "resource": "db",
                "action": "read",
                "before_operation": before,
                "after_operation": after,
            }
        ],
    )
    async def pipeline_aliases() -> None:
        return None

    operation = registry.all()[0].operations[0]

    assert operation.before is before
    assert operation.after is after


def test_operation_callback_must_be_callable() -> None:
    with pytest.raises(ValueError):

        @get("/bad-pipeline", operations=[{"resource": "db", "action": "read", "before": "x"}])
        async def bad_pipeline() -> None:
            return None


def test_category_is_normalized_to_tags() -> None:
    @get("/products", category="Products")
    async def products() -> list[dict[str, object]]:
        return []

    endpoint = registry.all()[0]

    assert endpoint.categories == ("Products",)
    assert endpoint.tags == ("Products",)


def test_categories_and_tags_are_combined_without_duplicates() -> None:
    @get(
        "/admin/products",
        categories=[CategoryDefinition("Products"), "Admin"],
        tags=["Admin", "Internal"],
    )
    async def admin_products() -> list[dict[str, object]]:
        return []

    endpoint = registry.all()[0]

    assert endpoint.categories == ("Products", "Admin")
    assert endpoint.tags == ("Products", "Admin", "Internal")
