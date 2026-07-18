from __future__ import annotations

import hashlib
import inspect
import json
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, get_args, get_type_hints

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from enterpipelite.resources.base import ResourceOperation, ResourceProvider
from enterpipelite.resources.cache import CacheProvider
from enterpipelite.resources.registry import ResourceRegistry, resources
from enterpipelite.security import Principal, RateLimitRequest, SecurityManager, SecurityRegistry
from enterpipelite.security.registry import security

from .context import RequestContext
from .exceptions import (
    EnterPipeError,
    ResourceConfigurationError,
    ResourceError,
    SecurityConfigurationError,
)
from .injector_utils import resolve_parameter_mapping, resolve_path
from .operations import to_resource_operation
from .registry import CacheConfig, EndpointDefinition, OperationDefinition
from .response import EndpointResult, envelope_error, envelope_success
from .validator import validate_endpoint_input


@dataclass(frozen=True)
class HandlerPlan:
    signature: inspect.Signature
    parameter_names: frozenset[str]
    principal_parameters: frozenset[str]


class ExecutionEngine:
    """Runs the EnterPipeLite request lifecycle for one endpoint."""

    def __init__(
        self,
        *,
        resource_registry: ResourceRegistry = resources,
        security_registry: SecurityRegistry = security,
        security_manager: SecurityManager | None = None,
        reporter_resources: tuple[str, ...] = (),
    ) -> None:
        self.resource_registry = resource_registry
        self.security_registry = security_registry
        self.security_manager = security_manager or SecurityManager(security_registry)
        self.reporter_resources = reporter_resources
        self._handler_plans: dict[int, HandlerPlan] = {}

    async def execute(
        self,
        endpoint: EndpointDefinition,
        request: Request,
        values: dict[str, Any],
    ) -> JSONResponse:
        context = RequestContext(request=request, endpoint=endpoint)
        request.state.enterpipe_context = context
        request.state.enterpipe_principal = None
        try:
            await self._authenticate(endpoint, request, context)
            await self._apply_rate_limit(endpoint, request, context)

            prepared_values = self._prepare_values(endpoint, values)
            if endpoint.body_arg in prepared_values:
                context.state["body"] = prepared_values[endpoint.body_arg]
            validate_endpoint_input(endpoint, prepared_values)

            cached = await self._read_cached_response(endpoint, prepared_values, context)
            if cached is not None:
                return self._success_response(
                    status_code=int(cached["status_code"]),
                    data=cached.get("data"),
                    context=context,
                )

            operation_results = await self._execute_operations(endpoint, prepared_values, context)
            result = await self._dispatch(endpoint, prepared_values, operation_results, context)
            status_code = endpoint.status_code
            data: Any = result
            if isinstance(result, EndpointResult):
                status_code = result.status_code
                data = result.data
            await self._write_cached_response(endpoint, context, status_code=status_code, data=data)
            return self._success_response(status_code=status_code, data=data, context=context)
        except EnterPipeError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=envelope_error(
                    status_code=exc.status_code,
                    code=exc.code,
                    message=exc.message,
                    details=exc.details,
                    execution_time_ms=context.elapsed_ms(),
                ),
                headers={**context.response_headers, **exc.headers},
            )
        except Exception as exc:  # pragma: no cover - defensive safety net
            await self._report_exception(exc, context)
            return JSONResponse(
                status_code=500,
                content=envelope_error(
                    status_code=500,
                    code="internal_server_error",
                    message="Internal server error",
                    execution_time_ms=context.elapsed_ms(),
                ),
                headers=context.response_headers,
            )

    async def _authenticate(
        self,
        endpoint: EndpointDefinition,
        request: Request,
        context: RequestContext,
    ) -> None:
        auth = endpoint.auth
        if auth is None:
            return
        principal = await self.security_manager.authenticate(request, auth)
        context.principal = principal
        context.client_id = self._principal_client_id(principal)
        request.state.enterpipe_principal = principal

    async def _apply_rate_limit(
        self,
        endpoint: EndpointDefinition,
        request: Request,
        context: RequestContext,
    ) -> None:
        policy = endpoint.rate_limit
        if policy is None:
            return
        partition = self._rate_limit_partition(policy.partition_by, request, context.principal)
        bucket = policy.bucket or f"{endpoint.method}:{endpoint.path}"
        key = f"enterpipelite:rate-limit:v1:{policy.limiter}:{bucket}:{partition}"
        decision = await self.security_manager.apply_rate_limit(
            RateLimitRequest(
                policy=policy,
                key=key,
                principal=context.principal,
                metadata={
                    "method": endpoint.method,
                    "path": endpoint.path,
                    **dict(policy.metadata),
                },
            )
        )
        context.response_headers.update(decision.headers)
        context.response_headers.setdefault("RateLimit-Limit", str(decision.limit))
        context.response_headers.setdefault("RateLimit-Remaining", str(decision.remaining))
        context.response_headers.setdefault(
            "RateLimit-Reset", str(max(0, int(decision.reset_after + 0.999999)))
        )

    def _rate_limit_partition(
        self,
        partition_by: str,
        request: Request,
        principal: Principal | None,
    ) -> str:
        if partition_by == "global":
            return "global"
        if partition_by == "ip":
            client = request.client
            return f"ip:{client.host if client is not None else 'unknown'}"
        if principal is None:
            raise SecurityConfigurationError(
                "Rate-limit policy requires an authenticated principal",
                details={"partition_by": partition_by},
            )
        if partition_by == "consumer":
            identity = principal.consumer_id
            if identity is None:
                raise SecurityConfigurationError(
                    "Auth provider principal does not support consumer partitioning",
                    details={"provider": principal.provider},
                )
            return f"consumer:{self._opaque_partition(identity)}"
        if partition_by == "principal":
            return f"principal:{self._opaque_partition(principal.subject)}"
        raise SecurityConfigurationError(
            "Rate-limit partition is not supported", details={"partition_by": partition_by}
        )

    @staticmethod
    def _principal_client_id(principal: Principal | None) -> str | None:
        if principal is None:
            return None
        return principal.consumer_id or principal.subject

    @staticmethod
    def _opaque_partition(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    async def _report_exception(self, exc: Exception, context: RequestContext) -> None:
        for resource_name in self.reporter_resources:
            provider = self.resource_registry.get_optional(resource_name)
            if provider is None:
                continue
            with suppress(Exception):
                await provider.execute(
                    ResourceOperation(action="capture_exception"),
                    {"exception": exc},
                    context,
                )

    def _success_response(
        self,
        *,
        status_code: int,
        data: Any,
        context: RequestContext,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content=envelope_success(
                data=data,
                status_code=status_code,
                execution_time_ms=context.elapsed_ms(),
                cache_hit=context.cache_hit,
            ),
            headers=context.response_headers,
        )

    async def _read_cached_response(
        self,
        endpoint: EndpointDefinition,
        values: dict[str, Any],
        context: RequestContext,
    ) -> Mapping[str, Any] | None:
        cache = self._enabled_cache(endpoint)
        if cache is None:
            return None
        provider = self._cache_provider(cache)
        await provider.ensure_connected()
        key = self._cache_key(endpoint, cache, values, context)
        context.state["cache_provider"] = provider
        context.state["cache_key"] = key
        cached = await provider.get(key)
        if not isinstance(cached, Mapping):
            return None
        if "status_code" not in cached:
            return None
        context.cache_hit = True
        return cached

    async def _write_cached_response(
        self,
        endpoint: EndpointDefinition,
        context: RequestContext,
        *,
        status_code: int,
        data: Any,
    ) -> None:
        cache = self._enabled_cache(endpoint)
        if cache is None or not 200 <= status_code < 300:
            return
        provider = context.state.get("cache_provider")
        key = context.state.get("cache_key")
        if not isinstance(provider, CacheProvider) or not isinstance(key, str):
            provider = self._cache_provider(cache)
            await provider.ensure_connected()
            key = self._cache_key(endpoint, cache, {}, context)
        await provider.set(
            key, {"status_code": status_code, "data": data}, ttl_seconds=cache.ttl_seconds
        )

    def _enabled_cache(self, endpoint: EndpointDefinition) -> CacheConfig | None:
        if endpoint.cache is None or not endpoint.cache.enabled:
            return None
        return endpoint.cache

    def _cache_provider(self, cache: CacheConfig) -> CacheProvider:
        provider = self.resource_registry.get_optional(cache.provider)
        if provider is None:
            raise ResourceConfigurationError(
                "Cache provider is not registered",
                details={"resource": cache.provider},
            )
        if not isinstance(provider, CacheProvider):
            raise ResourceConfigurationError(
                "Registered resource is not a cache provider",
                details={"resource": cache.provider},
            )
        return provider

    def _cache_key(
        self,
        endpoint: EndpointDefinition,
        cache: CacheConfig,
        values: dict[str, Any],
        context: RequestContext,
    ) -> str:
        selected = self._cache_key_values(cache, values)
        material: dict[str, Any] = {
            "method": endpoint.method,
            "path": endpoint.path,
            "values": selected,
        }
        if endpoint.auth is not None:
            principal = context.principal
            material["principal_partition"] = (
                principal.cache_partition or self._principal_client_id(principal)
                if principal is not None
                else None
            )
        encoded = jsonable_encoder(material)
        canonical = json.dumps(encoded, sort_keys=True, separators=(",", ":"), default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"enterpipelite:response:v2:{endpoint.method}:{endpoint.path}:{digest}"

    def _cache_key_values(self, cache: CacheConfig, values: dict[str, Any]) -> dict[str, Any]:
        if not cache.key_fields:
            return dict(values)
        return {field: resolve_path(values, field) for field in cache.key_fields}

    def _prepare_values(
        self, endpoint: EndpointDefinition, values: dict[str, Any]
    ) -> dict[str, Any]:
        plan = self._handler_plan(endpoint)
        body_parameter = plan.signature.parameters.get(endpoint.body_arg)
        body_expects_model = body_parameter is not None and self._is_model_annotation(
            body_parameter.annotation
        )
        prepared: dict[str, Any] = {}
        for key, value in values.items():
            if (
                isinstance(value, BaseModel)
                and key == endpoint.body_arg
                and endpoint.body_schema
                and not body_expects_model
            ):
                prepared[key] = value.model_dump()
            else:
                prepared[key] = value
        return prepared

    async def _execute_operations(
        self,
        endpoint: EndpointDefinition,
        values: dict[str, Any],
        context: RequestContext,
    ) -> dict[str, Any]:
        results: dict[str, Any] = {}
        available_values = dict(values)
        for index, operation in enumerate(endpoint.operations, start=1):
            result_name = operation.result_name or f"operation_{index}"
            provider = self._provider(operation)
            params = self._operation_params(operation, available_values, context)
            resource_operation = to_resource_operation(operation)
            try:
                params = await self._apply_before_operation(
                    operation, params, available_values, context
                )
                await provider.ensure_connected()
                result = await provider.execute(resource_operation, params, context)
                result = await self._apply_after_operation(
                    operation, result, params, available_values, context
                )
                results[result_name] = result
                available_values[result_name] = result
            except EnterPipeError:
                raise
            except Exception as exc:
                raise ResourceError(
                    "Resource operation failed",
                    details={"resource": operation.resource, "action": operation.action},
                ) from exc
        return results

    async def _apply_before_operation(
        self,
        operation: OperationDefinition,
        params: dict[str, Any],
        values: dict[str, Any],
        context: RequestContext,
    ) -> dict[str, Any]:
        if operation.before is None:
            return params
        try:
            result = operation.before(params, values=values, context=context, operation=operation)
            if inspect.isawaitable(result):
                result = await result
        except EnterPipeError:
            raise
        except Exception as exc:
            raise ResourceError(
                "Operation before callback failed",
                details={
                    "resource": operation.resource,
                    "action": operation.action,
                    "phase": "before",
                },
            ) from exc
        if result is None:
            return params
        if not isinstance(result, Mapping):
            raise ResourceError(
                "Operation before callback must return a mapping or None",
                details={
                    "resource": operation.resource,
                    "action": operation.action,
                    "phase": "before",
                },
            )
        return dict(result)

    async def _apply_after_operation(
        self,
        operation: OperationDefinition,
        result: Any,
        params: dict[str, Any],
        values: dict[str, Any],
        context: RequestContext,
    ) -> Any:
        if operation.after is None:
            return result
        try:
            transformed = operation.after(
                result,
                params=params,
                values=values,
                context=context,
                operation=operation,
            )
            if inspect.isawaitable(transformed):
                transformed = await transformed
            return transformed
        except EnterPipeError:
            raise
        except Exception as exc:
            raise ResourceError(
                "Operation after callback failed",
                details={
                    "resource": operation.resource,
                    "action": operation.action,
                    "phase": "after",
                },
            ) from exc

    def _provider(self, operation: OperationDefinition) -> ResourceProvider:
        try:
            return self.resource_registry.get(operation.resource)
        except KeyError as exc:
            raise ResourceConfigurationError(
                "Resource provider is not registered",
                details={"resource": operation.resource},
            ) from exc

    def _operation_params(
        self,
        operation: OperationDefinition,
        values: dict[str, Any],
        context: RequestContext,
    ) -> dict[str, Any]:
        if operation.pass_full_body:
            return {"body": context.state.get("body", values)}
        mapping = operation.params.get("parameters")
        if isinstance(mapping, Mapping):
            return resolve_parameter_mapping(mapping, values)
        return dict(values)

    async def _dispatch(
        self,
        endpoint: EndpointDefinition,
        values: dict[str, Any],
        operation_results: dict[str, Any],
        context: RequestContext,
    ) -> Any:
        plan = self._handler_plan(endpoint)
        accepted_operation_results = {
            name: result
            for name, result in operation_results.items()
            if name in plan.parameter_names
        }
        if operation_results and not accepted_operation_results:
            if len(operation_results) == 1:
                return next(iter(operation_results.values()))
            return operation_results
        injected = {name: context.principal for name in plan.principal_parameters}
        return await self._call_handler(
            endpoint, {**values, **accepted_operation_results, **injected}
        )

    async def _call_handler(self, endpoint: EndpointDefinition, values: dict[str, Any]) -> Any:
        plan = self._handler_plan(endpoint)
        accepted = {name: value for name, value in values.items() if name in plan.parameter_names}
        if inspect.iscoroutinefunction(endpoint.handler):
            return await endpoint.handler(**accepted)
        return await run_in_threadpool(endpoint.handler, **accepted)

    def _handler_plan(self, endpoint: EndpointDefinition) -> HandlerPlan:
        key = id(endpoint)
        plan = self._handler_plans.get(key)
        if plan is None:
            signature = inspect.signature(endpoint.handler)
            try:
                type_hints = get_type_hints(endpoint.handler)
            except (NameError, TypeError):
                type_hints = {}
            principal_parameters = frozenset(
                name
                for name, parameter in signature.parameters.items()
                if self._is_principal_parameter(name, type_hints.get(name, parameter.annotation))
            )
            plan = HandlerPlan(
                signature,
                frozenset(signature.parameters),
                principal_parameters,
            )
            self._handler_plans[key] = plan
        return plan

    @staticmethod
    def _is_principal_parameter(name: str, annotation: Any) -> bool:
        if name == "principal":
            return True
        if annotation is Principal:
            return True
        return Principal in get_args(annotation)

    @staticmethod
    def _is_model_annotation(annotation: Any) -> bool:
        candidates = (annotation, *get_args(annotation))
        return any(
            isinstance(candidate, type) and issubclass(candidate, BaseModel)
            for candidate in candidates
        )
