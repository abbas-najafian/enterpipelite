from __future__ import annotations

from enterpipelite.resources.base import ResourceOperation

from .registry import OperationDefinition


def to_resource_operation(operation: OperationDefinition) -> ResourceOperation:
    params = dict(operation.params)
    if operation.pass_full_body:
        params["pass_full_body"] = True
    return ResourceOperation(
        action=operation.action,
        params=params,
        timeout_seconds=operation.timeout_seconds,
    )
