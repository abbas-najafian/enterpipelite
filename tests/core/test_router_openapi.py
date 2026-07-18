from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

from enterpipelite import CategoryDefinition, EnterPipeApp, Principal, get, post
from enterpipelite.security import (
    AuthOpenAPIDefinition,
    AuthProvider,
    AuthProviderCapabilities,
    AuthRequirement,
    SecurityRegistry,
)


class OpenAPIProvider(AuthProvider):
    def __init__(self, name: str, definition: AuthOpenAPIDefinition) -> None:
        super().__init__(name)
        self.definition = definition
        self.connected = 0

    @property
    def capabilities(self) -> AuthProviderCapabilities:
        return AuthProviderCapabilities(supports_openapi=True)

    async def connect(self) -> None:
        self.connected += 1

    async def authenticate(
        self, request: Request, requirement: AuthRequirement
    ) -> Principal | None:
        return None

    def openapi_definition(self) -> AuthOpenAPIDefinition:
        return self.definition


def test_query_signature_appears_in_openapi() -> None:
    @get("/hello")
    async def hello(name: str) -> dict[str, str]:
        return {"message": name}

    app = EnterPipeApp().build()
    schema = TestClient(app).get("/openapi.json").json()

    parameters = schema["paths"]["/hello"]["get"]["parameters"]
    assert parameters[0]["name"] == "name"
    assert parameters[0]["schema"]["type"] == "string"


def test_decorator_body_schema_appears_in_openapi() -> None:
    @post("/items", body={"name": {"type": "str", "min_length": 2}, "price": float})
    async def create_item(payload: dict[str, object]) -> dict[str, object]:
        return payload

    app = EnterPipeApp().build()
    schema = TestClient(app).get("/openapi.json").json()

    body_ref = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    model_name = body_ref.rsplit("/", 1)[-1]
    model = schema["components"]["schemas"][model_name]
    assert model["properties"]["name"]["minLength"] == 2
    assert model["properties"]["price"]["type"] == "number"


def test_openapi_documents_response_envelope_and_error_responses() -> None:
    @get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    schema = TestClient(EnterPipeApp().build()).get("/openapi.json").json()
    operation = schema["paths"]["/ping"]["get"]

    assert "ResponseEnvelope" in schema["components"]["schemas"]
    assert operation["operationId"] == "get_ping"
    assert "422" in operation["responses"]
    assert "502" in operation["responses"]


def test_provider_openapi_api_key_jwt_oidc_without_connecting() -> None:
    security_registry = SecurityRegistry()
    security_registry.auth.register(
        OpenAPIProvider(
            "keys",
            AuthOpenAPIDefinition(
                "PartnerApiKey",
                {"type": "apiKey", "in": "header", "name": "X-Partner-Key"},
            ),
        )
    )
    security_registry.auth.register(
        OpenAPIProvider(
            "jwt",
            AuthOpenAPIDefinition(
                "JwtBearer", {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
            ),
        )
    )
    security_registry.auth.register(
        OpenAPIProvider(
            "oidc",
            AuthOpenAPIDefinition(
                "CompanyOidc",
                {
                    "type": "openIdConnect",
                    "openIdConnectUrl": "https://issuer.test/.well-known/openid-configuration",
                },
                scopes={"read": "Read access"},
            ),
        )
    )

    @get("/key-secure", auth={"provider": "keys", "scopes": ["read"]})
    async def key_secure(principal: Principal) -> None:
        return None

    @get("/jwt-secure", auth={"provider": "jwt", "scopes": ["read"]})
    async def jwt_secure(principal: Principal) -> None:
        return None

    @get("/oidc-secure", auth={"provider": "oidc", "scopes": ["read"]})
    async def oidc_secure(principal: Principal) -> None:
        return None

    @get("/optional-key", auth={"provider": "keys", "optional": True})
    async def optional_key() -> None:
        return None

    schema = (
        TestClient(EnterPipeApp(security_registry=security_registry).build())
        .get("/openapi.json")
        .json()
    )

    assert schema["components"]["securitySchemes"] == {
        "PartnerApiKey": {"type": "apiKey", "in": "header", "name": "X-Partner-Key"},
        "JwtBearer": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
        "CompanyOidc": {
            "type": "openIdConnect",
            "openIdConnectUrl": "https://issuer.test/.well-known/openid-configuration",
        },
    }
    assert schema["paths"]["/key-secure"]["get"]["security"] == [{"PartnerApiKey": []}]
    assert schema["paths"]["/jwt-secure"]["get"]["security"] == [{"JwtBearer": []}]
    oidc_operation = schema["paths"]["/oidc-secure"]["get"]
    assert oidc_operation["security"] == [{"CompanyOidc": ["read"]}]
    assert oidc_operation["x-enterpipe-required-scopes"] == ["read"]
    assert schema["paths"]["/optional-key"]["get"]["security"] == [
        {"PartnerApiKey": []},
        {},
    ]
    assert all(provider.connected == 0 for provider in security_registry.auth.all())


def test_public_endpoint_has_no_security_and_rate_limit_metadata_is_documented() -> None:
    security_registry = SecurityRegistry()
    from enterpipelite.security import InMemoryRateLimiter

    security_registry.limiters.register(InMemoryRateLimiter("default"))

    @get("/public")
    async def public() -> None:
        return None

    @get(
        "/ip-limited",
        rate_limit={"requests": 10, "window_seconds": 60, "partition_by": "ip"},
    )
    async def ip_limited() -> None:
        return None

    schema = (
        TestClient(EnterPipeApp(security_registry=security_registry).build())
        .get("/openapi.json")
        .json()
    )

    assert "security" not in schema["paths"]["/public"]["get"]
    limited = schema["paths"]["/ip-limited"]["get"]
    assert limited["x-enterpipe-rate-limit"] == {
        "requests": 10,
        "window_seconds": 60.0,
        "limiter": "default",
        "partition_by": "ip",
        "bucket": "GET:/ip-limited",
    }
    assert "429" in limited["responses"]
    assert "503" in limited["responses"]


def test_cache_metadata_appears_in_openapi() -> None:
    @get("/cached/{item_id}", cache={"provider": "default", "ttl": 60, "key_fields": ["item_id"]})
    async def cached(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()

    assert schema["paths"]["/cached/{item_id}"]["get"]["x-enterpipe-cache"] == {
        "enabled": True,
        "provider": "default",
        "ttl_seconds": 60,
        "key_fields": ["item_id"],
    }


def test_endpoint_mode_metadata_for_handler_endpoint() -> None:
    @post("/custom", body={"name": str})
    async def custom(payload: dict[str, object]) -> dict[str, object]:
        return {"normalized": payload["name"]}

    schema = TestClient(EnterPipeApp().build()).get("/openapi.json").json()

    assert schema["paths"]["/custom"]["post"]["x-enterpipe-mode"] == "handler"


def test_endpoint_mode_metadata_for_operation_endpoint() -> None:
    @get("/operation", operations=[{"resource": "db", "action": "read", "result_name": "row"}])
    async def operation() -> None:
        return None

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()

    assert schema["paths"]["/operation"]["get"]["x-enterpipe-mode"] == "operation"


def test_endpoint_mode_metadata_for_hybrid_endpoint() -> None:
    @get("/hybrid", operations=[{"resource": "db", "action": "read", "result_name": "row"}])
    async def hybrid(row: dict[str, object]) -> dict[str, object]:
        return row

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()

    assert schema["paths"]["/hybrid"]["get"]["x-enterpipe-mode"] == "hybrid"


def test_operation_injected_parameters_are_hidden_from_openapi() -> None:
    @post(
        "/items",
        body={"name": str},
        operations=[{"resource": "db", "action": "insert", "result_name": "created_item"}],
    )
    async def create_item(created_item: dict[str, object]) -> dict[str, object]:
        return created_item

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()

    assert schema["paths"]["/items"]["post"].get("parameters", []) == []
    assert "requestBody" in schema["paths"]["/items"]["post"]


def test_operation_pipeline_metadata_appears_in_openapi() -> None:
    def before(params, **kwargs):
        return params

    def after(result, **kwargs):
        return result

    @get(
        "/pipeline-openapi",
        operations=[
            {
                "resource": "db",
                "action": "read",
                "result_name": "row",
                "before": before,
                "after": after,
            }
        ],
    )
    async def pipeline_openapi() -> None:
        return None

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()
    operation = schema["paths"]["/pipeline-openapi"]["get"]["x-enterpipe-operations"][0]

    assert operation["pipeline"] == {"before": True, "after": True}
    assert "before" not in operation or operation["before"] is not before
    assert "after" not in operation or operation["after"] is not after


def test_enterpipe_categories_merge_with_fastapi_openapi_tags() -> None:
    @get("/products", category="Products")
    async def products() -> None:
        return None

    schema = (
        TestClient(
            EnterPipeApp(
                openapi_tags=[
                    {"name": "Existing", "description": "Preserved"},
                    {"name": "Products", "description": "FastAPI description"},
                ],
                categories=[CategoryDefinition("Products", description="EnterPipe description")],
            ).build()
        )
        .get("/openapi.json")
        .json()
    )

    assert schema["tags"] == [
        {"name": "Existing", "description": "Preserved"},
        {"name": "Products", "description": "EnterPipe description"},
    ]


def test_categories_group_operations_in_openapi() -> None:
    @get("/products", category="Products")
    async def products() -> list[dict[str, object]]:
        return []

    schema = (
        TestClient(
            EnterPipeApp(
                categories=[CategoryDefinition("Products", description="Product catalog", order=10)]
            ).build()
        )
        .get("/openapi.json")
        .json()
    )

    assert schema["paths"]["/products"]["get"]["tags"] == ["Products"]
    assert schema["paths"]["/products"]["get"]["x-enterpipe-categories"] == ["Products"]
    assert schema["tags"] == [{"name": "Products", "description": "Product catalog"}]


def test_default_operation_result_name_is_hidden_and_marks_hybrid() -> None:
    @get("/default-operation", operations=[{"resource": "db", "action": "read"}])
    async def default_operation(operation_1: dict[str, object]) -> dict[str, object]:
        return operation_1

    schema = TestClient(EnterPipeApp(validate_resources=False).build()).get("/openapi.json").json()
    operation = schema["paths"]["/default-operation"]["get"]

    assert operation["x-enterpipe-mode"] == "hybrid"
    assert operation.get("parameters", []) == []


def test_body_field_choices_are_rendered_as_enum() -> None:
    @post("/status", body={"state": {"type": "str", "choices": ["new", "done"]}})
    async def set_status(payload: dict[str, object]) -> dict[str, object]:
        return payload

    schema = TestClient(EnterPipeApp().build()).get("/openapi.json").json()
    body_ref = schema["paths"]["/status"]["post"]["requestBody"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    model_name = body_ref.rsplit("/", 1)[-1]

    assert schema["components"]["schemas"][model_name]["properties"]["state"]["enum"] == [
        "new",
        "done",
    ]


def test_many_endpoints_build_openapi_without_connecting_resources() -> None:
    for index in range(150):

        @get(f"/bulk/{index}")
        async def bulk(index: int = index) -> dict[str, int]:
            return {"index": index}

    schema = TestClient(EnterPipeApp().build()).get("/openapi.json").json()

    assert len([path for path in schema["paths"] if path.startswith("/bulk/")]) == 150
