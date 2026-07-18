# Docker and Kubernetes deployment

EnterPipeLite remains a library. A downstream service installs the optional ASGI server extra and
owns its image, process command, ingress, secrets, and scaling policy:

```bash
python -m pip install --pre "enterpipelite[server]"
```

The reference application and deployment assets live under `templates/container_app`.

## Health probes

Health routes are opt-in:

```python
app = EnterPipeApp(health=True).build()
```

Default paths:

- `/health/live`: process/event-loop liveness only; never queries external dependencies.
- `/health/startup`: succeeds after eager security/resources and the user lifespan start.
- `/health/ready`: succeeds after startup and while not draining.

Readiness dependencies are explicit callbacks. EnterPipeLite does not treat `is_connected` as
healthy and does not automatically connect lazy providers from a probe:

```python
from enterpipelite import EnterPipeApp, HealthCheck, HealthConfig

async def database_ready(app):
    return await app.state.application_database_ping()

app = EnterPipeApp(
    health=HealthConfig(
        readiness_checks=(HealthCheck("orders-db", database_ready, timeout_seconds=0.5),)
    )
).build()
```

Callbacks may be sync or async, run concurrently, and have bounded timeouts. Probe responses never
include callback exceptions, DSNs, URLs, or secret environment names.

## Container process

Use one Uvicorn worker per pod and horizontal pod scaling. The reference Dockerfile is multi-stage,
runs as UID/GID 10001, keeps Uvicorn as PID 1, and uses:

```text
--workers 1 --lifespan on --timeout-graceful-shutdown 20
```

EnterPipeLite installs no signal handlers. Uvicorn receives SIGTERM, finishes in-flight requests,
and triggers FastAPI lifespan cleanup. Kubernetes uses a 30-second termination grace period and a
short preStop delay so endpoint removal can propagate before SIGTERM.

## Shared state and pool sizing

In-memory cache and in-memory rate limiting are process-local. Use Redis-backed cache, rate
limiting, and consumer storage when state must be consistent across workers or pods.

Every worker and replica owns separate clients and database pools:

```text
maximum_connections = replicas × workers_per_pod × pool_max_size
minimum_connections = replicas × workers_per_pod × pool_min_size
pool_max_size <= floor((database_budget - reserve) / (replicas × workers_per_pod))
```

Apply the calculation separately to every named database resource. Reserve capacity for migrations,
administration, monitoring, and failover.

## ConfigMaps and Secrets

Mount non-secret top-level configuration through ConfigMaps and set:

```text
ENTERPIPE_RESOURCES_FILE=/etc/enterpipelite/resources.json
ENTERPIPE_SECURITY_FILE=/etc/enterpipelite/security.json
```

The JSON files reference secret environment names such as `DATABASE_URL`, `REDIS_URL`, or
`ENTERPIPE_API_KEY_PEPPER`; Kubernetes Secrets inject the actual values through `secretKeyRef` or
`envFrom`. Do not embed credentials in JSON. Configuration is read at application startup, so a
ConfigMap/Secret change requires a rolling restart unless state is externalized.

## Ingress, root path, and client IP

For a stripped path prefix, pass FastAPI's root path through EnterPipeLite:

```python
EnterPipeApp(root_path="/api").build()
```

Kubernetes probes normally call the pod directly and continue using `/health/...`. Configure
Uvicorn proxy headers only for known trusted proxy/ingress addresses. IP rate limiting uses
`request.client.host`; it sees the real client only when the ASGI server safely processes trusted
forwarded headers. EnterPipeLite never parses arbitrary `X-Forwarded-For` directly.

## Kubernetes assets

Render the Kustomize base:

```bash
kubectl kustomize templates/container_app/k8s/base
```

Or apply the raw multi-document manifest:

```bash
kubectl apply -f templates/container_app/k8s/raw.yaml
```

The checked-in Secret file is a placeholder and is excluded from the default Kustomization. Replace
starter image names, resource requests/limits, replicas, and secret management with values measured
for the consuming service. The template deliberately provides raw YAML and Kustomize, not Helm.
