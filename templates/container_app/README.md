# EnterPipeLite Docker and Kubernetes reference

This template demonstrates how a downstream project can install EnterPipeLite into a non-root,
multi-stage image and deploy one Uvicorn worker per Kubernetes pod.

From the repository root:

```bash
docker build -f templates/container_app/Dockerfile -t enterpipelite-reference:1.0.0a2 .
docker run --rm --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 \
  -p 8000:8000 enterpipelite-reference:1.0.0a2
```

Probe and smoke paths:

```text
GET /health/live
GET /health/startup
GET /health/ready
GET /hello?name=Kubernetes
```

Render the Kustomize base:

```bash
kubectl kustomize templates/container_app/k8s/base
```

The default Kustomization excludes `secret.example.yaml`. Create a real Secret through your
organization's secret manager, External Secrets, CSI driver, or `kubectl create secret`. Do not
commit credentials. See `docs/en/deployment.md` and `docs/fa/deployment.md` for lifecycle, proxy,
pool-sizing, ConfigMap, and graceful-shutdown guidance.
