"""Several named auth providers selected independently by different endpoints."""

from __future__ import annotations

from enterpipelite import EnterPipeApp, Principal, SecurityRegistry, get
from enterpipelite.core.registry import EndpointRegistry
from enterpipelite.resources import ResourceRegistry

registry = EndpointRegistry()
resource_registry = ResourceRegistry()
security_registry = SecurityRegistry()


@get(
    "/partner-profile",
    category="Security",
    auth={"provider": "partner-jwt", "scopes": ["profile:read"]},
    registry=registry,
)
async def partner_profile(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject, "provider": principal.provider}


@get(
    "/staff-profile",
    category="Security",
    auth={"provider": "staff-jwt", "scopes": ["profile:read"]},
    registry=registry,
)
async def staff_profile(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject, "provider": principal.provider}


@get(
    "/company-reports",
    category="Security",
    auth={"provider": "company-oidc", "scopes": ["reports:read"]},
    registry=registry,
)
async def company_reports(principal: Principal) -> dict[str, str]:
    return {"subject": principal.subject, "provider": principal.provider}


app = EnterPipeApp(
    title="EnterPipeLite Multiple Auth Providers Example",
    registry=registry,
    resource_registry=resource_registry,
    security_registry=security_registry,
    auto_configure_resources=False,
    auto_configure_security=False,
    include_security_entry_points=False,
    security_config={
        "auth_providers": {
            "partner-jwt": {
                "type": "jwt",
                "algorithms": ["RS256"],
                "verification_key_env": "EXAMPLE_PARTNER_JWT_VERIFICATION_KEY",
                "issuer_env": "EXAMPLE_PARTNER_JWT_ISSUER",
                "audiences_env": "EXAMPLE_PARTNER_JWT_AUDIENCES",
            },
            "staff-jwt": {
                "type": "jwt",
                "algorithms": ["RS256"],
                "verification_key_env": "EXAMPLE_STAFF_JWT_VERIFICATION_KEY",
                "issuer_env": "EXAMPLE_STAFF_JWT_ISSUER",
                "audiences_env": "EXAMPLE_STAFF_JWT_AUDIENCES",
            },
            "company-oidc": {
                "type": "oidc",
                "discovery_url": (
                    "https://identity.example.invalid/.well-known/openid-configuration"
                ),
                "audiences_env": "EXAMPLE_COMPANY_OIDC_AUDIENCES",
                "algorithms": ["RS256"],
            },
        }
    },
).build()
