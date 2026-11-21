"""
LLM provider layer: Anthropic, OpenAI and Google behind one interface.

`OpenAIProvider` and `GoogleProvider` load lazily, so importing this package
needs only the Anthropic SDK.
"""

from .anthropic import AnthropicProvider, RefusalError, StreamEnd
from .base import LLMProvider, LLMResponse, ModelTier, ProviderCapabilities
from .factory import ProviderType, create_provider, get_provider_from_env

__all__ = [
    "AnthropicProvider",
    "GoogleProvider",
    "LLMProvider",
    "LLMResponse",
    "ModelTier",
    "OpenAIProvider",
    "ProviderCapabilities",
    "ProviderType",
    "RefusalError",
    "StreamEnd",
    "create_provider",
    "get_provider_from_env",
]


def __getattr__(name: str):
    if name == "OpenAIProvider":
        from .openai import OpenAIProvider

        return OpenAIProvider
    if name == "GoogleProvider":
        from .google import GoogleProvider

        return GoogleProvider
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
