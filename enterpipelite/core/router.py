from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from typing import Any, cast, get_args, get_type_hints

from fastapi import APIRouter, Body, Request
from pydantic import Field, create_model

from enterpipelite.security import Principal, SecurityManager

from .engine import ExecutionEngine
from .registry import BodyField, EndpointDefinition, EndpointRegistry
from .registry import registry as default_registry
from .response import ResponseEnvelope


def build_router(
    registry: EndpointRegistry = default_registry,
    *,
    engine: ExecutionEngine | None = None,
    security_manager: SecurityManager | None = None,
    resolve_security: bool = True,
) -> APIRouter:
    router = APIRouter()
    engine = engine or ExecutionEngine(security_manager=security_manager)
    security_manager = security_manager or engine.security_manager

    for endpoint in registry.all():
        handler = create_route_handler(endpoint, engine)
        router.add_api_route(
            path=endpoint.path,
            endpoint=handler,
            methods=[endpoint.method],
            status_code=endpoint.status_code,
            tags=list(endpoint.tags),
            summary=endpoint.summary,
            description=endpoint.description,
            operation_id=operation_id(endpoint),
            response_model=ResponseEnvelope,
            responses=common_responses(endpoint),
            openapi_extra=_openapi_extra(
                endpoint,
                security_manager,
                resolve_security=resolve_security,
            ),
        )

    return router


def create_route_handler(
    endpoint: EndpointDefinition, engine: ExecutionEngine
) -> Callable[..., Any]:
    async def route_handler(**kwargs: Any) -> Any:
        request = kwargs.pop("request")
        return await engine.execute(endpoint, request, kwargs)

    route_handler.__name__ = endpoint.handler.__name__
    route_handler.__doc__ = endpoint.description or endpoint.handler.__doc__
    route_handler.__module__ = endpoint.handler.__module__
    route_handler.__signature__ = build_route_signature(endpoint)  # type: ignore[attr-defined]
    return route_handler


def build_route_signature(endpoint: EndpointDefinition) -> inspect.Signature:
    original = inspect.signature(endpoint.handler)
    try:
        hints = get_type_hints(endpoint.handler)
    except (NameError, TypeError):
        hints = {}
    parameters: list[inspect.Parameter] = []
    body_model = build_body_model(endpoint)

    operation_result_names = set(effective_operation_result_names(endpoint))
    principal_parameters = _principal_parameter_names(endpoint)

    for parameter in original.parameters.values():
        parameter = parameter.replace(annotation=hints.get(parameter.name, parameter.annotation))
        if parameter.name in operation_result_names or parameter.name in principal_parameters:
            continue
        if parameter.name == endpoint.body_arg and body_model is not None:
            parameters.append(
                parameter.replace(
                    annotation=body_model,
                    default=Body(...),
                    kind=inspect.Parameter.KEYWORD_ONLY,
                )
            )
        else:
            parameters.append(parameter)

    if body_model is not None and endpoint.body_arg not in original.parameters:
        parameters.append(
            inspect.Parameter(
                endpoint.body_arg,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=body_model,
                default=Body(...),
            )
        )

    parameters.append(
        inspect.Parameter(
            "request",
            inspect.Parameter.KEYWORD_ONLY,
            annotation=Request,
        )
    )
    return original.replace(parameters=parameters, return_annotation=Any)


def build_body_model(endpoint: EndpointDefinition) -> type[Any] | None:
    if not endpoint.body_schema:
        return None
    fields: dict[str, Any] = {}
    for body_field in endpoint.body_schema:
        fields[body_field.name] = _pydantic_field(body_field)
    model_name = f"{endpoint.handler.__name__.title().replace('_', '')}Body"
    return cast(type[Any], create_model(model_name, **fields))


def effective_operation_result_names(endpoint: EndpointDefinition) -> tuple[str, ...]:
    return tuple(
        operation.result_name or f"operation_{index}"
        for index, operation in enumerate(endpoint.operations, start=1)
    )


def _principal_parameter_names(endpoint: EndpointDefinition) -> frozenset[str]:
    signature = inspect.signature(endpoint.handler)
    try:
        hints = get_type_hints(endpoint.handler)
    except (NameError, TypeError):
        hints = {}
    return frozenset(
        name
        for name, parameter in signature.parameters.items()
        if _is_principal_parameter(name, hints.get(name, parameter.annotation))
    )


def _is_principal_parameter(name: str, annotation: Any) -> bool:
    if name == "principal" or annotation is Principal:
        return True
    return Principal in get_args(annotation)


def endpoint_mode(endpoint: EndpointDefinition) -> str:
    if not endpoint.operations:
        return "handler"
    parameter_names = set(inspect.signature(endpoint.handler).parameters)
    parameter_names.difference_update(_principal_parameter_names(endpoint))
    if parameter_names.intersection(effective_operation_result_names(endpoint)):
        return "hybrid"
    return "operation"


def operation_id(endpoint: EndpointDefinition) -> str:
    raw = f"{endpoint.method.lower()}_{endpoint.path.strip('/').replace('/', '_')}"
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_")
    return cleaned or endpoint.method.lower()


def common_responses(endpoint: EndpointDefinition | None = None) -> dict[int | str, dict[str, Any]]:
    error_example = {
        "success": False,
        "status_code": 422,
        "data": None,
        "error": {"code": "validation_error", "message": "Request validation failed"},
        "meta": {"execution_time_ms": 1.23, "cache_hit": False},
    }
    responses: dict[int | str, dict[str, Any]] = {
        400: {"model": ResponseEnvelope, "description": "Bad request"},
        422: {
            "model": ResponseEnvelope,
            "description": "Validation error",
            "content": {"application/json": {"example": error_example}},
        },
        500: {"model": ResponseEnvelope, "description": "Internal server error"},
        502: {"model": ResponseEnvelope, "description": "Resource provider error"},
    }
    if endpoint is not None and endpoint.auth is not None:
        responses[401] = {
            "model": ResponseEnvelope,
            "description": "Unauthorized",
            "headers": {
                "WWW-Authenticate": {
                    "description": "Authentication challenge",
                    "schema": {"type": "string"},
                }
            },
        }
        responses[403] = {"model": ResponseEnvelope, "description": "Forbidden"}
        responses[503] = {
            "model": ResponseEnvelope,
            "description": "Authentication provider unavailable",
        }
    if endpoint is not None and endpoint.rate_limit is not None:
        rate_headers = {
            name: {"schema": {"type": "string"}}
            for name in (
                "RateLimit-Limit",
                "RateLimit-Remaining",
                "RateLimit-Reset",
                "Retry-After",
            )
        }
        responses[429] = {
            "model": ResponseEnvelope,
            "description": "Rate limit exceeded",
            "headers": rate_headers,
        }
        responses[503] = {
            "model": ResponseEnvelope,
            "description": "Security service unavailable",
        }
    return responses


def _pydantic_field(body_field: BodyField) -> tuple[Any, Any]:
    default = ... if body_field.required else body_field.default
    field_kwargs: dict[str, Any] = {}
    if body_field.description:
        field_kwargs["description"] = body_field.description
    if body_field.min is not None:
        field_kwargs["ge"] = body_field.min
    if body_field.max is not None:
        field_kwargs["le"] = body_field.max
    if body_field.min_length is not None:
        field_kwargs["min_length"] = body_field.min_length
    if body_field.max_length is not None:
        field_kwargs["max_length"] = body_field.max_length
    if body_field.regex is not None:
        field_kwargs["pattern"] = body_field.regex
    if body_field.choices is not None:
        field_kwargs["json_schema_extra"] = {"enum": list(body_field.choices)}
    return body_field.field_type, Field(default, **field_kwargs)


def _openapi_extra(
    endpoint: EndpointDefinition,
    security_manager: SecurityManager,
    *,
    resolve_security: bool = True,
) -> dict[str, Any] | None:
    extra: dict[str, Any] = {
        "x-enterpipe-mode": endpoint_mode(endpoint),
        "x-enterpipe-operations": [
            {
                "resource": operation.resource,
                "action": operation.action,
                "result_name": operation.result_name,
                "pipeline": {
                    "before": operation.before is not None,
                    "after": operation.after is not None,
                },
            }
            for operation in endpoint.operations
        ],
    }
    if endpoint.auth is not None:
        if resolve_security:
            provider = security_manager.resolve_auth_provider(endpoint.auth)
            definition = provider.openapi_definition()
            if definition is not None:
                scopes = (
                    list(endpoint.auth.scopes)
                    if definition.scheme.get("type") == "openIdConnect"
                    else []
                )
                security: list[dict[str, list[str]]] = [{definition.name: scopes}]
                if endpoint.auth.optional:
                    security.append({})
                extra["security"] = security
        if endpoint.auth.scopes:
            extra["x-enterpipe-required-scopes"] = sorted(endpoint.auth.scopes)
        if endpoint.auth.roles:
            extra["x-enterpipe-required-roles"] = sorted(endpoint.auth.roles)
    if endpoint.rate_limit is not None:
        extra["x-enterpipe-rate-limit"] = {
            "requests": endpoint.rate_limit.requests,
            "window_seconds": endpoint.rate_limit.window_seconds,
            "limiter": endpoint.rate_limit.limiter,
            "partition_by": endpoint.rate_limit.partition_by,
            "bucket": endpoint.rate_limit.bucket or f"{endpoint.method}:{endpoint.path}",
        }
    if endpoint.cache is not None and endpoint.cache.enabled:
        extra["x-enterpipe-cache"] = {
            "enabled": True,
            "provider": endpoint.cache.provider,
            "ttl_seconds": endpoint.cache.ttl_seconds,
            "key_fields": list(endpoint.cache.key_fields),
        }
    if endpoint.categories:
        extra["x-enterpipe-categories"] = list(endpoint.categories)
    return extra
