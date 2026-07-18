"""Example external authentication provider plugin for EnterPipeLite."""

from .provider import ExampleHeaderTokenAuthProvider, create_provider

__all__ = ["ExampleHeaderTokenAuthProvider", "create_provider"]
