from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from enterpipelite._version import __version__
from enterpipelite.resources.cache import CacheProvider
from enterpipelite.resources.config import (
    ResourceConfig,
    configure_resources,
    load_resource_config_from_env,
)
from enterpipelite.resources.registry import ResourceRegistry, resources
from enterpipelite.security import (
    AuthRequirement,
    SecurityConfig,
    SecurityManager,
    SecurityRegistry,
    configure_security,
    load_security_config_from_env,
)
from enterpipelite.security.registry import security

from .engine import ExecutionEngine
from .exceptions import (
    EnterPipeError,
    HealthConfigurationError,
    ResourceConfigurationError,
    SecurityConfigurationError,
)
from .health import HealthConfig, HealthController
from .observability import elapsed_ms_from_request, mark_request_start
from .operations import to_resource_operation
from .registry import CategoryDefinition, CategoryRegistry, EndpointRegistry
from .registry import category_registry as default_category_registry
from .registry import registry as default_registry
from .response import envelope_error
from .router import build_router


class EnterPipeApp:
    """Factory for a FastAPI application populated from EnterPipeLite endpoints."""

    def __init__(
        self,
        *,
        title: str = "EnterPipeLite",
        version: str = __version__,
        registry: EndpointRegistry = default_registry,
        resource_registry: ResourceRegistry = resources,
        security_registry: SecurityRegistry = security,
        eager_resources: bool | Sequence[str] = False,
        eager_security: bool = False,
        resources_config: ResourceConfig | None = None,
        security_config: SecurityConfig | None = None,
        auto_configure_resources: bool = True,
        auto_configure_security: bool = True,
        resources_env: str = "ENTERPIPE_RESOURCES",
        resources_file_env: str = "ENTERPIPE_RESOURCES_FILE",
        security_env: str = "ENTERPIPE_SECURITY",
        security_file_env: str = "ENTERPIPE_SECURITY_FILE",
        include_resource_entry_points: bool = True,
        include_security_entry_points: bool = True,
        validate_resources: bool = True,
        validate_security: bool = True,
        health: bool | HealthConfig = False,
        categories: Sequence[CategoryDefinition | Mapping[str, Any]] | None = None,
        category_registry: CategoryRegistry = default_category_registry,
        **fastapi_kwargs: Any,
    ) -> None:
        self.registry = registry
        self.resource_registry = resource_registry
        self.security_registry = security_registry
        self.eager_resources = eager_resources
        self.eager_security = eager_security
        self.validate_resources = validate_resources
        self.validate_security = validate_security
        self.category_registry = category_registry
        health_config = (
            HealthConfig()
            if health is True
            else health
            if isinstance(health, HealthConfig)
            else None
        )
        self.health = HealthController(health_config) if health_config is not None else None
        self._configure_resources(
            resources_config=resources_config,
            auto_configure_resources=auto_configure_resources,
            resources_env=resources_env,
            resources_file_env=resources_file_env,
            include_resource_entry_points=include_resource_entry_points,
        )
        self._configure_security(
            security_config=security_config,
            auto_configure_security=auto_configure_security,
            security_env=security_env,
            security_file_env=security_file_env,
            include_security_entry_points=include_security_entry_points,
        )
        self._register_categories(categories)
        self.security_manager = SecurityManager(security_registry)
        self.engine = ExecutionEngine(
            resource_registry=resource_registry,
            security_registry=security_registry,
            security_manager=self.security_manager,
            reporter_resources=self._reporter_resources(),
        )
        self._user_lifespan = fastapi_kwargs.pop("lifespan", None)
        self.app = FastAPI(
            title=title,
            version=version,
            lifespan=self._lifespan,
            **fastapi_kwargs,
        )
        if self.health is not None:
            self.app.state.enterpipe_health = self.health

    def build(self) -> FastAPI:
        if self.validate_resources:
            self._validate_resource_references()
        if self.validate_security:
            self._validate_security_references()
        self._install_health_routes()

        @self.app.middleware("http")
        async def enterpipe_timing_middleware(
            request: Request, call_next: Callable[..., Any]
        ) -> Any:
            mark_request_start(request)
            return await call_next(request)

        self.app.add_exception_handler(EnterPipeError, self._handle_enterpipe_error)
        self.app.add_exception_handler(
            RequestValidationError, self._handle_request_validation_error
        )
        self.app.include_router(
            build_router(
                self.registry,
                engine=self.engine,
                security_manager=self.security_manager,
                resolve_security=self.validate_security,
            )
        )
        self._install_openapi_security()
        return self.app

    def _configure_resources(
        self,
        *,
        resources_config: ResourceConfig | None,
        auto_configure_resources: bool,
        resources_env: str,
        resources_file_env: str,
        include_resource_entry_points: bool,
    ) -> None:
        config = resources_config
        if config is None and auto_configure_resources:
            config = load_resource_config_from_env(
                env_name=resources_env,
                file_env_name=resources_file_env,
            )
        if config is not None:
            configure_resources(
                self.resource_registry,
                config,
                include_entry_points=include_resource_entry_points,
            )

    def _configure_security(
        self,
        *,
        security_config: SecurityConfig | None,
        auto_configure_security: bool,
        security_env: str,
        security_file_env: str,
        include_security_entry_points: bool,
    ) -> None:
        config = security_config
        if config is None and auto_configure_security:
            config = load_security_config_from_env(
                env_name=security_env,
                file_env_name=security_file_env,
            )
        if config is not None:
            configure_security(
                self.security_registry,
                config,
                include_entry_points=include_security_entry_points,
            )

    def _reporter_resources(self) -> tuple[str, ...]:
        return tuple(
            provider.name
            for provider in self.resource_registry.all()
            if bool(getattr(provider, "report_exceptions", False))
        )

    def _register_categories(
        self,
        categories: Sequence[CategoryDefinition | Mapping[str, Any]] | None,
    ) -> None:
        for raw in categories or ():
            if isinstance(raw, CategoryDefinition):
                category = raw
            else:
                category = CategoryDefinition(
                    name=str(raw["name"]),
                    description=raw.get("description"),
                    external_docs_url=raw.get("external_docs_url"),
                    external_docs_description=raw.get("external_docs_description"),
                    order=int(raw.get("order", 0)),
                )
            self.category_registry.register(category)

    def _validate_resource_references(self) -> None:
        for endpoint in self.registry.all():
            for operation in endpoint.operations:
                provider = self.resource_registry.get_optional(operation.resource)
                if provider is None:
                    raise ResourceConfigurationError(
                        "Endpoint resource provider is not registered",
                        details={"resource": operation.resource, "endpoint": endpoint.path},
                    )
                provider.validate_operation(to_resource_operation(operation))
            if endpoint.cache is not None and endpoint.cache.enabled:
                provider = self.resource_registry.get_optional(endpoint.cache.provider)
                if provider is None:
                    raise ResourceConfigurationError(
                        "Endpoint cache provider is not registered",
                        details={"resource": endpoint.cache.provider, "endpoint": endpoint.path},
                    )
                if not isinstance(provider, CacheProvider):
                    raise ResourceConfigurationError(
                        "Endpoint cache provider is not a cache provider",
                        details={"resource": endpoint.cache.provider, "endpoint": endpoint.path},
                    )

    def _validate_security_references(self) -> None:
        for endpoint in self.registry.all():
            auth = endpoint.auth
            if isinstance(auth, AuthRequirement):
                provider = self.security_manager.resolve_auth_provider(auth)
                if (
                    endpoint.rate_limit is not None
                    and endpoint.rate_limit.partition_by == "consumer"
                    and not provider.capabilities.supports_authentication
                ):
                    raise SecurityConfigurationError(
                        "Auth provider cannot authenticate consumers",
                        details={"provider": provider.name, "endpoint": endpoint.path},
                    )
            if endpoint.rate_limit is not None:
                policy = endpoint.rate_limit
                if (
                    policy.partition_by in {"consumer", "principal"}
                    and isinstance(auth, AuthRequirement)
                    and auth.optional
                ):
                    raise SecurityConfigurationError(
                        "Authenticated rate-limit partition does not support optional auth",
                        details={"partition_by": policy.partition_by, "endpoint": endpoint.path},
                    )
                if not self.security_registry.limiters.contains(policy.limiter):
                    raise SecurityConfigurationError(
                        "Endpoint rate limiter is not registered",
                        details={"limiter": policy.limiter, "endpoint": endpoint.path},
                    )
                if policy.partition_by in {"consumer", "principal"} and auth is None:
                    raise SecurityConfigurationError(
                        "Authenticated rate-limit partition requires endpoint auth",
                        details={"partition_by": policy.partition_by, "endpoint": endpoint.path},
                    )

    def _install_health_routes(self) -> None:
        controller = self.health
        if controller is None:
            return
        config = controller.config
        configured_paths = {
            config.liveness_path,
            config.startup_path,
            config.readiness_path,
        }
        for endpoint in self.registry.all():
            if endpoint.method == "GET" and endpoint.path in configured_paths:
                raise HealthConfigurationError(
                    "Health route conflicts with an existing endpoint",
                    details={"path": endpoint.path},
                )
        for route in self.app.routes:
            path = getattr(route, "path", None)
            raw_methods = getattr(route, "methods", None)
            methods: set[str] = set(raw_methods or ())
            if path in configured_paths and "GET" in methods:
                raise HealthConfigurationError(
                    "Health route conflicts with an existing route",
                    details={"path": path},
                )

        async def liveness() -> JSONResponse:
            status_code, payload = controller.liveness_payload()
            return JSONResponse(
                status_code=status_code,
                content=payload,
                headers={"Cache-Control": "no-store"},
            )

        async def startup() -> JSONResponse:
            status_code, payload = controller.startup_payload()
            return JSONResponse(
                status_code=status_code,
                content=payload,
                headers={"Cache-Control": "no-store"},
            )

        async def readiness() -> JSONResponse:
            status_code, payload = await controller.readiness_payload(self.app)
            return JSONResponse(
                status_code=status_code,
                content=payload,
                headers={"Cache-Control": "no-store"},
            )

        self.app.add_api_route(
            config.liveness_path,
            liveness,
            methods=["GET"],
            include_in_schema=config.include_in_schema,
            name="enterpipe_liveness",
        )
        self.app.add_api_route(
            config.startup_path,
            startup,
            methods=["GET"],
            include_in_schema=config.include_in_schema,
            name="enterpipe_startup",
        )
        self.app.add_api_route(
            config.readiness_path,
            readiness,
            methods=["GET"],
            include_in_schema=config.include_in_schema,
            name="enterpipe_readiness",
        )

    @asynccontextmanager
    async def _lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        try:
            await self._connect_eager_security()
            try:
                await self._connect_eager_resources()
                try:
                    if self._user_lifespan is None:
                        if self.health is not None:
                            self.health.mark_started()
                        yield
                    else:
                        async with self._user_lifespan(app):
                            if self.health is not None:
                                self.health.mark_started()
                            try:
                                yield
                            finally:
                                if self.health is not None:
                                    self.health.begin_draining()
                finally:
                    if self.health is not None:
                        self.health.begin_draining()
                    await self.resource_registry.close_all()
            finally:
                await self.security_registry.close_all()
        finally:
            if self.health is not None:
                self.health.mark_stopped()

    async def _connect_eager_security(self) -> None:
        if self.eager_security:
            await self.security_registry.connect_all()

    async def _connect_eager_resources(self) -> None:
        if self.eager_resources is False:
            return
        if self.eager_resources is True:
            await self.resource_registry.connect_all()
            return
        try:
            await self.resource_registry.connect_all(list(self.eager_resources))
        except KeyError as exc:
            raise ResourceConfigurationError(
                "Eager resource provider is not registered",
                details={"resource": str(exc)},
            ) from exc

    async def _handle_enterpipe_error(self, request: Request, exc: Exception) -> JSONResponse:
        error = exc if isinstance(exc, EnterPipeError) else EnterPipeError(str(exc))
        return JSONResponse(
            status_code=error.status_code,
            content=envelope_error(
                status_code=error.status_code,
                code=error.code,
                message=error.message,
                details=error.details,
                execution_time_ms=elapsed_ms_from_request(request),
            ),
            headers=error.headers,
        )

    async def _handle_request_validation_error(
        self, request: Request, exc: Exception
    ) -> JSONResponse:
        details = self._validation_details(exc)
        return JSONResponse(
            status_code=422,
            content=envelope_error(
                status_code=422,
                code="validation_error",
                message="Request validation failed",
                details=details,
                execution_time_ms=elapsed_ms_from_request(request),
            ),
        )

    def _validation_details(self, exc: Exception) -> dict[str, Any]:
        if not isinstance(exc, RequestValidationError):
            return {}
        fields: dict[str, list[str]] = {}
        errors = exc.errors()
        for error in errors:
            loc = error.get("loc", ())
            field = str(loc[-1]) if loc else "request"
            fields.setdefault(field, []).append(str(error.get("msg", "Invalid value")))
        return {"fields": fields, "errors": errors}

    def _install_openapi_security(self) -> None:
        original_openapi = self.app.openapi

        def custom_openapi() -> dict[str, Any]:
            if self.app.openapi_schema:
                return self.app.openapi_schema
            schema = original_openapi()
            components = schema.setdefault("components", {})
            security_schemes = components.setdefault("securitySchemes", {})
            if self.validate_security:
                for endpoint in self.registry.all():
                    auth = endpoint.auth
                    if auth is None:
                        continue
                    provider = self.security_manager.resolve_auth_provider(auth)
                    definition = provider.openapi_definition()
                    if definition is None:
                        continue
                    existing = security_schemes.get(definition.name)
                    candidate = dict(definition.scheme)
                    if existing is not None and existing != candidate:
                        raise SecurityConfigurationError(
                            "OpenAPI security scheme name collision",
                            details={"scheme": definition.name},
                        )
                    security_schemes[definition.name] = candidate
            schema["tags"] = self._openapi_tags(schema.get("tags"))
            self.app.openapi_schema = schema
            return schema

        self.app.openapi = custom_openapi  # type: ignore[method-assign]

    def _openapi_tags(
        self, existing: Sequence[Mapping[str, Any]] | None = None
    ) -> list[dict[str, Any]]:
        discovered = {tag for endpoint in self.registry.all() for tag in endpoint.tags}
        for name in discovered:
            if self.category_registry.get_optional(name) is None:
                self.category_registry.register(CategoryDefinition(name=name))

        tags: list[dict[str, Any]] = [dict(item) for item in existing or ()]
        positions = {
            str(item.get("name")): index
            for index, item in enumerate(tags)
            if item.get("name") is not None
        }
        for category in self.category_registry.all():
            item: dict[str, Any] = {"name": category.name}
            if category.description:
                item["description"] = category.description
            if category.external_docs_url:
                external_docs: dict[str, Any] = {"url": category.external_docs_url}
                if category.external_docs_description:
                    external_docs["description"] = category.external_docs_description
                item["externalDocs"] = external_docs
            position = positions.get(category.name)
            if position is None:
                positions[category.name] = len(tags)
                tags.append(item)
            else:
                tags[position] = {**tags[position], **item}
        return tags
