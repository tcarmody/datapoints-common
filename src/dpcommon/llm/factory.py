"""
Provider factory: build a provider by name, or pick one from available keys.

The OpenAI and Google providers are imported only when requested, so an app
that uses Claude alone doesn't need their SDKs (install `dpcommon[openai]` /
`dpcommon[google]` for those).
"""

from enum import Enum

from .anthropic import AnthropicProvider
from .base import LLMProvider


class ProviderType(Enum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GOOGLE = "google"


def create_provider(
    provider_type: ProviderType | str,
    api_key: str,
    default_model: str | None = None,
    **kwargs,
) -> LLMProvider:
    """
    Create an LLM provider.

    kwargs: `workspace_id` (Anthropic), `organization` (OpenAI).
    """
    if isinstance(provider_type, str):
        try:
            provider_type = ProviderType(provider_type.lower())
        except ValueError:
            raise ValueError(
                f"Unknown provider: {provider_type}. "
                f"Available: {[p.value for p in ProviderType]}"
            ) from None

    if provider_type == ProviderType.ANTHROPIC:
        return AnthropicProvider(
            api_key=api_key,
            default_model=default_model or "claude-sonnet-5-5",
            workspace_id=kwargs.get("workspace_id"),
        )
    if provider_type == ProviderType.OPENAI:
        from .openai import OpenAIProvider

        return OpenAIProvider(
            api_key=api_key,
            default_model=default_model or "gpt-5.2-mini",
            organization=kwargs.get("organization"),
        )
    if provider_type == ProviderType.GOOGLE:
        from .google import GoogleProvider

        return GoogleProvider(
            api_key=api_key,
            default_model=default_model or "gemini-4-hydrogen",
        )
    raise ValueError(f"Unknown provider type: {provider_type}")


def get_provider_from_env(
    anthropic_key: str | None = None,
    openai_key: str | None = None,
    google_key: str | None = None,
    preferred_provider: str | None = None,
    default_model: str | None = None,
    **kwargs,
) -> LLMProvider | None:
    """
    Return the preferred provider if it has a key, else the first with a key
    in the order Anthropic > OpenAI > Google, else None. kwargs go to
    `create_provider`.
    """
    providers = {
        ProviderType.ANTHROPIC: anthropic_key,
        ProviderType.OPENAI: openai_key,
        ProviderType.GOOGLE: google_key,
    }

    if preferred_provider:
        try:
            pref_type = ProviderType(preferred_provider.lower())
        except ValueError:
            pref_type = None  # Invalid name: fall through to the default order
        if pref_type and providers.get(pref_type):
            return create_provider(
                pref_type, providers[pref_type], default_model=default_model, **kwargs
            )

    for provider_type, api_key in providers.items():
        if api_key:
            return create_provider(provider_type, api_key, default_model=default_model, **kwargs)
    return None
