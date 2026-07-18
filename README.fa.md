<div dir="rtl" lang="fa">

# EnterPipeLite

[![Python](https://img.shields.io/badge/python-3.11--3.14-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](https://github.com/abbas-najafian/enterpipelite/blob/main/CHANGELOG.md)

EnterPipeLite یک toolkit تایپ‌شده و decorator-first برای ساخت REST API روی FastAPI است. این پکیج
OpenAPI، response envelope استاندارد، validation، authentication و rate limiting نام‌گذاری‌شده و
integrationهای plugin-shaped برای دیتابیس، HTTP، Redis، Kafka، cache و observability را فراهم می‌کند.

> **نسخه آزمایشی Alpha:** نسخه `1.0.0a2` برای ارزیابی منتشر می‌شود و APIهای عمومی ممکن است تا
> نسخه پایدار `1.0.0` طبق سیاست deprecation تغییر کنند.

[English README](README.md) · [Repository](https://github.com/abbas-najafian/enterpipelite) · [Issues](https://github.com/abbas-najafian/enterpipelite/issues)

## نصب

پس از انتشار prerelease در PyPI:

<div dir="ltr">

```bash
python -m pip install --pre enterpipelite
```

</div>

integrationهای اختیاری با extra نصب می‌شوند:

<div dir="ltr">

```bash
python -m pip install --pre "enterpipelite[server]"
python -m pip install --pre "enterpipelite[security]"
python -m pip install --pre "enterpipelite[redis]"
python -m pip install --pre "enterpipelite[kafka]"
python -m pip install --pre "enterpipelite[postgres]"
python -m pip install --pre "enterpipelite[mysql]"
python -m pip install --pre "enterpipelite[mssql]"
```

</div>

نسخه‌های پشتیبانی‌شده Python: **3.11 تا 3.14**.

## برنامه حداقلی

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry
from enterpipelite.security import SecurityRegistry

registry = EndpointRegistry()

@get("/hello", registry=registry)
async def hello(name: str = "world"):
    return {"message": f"Hello {name}"}

app = EnterPipeApp(
    registry=registry,
    resource_registry=ResourceRegistry(),
    security_registry=SecurityRegistry(),
    auto_configure_resources=False,
    auto_configure_security=False,
).build()
```

</div>

در source checkout:

<div dir="ltr">

```bash
python -m uvicorn examples.basic_app:app --reload --env-file .env
```

</div>

Swagger UI در `/docs` و schema در `/openapi.json` در دسترس است. responseهای JSON از envelope ثابت
شامل `success`، `status_code`، `data`، `error` و metadata اجرا استفاده می‌کنند.

## قابلیت‌ها

- decoratorهای خلاصه برای endpointهای REST.
- OpenAPI دقیق برای signature، body، security و rate limit.
- حالت‌های handler، operation و hybrid.
- providerهای PostgreSQL، MySQL، SQL Server، HTTP، Redis، Kafka، cache و Sentry.
- API key، JWT، OIDC resource-server و auth provider خارجی.
- چند instance نام‌گذاری‌شده provider و حداکثر یک auth provider برای هر endpoint.
- digest نسخه‌دار HMAC، consumer، rotation و revocation.
- rate limiterهای in-memory و Redis.
- قراردادهای تایپ‌شده برای pluginهای خارجی.

## مدل امنیت

secret و credential واقعی باید در environment variable بماند. source و JSON config فقط نام env var
را با فیلدهایی مانند `dsn_env`، `url_env`، `api_key_env`، `pepper_env` و
`verification_key_env` ارجاع می‌دهند. consumer store مربوط به API key فقط digest نسخه‌دار HMAC را
نگه می‌دارد. OIDC فقط bearer access token را در نقش resource server اعتبارسنجی می‌کند و browser
login یا authorization-code flow را پیاده‌سازی نمی‌کند.

<div dir="ltr">

```bash
python -m enterpipelite.security hash-api-key --pepper-env ENTERPIPE_API_KEY_PEPPER
```

</div>

برای گزارش آسیب‌پذیری [SECURITY.md](SECURITY.md) را بخوانید.

## مستندات

- [شروع سریع](docs/fa/quickstart.md)
- [مفاهیم](docs/fa/concepts.md)
- [امنیت](docs/fa/security.md)
- [API key و rotation](docs/fa/api-keys.md)
- [JWT و OIDC](docs/fa/jwt-oidc.md)
- [محدودسازی نرخ](docs/fa/rate-limiting.md)
- [Resourceها و pluginها](docs/fa/plugins.md)
- [سیاست انتشار و سازگاری](docs/fa/release-policy.md)
- [استقرار Docker و Kubernetes](docs/fa/deployment.md)

templateهای plugin در [`templates/resource_provider`](templates/resource_provider) و
[`templates/auth_provider`](templates/auth_provider) قرار دارند.

## توسعه

<div dir="ltr">

```bash
python -m pip install -e ".[dev,all]"
python -m ruff check .
python -m ruff format --check .
python -m mypy enterpipelite
python -m pytest --ignore=tests/integration
python -m build
```

</div>

integration testها فقط باید روی serviceهای disposable اجرا شوند.

## سیاست‌های پروژه

- [تغییرات نسخه‌ها](CHANGELOG.md)
- [مشارکت](CONTRIBUTING.md)
- [پشتیبانی](SUPPORT.md)
- [آیین‌نامه رفتاری](CODE_OF_CONDUCT.md)
- [سیاست امنیت](SECURITY.md)
- [مجوز MIT](LICENSE)

پیوندهای رسمی پروژه: [repository](https://github.com/abbas-najafian/enterpipelite)،
[issue tracker](https://github.com/abbas-najafian/enterpipelite/issues) و
[changelog](https://github.com/abbas-najafian/enterpipelite/blob/main/CHANGELOG.md).

</div>
