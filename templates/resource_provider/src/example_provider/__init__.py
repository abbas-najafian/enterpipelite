"""Example external resource provider plugin."""

from .provider import ExampleProvider, create_provider, plugin

__all__ = ["ExampleProvider", "create_provider", "plugin"]
