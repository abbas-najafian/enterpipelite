<div dir="rtl" lang="fa">

# استقرار روی Docker و Kubernetes

EnterPipeLite یک library باقی می‌ماند. سرویس مصرف‌کننده extra مربوط به ASGI server را نصب می‌کند و
مالک image، command، ingress، secret و scaling policy خود است:

<div dir="ltr">

```bash
python -m pip install --pre "enterpipelite[server]"
```

</div>

reference application و assetهای deployment در `templates/container_app` قرار دارند.

## Health probeها

مسیرهای health به‌صورت opt-in فعال می‌شوند:

<div dir="ltr">

```python
app = EnterPipeApp(health=True).build()
```

</div>

مسیرهای پیش‌فرض:

- `/health/live`: فقط liveness process/event loop و بدون query کردن dependency خارجی.
- `/health/startup`: پس از startup موفق eager security/resource و user lifespan.
- `/health/ready`: پس از startup و تا پیش از draining.

Dependency مربوط به readiness باید callback صریح داشته باشد. EnterPipeLite مقدار `is_connected` را
معادل healthy نمی‌داند و probe باعث connect خودکار provider تنبل نمی‌شود:

<div dir="ltr">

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

</div>

callbackهای sync و async هم‌زمان اجرا می‌شوند و timeout محدود دارند. response probe متن exception،
DSN، URL یا نام env مربوط به secret را نمایش نمی‌دهد.

## Process کانتینر

در هر pod یک Uvicorn worker اجرا کنید و با replica scale افقی انجام دهید. Dockerfile مرجع multi-stage
و non-root است، Uvicorn را PID 1 نگه می‌دارد و از تنظیم زیر استفاده می‌کند:

<div dir="ltr">

```text
--workers 1 --lifespan on --timeout-graceful-shutdown 20
```

</div>

EnterPipeLite signal handler نصب نمی‌کند. Uvicorn، SIGTERM و پایان requestهای در حال اجرا را مدیریت
می‌کند و lifespan cleanup را فراخوانی می‌کند. Kubernetes از termination grace برابر 30 ثانیه و
preStop کوتاه استفاده می‌کند تا حذف endpoint پیش از SIGTERM منتشر شود.

## State مشترک و اندازه pool

cache و rate limiter درون حافظه process-local هستند. برای consistency میان worker یا pod از Redis
برای cache، rate limit و consumer storage استفاده کنید.

هر worker و replica client و database pool مستقل دارد:

<div dir="ltr">

```text
maximum_connections = replicas × workers_per_pod × pool_max_size
minimum_connections = replicas × workers_per_pod × pool_min_size
pool_max_size <= floor((database_budget - reserve) / (replicas × workers_per_pod))
```

</div>

این محاسبه برای هر database resource جداگانه انجام می‌شود و باید ظرفیت migration، administration،
monitoring و failover نیز reserve شود.

## ConfigMap و Secret

config غیرحساس را با ConfigMap mount کنید:

<div dir="ltr">

```text
ENTERPIPE_RESOURCES_FILE=/etc/enterpipelite/resources.json
ENTERPIPE_SECURITY_FILE=/etc/enterpipelite/security.json
```

</div>

فایل‌های JSON فقط نام envهایی مانند `DATABASE_URL`، `REDIS_URL` یا
`ENTERPIPE_API_KEY_PEPPER` را ارجاع می‌دهند و مقدار واقعی با Kubernetes Secret و `secretKeyRef` یا
`envFrom` تزریق می‌شود. credential را داخل JSON قرار ندهید. config هنگام startup خوانده می‌شود؛ پس
تغییر ConfigMap/Secret به rolling restart نیاز دارد، مگر state در سرویس خارجی نگهداری شود.

## Ingress، root path و client IP

اگر ingress prefix را strip می‌کند، root path مربوط به FastAPI را عبور دهید:

<div dir="ltr">

```python
EnterPipeApp(root_path="/api").build()
```

</div>

probeهای Kubernetes معمولاً pod را مستقیم صدا می‌زنند و از `/health/...` استفاده می‌کنند. proxy
headerهای Uvicorn فقط برای آدرس ingress/proxy قابل اعتماد فعال شوند. IP rate limiting از
`request.client.host` استفاده می‌کند و فقط با trust boundary صحیح forwarded header، client IP واقعی
را می‌بیند. EnterPipeLite مستقیماً `X-Forwarded-For` دلخواه را parse نمی‌کند.

## Assetهای Kubernetes

<div dir="ltr">

```bash
kubectl kustomize templates/container_app/k8s/base
kubectl apply -f templates/container_app/k8s/raw.yaml
```

</div>

Secret موجود فقط placeholder است و در Kustomization پیش‌فرض include نمی‌شود. نام image، resource
request/limit، تعداد replica و secret manager را بر اساس اندازه‌گیری سرویس مصرف‌کننده تغییر دهید.
این template عمداً raw YAML و Kustomize دارد و Helm ارائه نمی‌کند.

</div>
