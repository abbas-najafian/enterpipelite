from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from enterpipelite import (
    AuthRequirement,
    EnterPipeApp,
    InMemoryCacheProvider,
    Principal,
    SecurityConfigurationError,
    get,
)
from enterpipelite.core.context import RequestContext
from enterpipelite.core.exceptions import AuthenticationError
from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.registry import ResourceRegistry
from enterpipelite.security import (
    ApiKeyAuthProvider,
    AuthOpenAPIDefinition,
    AuthProvider,
    AuthProviderCapabilities,
    Consumer,
    ConsumerCredential,
    ConsumerStore,
    Credential,
    InMemoryRateLimiter,
    SecurityRegistry,
    api_key_digest,
)


class MemoryStore(ConsumerStore):
    def __init__(self, pairs: list[ConsumerCredential]) -> None:
        super().__init__("memory")
        self.pairs = {pair.credential.digest: pair for pair in pairs}

    async def get_consumer(self, consumer_id: str) -> Consumer | None:
        return next(
            (pair.consumer for pair in self.pairs.values() if pair.consumer.id == consumer_id),
            None,
        )

    async def get_credential(self, kind: str, identifier: str) -> ConsumerCredential | None:
        return self.pairs.get(identifier) if kind == "api_key" else None


class FakeAuthProvider(AuthProvider):
    def __init__(
        self,
        name: str = "custom",
        *,
        accepted_token: str = "valid",
        subject: str = "subject-1",
    ) -> None:
        super().__init__(name)
        self.accepted_token = accepted_token
        self.subject = subject
        self.connected = 0
        self.closed = 0
        self.authentication_calls = 0

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities(supports_challenge=True, supports_openapi=True)

    async def connect(self) -> None:
        self.connected += 1

    async def close(self) -> None:
        self.closed += 1
        await super().close()

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        self.authentication_calls += 1
        token = request.headers.get("X-Custom-Auth")
        if token is None:
            return None
        if token != self.accepted_token:
            raise AuthenticationError("invalid", headers=self.challenge_headers(requirement))
        return Principal(
            subject=self.subject,
            provider=self.name,
            consumer_id=f"consumer-{self.name}",
            cache_partition=f"consumer:{self.name}",
            scopes={"read"},
        )

    def challenge_headers(self, requirement: AuthRequirement) -> Mapping[str, str]:
        return {"WWW-Authenticate": f'Custom realm="{self.name}"'}

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return AuthOpenAPIDefinition(
            name=f"{self.name.title()}Auth",
            scheme={"type": "apiKey", "in": "header", "name": "X-Custom-Auth"},
        )


class PrincipalCaptureProvider(ResourceProvider):
    def __init__(self) -> None:
        super().__init__("capture")
        self.principal: Principal | None = None

    async def execute(
        self,
        operation: ResourceOperation,
        params: Mapping[str, Any],
        context: RequestContext | None = None,
    ) -> Any:
        assert context is not None
        self.principal = context.principal
        return {"subject": context.principal.subject if context.principal else None}


def _security_with_custom(*, rate_limit: bool = False) -> tuple[SecurityRegistry, FakeAuthProvider]:
    security_registry = SecurityRegistry()
    provider = FakeAuthProvider()
    security_registry.auth.register(provider)
    if rate_limit:
        security_registry.limiters.register(InMemoryRateLimiter("default"))
    return security_registry, provider


def _consumer_pair(raw_key: str, credential_id: str, *, pepper: str) -> ConsumerCredential:
    consumer = Consumer(id="orders", scopes={"read"})
    credential = Credential(
        id=credential_id,
        consumer_id=consumer.id,
        digest=api_key_digest(raw_key, pepper=pepper),
    )
    return ConsumerCredential(consumer, credential)


def test_custom_auth_provider_contract_principal_injection_and_request_state() -> None:
    security_registry, _ = _security_with_custom()

    @get("/secure", auth={"provider": "custom", "scopes": ["read"]})
    async def secure(principal: Principal) -> dict[str, str | None]:
        context = principal
        return {"subject": context.subject, "consumer": context.consumer_id}

    client = TestClient(EnterPipeApp(security_registry=security_registry).build())

    response = client.get("/secure", headers={"X-Custom-Auth": "valid"})
    missing = client.get("/secure")

    assert response.status_code == 200
    assert response.json()["data"] == {"subject": "subject-1", "consumer": "consumer-custom"}
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == 'Custom realm="custom"'


def test_different_endpoints_use_only_their_selected_auth_provider() -> None:
    security_registry = SecurityRegistry()
    partner = FakeAuthProvider("partner", accepted_token="partner-token", subject="partner-user")
    staff = FakeAuthProvider("staff", accepted_token="staff-token", subject="staff-user")
    security_registry.auth.register(partner)
    security_registry.auth.register(staff)

    @get("/partner", auth={"provider": "partner"})
    async def partner_endpoint(principal: Principal) -> dict[str, str]:
        return {"provider": principal.provider, "subject": principal.subject}

    @get("/staff", auth={"provider": "staff"})
    async def staff_endpoint(principal: Principal) -> dict[str, str]:
        return {"provider": principal.provider, "subject": principal.subject}

    @get("/optional", auth={"provider": "staff", "optional": True})
    async def optional_endpoint() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(EnterPipeApp(security_registry=security_registry).build())

    partner_response = client.get("/partner", headers={"X-Custom-Auth": "partner-token"})
    assert partner_response.status_code == 200
    assert partner_response.json()["data"] == {
        "provider": "partner",
        "subject": "partner-user",
    }
    assert partner.authentication_calls == 1
    assert staff.authentication_calls == 0
    assert partner.connected == 1
    assert staff.connected == 0

    wrong_provider = client.get("/partner", headers={"X-Custom-Auth": "staff-token"})
    assert wrong_provider.status_code == 401
    assert wrong_provider.headers["www-authenticate"] == 'Custom realm="partner"'
    assert partner.authentication_calls == 2
    assert staff.authentication_calls == 0

    staff_response = client.get("/staff", headers={"X-Custom-Auth": "staff-token"})
    assert staff_response.status_code == 200
    assert staff_response.json()["data"] == {"provider": "staff", "subject": "staff-user"}
    assert staff.authentication_calls == 1

    anonymous = client.get("/optional")
    invalid = client.get("/optional", headers={"X-Custom-Auth": "invalid"})
    assert anonymous.status_code == 200
    assert invalid.status_code == 401
    assert invalid.headers["www-authenticate"] == 'Custom realm="staff"'


def test_operation_callbacks_and_provider_receive_principal() -> None:
    security_registry, _ = _security_with_custom()
    resource_registry = ResourceRegistry()
    capture = PrincipalCaptureProvider()
    resource_registry.register(capture)
    callback_principal: Principal | None = None

    def before(params: dict[str, Any], *, context: RequestContext, **_: Any) -> dict[str, Any]:
        nonlocal callback_principal
        callback_principal = context.principal
        return params

    @get(
        "/operation-secure",
        auth={"provider": "custom"},
        operations=[
            {
                "resource": "capture",
                "action": "read",
                "result_name": "result",
                "before": before,
            }
        ],
    )
    async def operation_secure(result: dict[str, Any]) -> dict[str, Any]:
        return result

    response = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    ).get("/operation-secure", headers={"X-Custom-Auth": "valid"})

    assert response.status_code == 200
    assert response.json()["data"] == {"subject": "subject-1"}
    assert callback_principal is not None and callback_principal.subject == "subject-1"
    assert capture.principal is callback_principal


def test_missing_named_provider_fails_at_build_time() -> None:
    security_registry = SecurityRegistry()
    security_registry.auth.register(FakeAuthProvider("available"))

    @get("/missing", auth={"provider": "missing", "optional": True})
    async def missing() -> None:
        return None

    with pytest.raises(SecurityConfigurationError) as missing_provider:
        EnterPipeApp(security_registry=security_registry).build()

    assert missing_provider.value.details == {"provider": "missing"}


def test_authenticated_cache_falls_back_to_stable_principal_identity() -> None:
    class SubjectOnlyAuth(FakeAuthProvider):
        async def authenticate(
            self, request: Request, requirement: AuthRequirement
        ) -> Principal | None:
            self.authentication_calls += 1
            token = request.headers.get("X-Custom-Auth")
            if token is None:
                return None
            return Principal(subject=token, provider=self.name)

    security_registry = SecurityRegistry()
    security_registry.auth.register(SubjectOnlyAuth())
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @get("/subject-cache", auth={"provider": "custom"}, cache=True)
    async def subject_cache(principal: Principal) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"subject": principal.subject, "calls": calls}

    client = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    )

    first = client.get("/subject-cache", headers={"X-Custom-Auth": "alice"})
    second = client.get("/subject-cache", headers={"X-Custom-Auth": "bob"})
    repeated = client.get("/subject-cache", headers={"X-Custom-Auth": "alice"})

    assert first.json()["data"] == {"subject": "alice", "calls": 1}
    assert second.json()["data"] == {"subject": "bob", "calls": 2}
    assert repeated.json()["data"] == first.json()["data"]
    assert repeated.json()["meta"]["cache_hit"] is True


def test_optional_auth_rejects_authenticated_rate_limit_partition_at_build() -> None:
    security_registry, _ = _security_with_custom(rate_limit=True)

    @get(
        "/optional-limited",
        auth={"provider": "custom", "optional": True},
        rate_limit={"requests": 1, "partition_by": "principal"},
    )
    async def optional_limited() -> None:
        return None

    with pytest.raises(SecurityConfigurationError) as captured:
        EnterPipeApp(security_registry=security_registry).build()

    assert captured.value.details == {
        "partition_by": "principal",
        "endpoint": "/optional-limited",
    }


def test_validate_security_false_defers_missing_provider_resolution() -> None:
    @get("/deferred", auth={"provider": "missing"})
    async def deferred() -> None:
        return None

    app = EnterPipeApp(
        security_registry=SecurityRegistry(),
        validate_security=False,
    ).build()
    client = TestClient(app)

    schema = client.get("/openapi.json")
    response = client.get("/deferred")

    assert schema.status_code == 200
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "security_configuration_error"


def test_operation_only_endpoint_ignores_principal_parameter_for_dispatch() -> None:
    security_registry, _ = _security_with_custom()
    resource_registry = ResourceRegistry()
    resource_registry.register(PrincipalCaptureProvider())
    handler_called = False

    @get(
        "/operation-principal",
        auth={"provider": "custom"},
        operations=[{"resource": "capture", "action": "read"}],
    )
    async def operation_principal(principal: Principal) -> dict[str, bool]:
        nonlocal handler_called
        handler_called = True
        return {"called": True}

    response = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    ).get("/operation-principal", headers={"X-Custom-Auth": "valid"})

    assert response.status_code == 200
    assert response.json()["data"] == {"subject": "subject-1"}
    assert handler_called is False


def test_named_api_key_rotation_shares_consumer_cache(monkeypatch) -> None:
    pepper = "runtime-pepper"
    monkeypatch.setenv("API_KEY_PEPPER", pepper)
    store = MemoryStore(
        [
            _consumer_pair("key-one", "credential-1", pepper=pepper),
            _consumer_pair("key-two", "credential-2", pepper=pepper),
        ]
    )
    security_registry = SecurityRegistry()
    security_registry.auth.register(
        ApiKeyAuthProvider("partner", store=store, pepper_env="API_KEY_PEPPER")
    )
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @get("/rotated", auth={"provider": "partner"}, cache=True)
    async def rotated(principal: Principal) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"calls": calls, "consumer": principal.consumer_id}

    client = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    )

    first = client.get("/rotated", headers={"X-API-Key": "key-one"})
    second = client.get("/rotated", headers={"X-API-Key": "key-two"})

    assert first.json()["data"] == {"calls": 1, "consumer": "orders"}
    assert second.json()["data"] == first.json()["data"]
    assert second.json()["meta"]["cache_hit"] is True
    assert calls == 1


def test_rate_limit_boundary_headers_429_and_cache_hits_count() -> None:
    security_registry, _ = _security_with_custom(rate_limit=True)
    resource_registry = ResourceRegistry()
    resource_registry.register(InMemoryCacheProvider("default"))
    calls = 0

    @get(
        "/limited",
        auth={"provider": "custom"},
        rate_limit={"requests": 2, "window_seconds": 60},
        cache=True,
    )
    async def limited() -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"calls": calls}

    client = TestClient(
        EnterPipeApp(
            resource_registry=resource_registry,
            security_registry=security_registry,
        ).build()
    )
    headers = {"X-Custom-Auth": "valid"}

    first = client.get("/limited", headers=headers)
    second = client.get("/limited", headers=headers)
    rejected = client.get("/limited", headers=headers)

    assert first.status_code == 200 and first.headers["ratelimit-remaining"] == "1"
    assert second.status_code == 200 and second.headers["ratelimit-remaining"] == "0"
    assert second.json()["meta"]["cache_hit"] is True
    assert rejected.status_code == 429
    assert rejected.json()["error"]["code"] == "rate_limit_exceeded"
    assert rejected.headers["ratelimit-limit"] == "2"
    assert rejected.headers["ratelimit-remaining"] == "0"
    assert "retry-after" in rejected.headers
    assert calls == 1


def test_security_lifecycle_eager_before_resources_and_reverse_shutdown() -> None:
    events: list[str] = []

    class OrderedAuth(FakeAuthProvider):
        async def connect(self) -> None:
            events.append("security-connect")
            await super().connect()

        async def close(self) -> None:
            events.append("security-close")
            await super().close()

    class OrderedResource(ResourceProvider):
        def __init__(self) -> None:
            super().__init__("resource")

        async def connect(self) -> None:
            events.append("resource-connect")

        async def close(self) -> None:
            events.append("resource-close")
            await super().close()

        async def execute(
            self,
            operation: ResourceOperation,
            params: Mapping[str, Any],
            context: RequestContext | None = None,
        ) -> Any:
            return None

    security_registry = SecurityRegistry()
    security_registry.auth.register(OrderedAuth())
    resource_registry = ResourceRegistry()
    resource_registry.register(OrderedResource())

    with TestClient(
        EnterPipeApp(
            security_registry=security_registry,
            resource_registry=resource_registry,
            eager_security=True,
            eager_resources=True,
        ).build()
    ):
        assert events == ["security-connect", "resource-connect"]

    assert events == [
        "security-connect",
        "resource-connect",
        "resource-close",
        "security-close",
    ]
