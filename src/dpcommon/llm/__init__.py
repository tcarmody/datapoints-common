"""
LLM provider layer: Anthropic, OpenAI, Google and a local Ollama model behind one
interface, plus structured output (`complete_structured`) on Anthropic, Google
and Ollama.

`OpenAIProvider` and `GoogleProvider` load lazily, so importing this package
needs only the Anthropic SDK. `OllamaProvider` needs nothing beyond the
standard library.
"""

from .anthropic import AnthropicProvider, RefusalError, StreamEnd
from .base import LLMProvider, LLMResponse, ModelTier, ProviderCapabilities
from .factory import ProviderType, create_provider, get_provider_from_env
from .ollama import OllamaProvider
from .structured import (
    StructuredOutputError,
    UsageHook,
    apply_caps,
    clean_schema,
)

__all__ = [
    "AnthropicProvider",
    "GoogleProvider",
    "LLMProvider",
    "LLMResponse",
    "ModelTier",
    "OllamaProvider",
    "OpenAIProvider",
    "ProviderCapabilities",
    "ProviderType",
    "RefusalError",
    "StreamEnd",
    "StructuredOutputError",
    "UsageHook",
    "apply_caps",
    "clean_schema",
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
