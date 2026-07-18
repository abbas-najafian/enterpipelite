from __future__ import annotations

from fastapi.testclient import TestClient

from enterpipelite.core.registry import registry as global_endpoint_registry
from enterpipelite.resources.registry import resources as global_resource_registry
from enterpipelite.security.registry import security as global_security_registry
from examples import (
    api_key_consumers,
    api_key_rotation,
    custom_auth_provider,
    full_json_forwarding,
    jwt_auth,
    multiple_auth_providers,
    multiple_databases,
    multiple_webapis,
    oidc_resource_server,
    outbound_post_transform,
    rate_limited_consumers,
)
from examples.basic_app import app
from examples.crud_table import app as crud_table_module
from examples.endpoint_modes import app as endpoint_modes_app
from examples.kafka_events import app as kafka_events_app
from examples.pipeline_callbacks import app as pipeline_callbacks_app
from examples.redis_datasource import app as redis_datasource_app
from examples.redis_response_cache import app as redis_response_cache_app
from templates.container_app.app import main as container_app


def test_basic_example_runs() -> None:
    response = TestClient(app).get("/hello", params={"name": "EnterPipeLite"})

    assert response.status_code == 200
    assert response.json()["data"] == {"message": "Hello EnterPipeLite"}


def test_security_examples_build_with_isolated_registries() -> None:
    examples = (
        (
            api_key_consumers,
            "EnterPipeLite API-Key Consumers Example",
            ("partner-api-keys",),
            (),
        ),
        (
            api_key_rotation,
            "EnterPipeLite API-Key Rotation Example",
            ("rotating-partner-keys",),
            (),
        ),
        (jwt_auth, "EnterPipeLite JWT Authentication Example", ("access-tokens",), ()),
        (
            oidc_resource_server,
            "EnterPipeLite OIDC Resource Server Example",
            ("company-oidc",),
            (),
        ),
        (
            rate_limited_consumers,
            "EnterPipeLite Rate-Limited Consumers Example",
            ("export-api-keys",),
            ("consumer-limits",),
        ),
        (
            custom_auth_provider,
            "EnterPipeLite Custom Auth Provider Example",
            ("upstream-identity",),
            (),
        ),
        (
            multiple_auth_providers,
            "EnterPipeLite Multiple Auth Providers Example",
            ("partner-jwt", "staff-jwt", "company-oidc"),
            (),
        ),
    )

    for example, title, auth_providers, rate_limiters in examples:
        assert example.app.title == title
        assert example.registry is not global_endpoint_registry
        assert example.resource_registry is not global_resource_registry
        assert example.security_registry is not global_security_registry
        assert len(example.registry.all()) == len(auth_providers)
        assert example.resource_registry.all() == ()
        assert all(example.security_registry.auth.contains(provider) for provider in auth_providers)
        assert all(
            not global_security_registry.auth.contains(provider) for provider in auth_providers
        )
        assert all(
            example.security_registry.limiters.contains(limiter) for limiter in rate_limiters
        )
        assert all(
            not global_security_registry.limiters.contains(limiter) for limiter in rate_limiters
        )

    example_paths = {
        endpoint.path for example, *_ in examples for endpoint in example.registry.all()
    }
    assert not example_paths.intersection(
        {endpoint.path for endpoint in global_endpoint_registry.all()}
    )


def test_jwt_and_oidc_openapi_are_network_free(monkeypatch) -> None:
    def fail_network(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("OpenAPI generation must not perform network I/O")

    monkeypatch.setattr("httpx.AsyncClient.get", fail_network)
    jwt_schema = jwt_auth.app.openapi()
    oidc_schema = oidc_resource_server.app.openapi()

    assert jwt_schema["components"]["securitySchemes"]["AccessTokensJwt"] == {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    assert oidc_schema["components"]["securitySchemes"]["CompanyOidcOidc"] == {
        "type": "openIdConnect",
        "openIdConnectUrl": ("https://identity.example.invalid/.well-known/openid-configuration"),
    }

    multiple_schema = multiple_auth_providers.app.openapi()
    assert set(multiple_schema["components"]["securitySchemes"]) == {
        "PartnerJwtJwt",
        "StaffJwtJwt",
        "CompanyOidcOidc",
    }
    assert multiple_schema["paths"]["/partner-profile"]["get"]["security"] == [
        {"PartnerJwtJwt": []}
    ]
    assert multiple_schema["paths"]["/staff-profile"]["get"]["security"] == [{"StaffJwtJwt": []}]
    assert multiple_schema["paths"]["/company-reports"]["get"]["security"] == [
        {"CompanyOidcOidc": ["reports:read"]}
    ]


def test_all_public_examples_build_without_global_registry_mutation() -> None:
    public_examples = (
        full_json_forwarding,
        multiple_databases,
        multiple_webapis,
        outbound_post_transform,
        crud_table_module,
    )

    assert global_endpoint_registry.all() == ()
    assert global_resource_registry.all() == ()
    assert global_security_registry.auth.all() == ()
    for example in public_examples:
        schema = example.app.openapi()
        assert schema["info"]["title"] == example.app.title
        assert example.registry is not global_endpoint_registry
        assert example.resource_registry is not global_resource_registry
        assert example.security_registry is not global_security_registry


def test_container_reference_app_health_and_registry_isolation() -> None:
    assert container_app.registry is not global_endpoint_registry
    assert container_app.resource_registry is not global_resource_registry
    assert container_app.security_registry is not global_security_registry

    with TestClient(container_app.app) as client:
        assert client.get("/health/live").json() == {"status": "alive"}
        assert client.get("/health/startup").json() == {"status": "started"}
        assert client.get("/health/ready").json() == {"status": "ready", "checks": {}}
        assert client.get("/hello", params={"name": "Kubernetes"}).json()["data"] == {
            "message": "Hello Kubernetes"
        }


def test_redis_response_cache_example_imports() -> None:
    assert redis_response_cache_app.title == "EnterPipeLite Redis Response Cache Example"


def test_redis_datasource_example_imports() -> None:
    assert redis_datasource_app.title == "EnterPipeLite Redis Datasource Example"


def test_kafka_events_example_imports() -> None:
    assert kafka_events_app.title == "EnterPipeLite Kafka Events Example"


def test_pipeline_callbacks_example_imports() -> None:
    assert pipeline_callbacks_app.title == "EnterPipeLite Pipeline Callback Example"


def test_endpoint_modes_example_runs_handler_mode() -> None:
    response = TestClient(endpoint_modes_app).post(
        "/handler/products", json={"name": "demo product", "price": 12.5}
    )

    assert response.status_code == 201
    assert response.json()["data"] == {"id": 1, "name": "Demo Product", "price": 12.5}


def test_endpoint_modes_example_runs_operation_and_hybrid_modes() -> None:
    client = TestClient(endpoint_modes_app)

    assert client.get("/operation/products/7").json()["data"] == {"id": 7, "name": "Demo"}
    assert client.get("/hybrid/products/8").json()["data"] == {
        "product": {"id": 8, "name": "Demo"},
        "source": "handler",
        "path_id": 8,
    }
