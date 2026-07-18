# EnterPipeLite Auth Provider Template

Use this standalone template to create an external authentication-provider plugin. It demonstrates a typed header-token provider; replace its authentication logic with your identity system while keeping secrets out of source and configuration.

## Layout

```text
src/example_auth_provider/
  provider.py       # AuthProvider implementation and entry-point factory
tests/
pyproject.toml
```

## Build and test

From this directory:

```bash
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check src tests
python -m build
```

## Implementing a provider

1. Subclass `enterpipelite.security.AuthProvider`.
2. Implement `async authenticate(request, requirement)`. Return `None` when credentials are absent, return a `Principal` for authenticated credentials, and raise `AuthenticationError` for invalid supplied credentials.
3. Use `AuthProviderCapabilities`, `challenge_headers`, and `openapi_definition` when the provider exposes an HTTP security scheme.
4. Expose a `create_provider(name, config, stores=None)` factory. The optional third argument is the configured consumer-store registry when the provider needs it.
5. Keep secrets in environment variables. The example uses `token_env`; it never accepts a literal secret in configuration.

## Register the plugin

The template registers only its external provider in the `enterpipelite.auth_providers` entry-point group:

```toml
[project.entry-points."enterpipelite.auth_providers"]
header_token_example = "example_auth_provider.provider:plugin"
```

`header_token_example` is intentionally not one of the protected built-in types: `api_key`, `jwt`, `oidc`, or `oauth2`. It is still a template placeholder: before publishing, rename the entry-point key, package/import path, distribution name, and configured `type` together to a globally distinctive plugin name. Two installed distributions must not publish the same normalized entry-point key.

After installation, configure it in the host application security configuration:

```json
{
  "auth_providers": {
    "external-auth": {
      "type": "header_token_example",
      "token_env": "EXAMPLE_AUTH_TOKEN",
      "header": "X-Example-Auth",
      "scheme_name": "ExampleHeaderToken"
    }
  }
}
```

Set `EXAMPLE_AUTH_TOKEN` in the application environment or `.env`. Do not put the token itself in JSON configuration or package source.
