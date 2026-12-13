"""
Google Gemini provider implementation.

Supports Gemini models with JSON mode for structured outputs.
Uses the new google-genai SDK.
"""

from google import genai
from google.genai import types

from .base import LLMProvider, LLMResponse, ProviderCapabilities, ModelTier
from .structured import (
    STRUCTURED_MAX_TOKENS,
    StructuredOutputError,
    UsageHook,
    apply_caps,
    clean_schema,
    parse_object,
    report_usage,
)


class GoogleProvider(LLMProvider):
    """
    Google Gemini provider with JSON mode support.
    """

    # Model mappings for each tier
    # Hydrogen is the fast/efficient Gemini 4 model; Carbon is the frontier one
    TIER_MODELS = {
        ModelTier.FAST: "gemini-4-hydrogen",
        ModelTier.STANDARD: "gemini-4-carbon",
        ModelTier.ADVANCED: "gemini-4-carbon",
    }

    # Model aliases for convenience
    MODEL_ALIASES = {
        "hydrogen": "gemini-4-hydrogen",
        "carbon": "gemini-4-carbon",
        "flash": "gemini-4-hydrogen",
        "pro": "gemini-4-carbon",
        "gemini-flash": "gemini-4-hydrogen",
        "gemini-pro": "gemini-4-carbon",
        "fast": "gemini-4-hydrogen",
        "standard": "gemini-4-carbon",
        "argon": "gemini-4-argon",
        # Stable 2.5 aliases
        "gemini-2.5-flash": "gemini-2.5-flash",
        "gemini-2.5-pro": "gemini-2.5-pro",
        # Legacy aliases
        "gemini-2.0-flash": "gemini-2.0-flash",
    }

    # Gemini 4 models ignore temperature / top_p / top_k (and 400 on
    # out-of-range values) and always think out of the max_output_tokens
    # budget - Hydrogen defaults to "high". Low thinking keeps it short, and
    # the headroom stops thinking tokens from truncating an answer sized by
    # the caller's max_tokens.
    ALWAYS_THINKING_PREFIX = "gemini-4-"
    THINKING_LEVEL = types.ThinkingLevel.LOW
    THINKING_HEADROOM_TOKENS = 8192

    # Statuses worth retrying, when the caller asks for retries
    RETRYABLE_STATUSES = (408, 409, 429, 500, 502, 503, 504)

    def __init__(
        self,
        api_key: str,
        default_model: str = "gemini-4-hydrogen",
        retries: int = 0,
    ):
        """
        Initialize Google Gemini provider.

        Args:
            api_key: Google AI API key
            default_model: Default model to use
            retries: Attempts the SDK makes on a retryable status (0: the SDK's default)
        """
        http_options = None
        if retries:
            http_options = types.HttpOptions(retry_options=types.HttpRetryOptions(
                attempts=retries, http_status_codes=list(self.RETRYABLE_STATUSES)))
        self.client = genai.Client(api_key=api_key, http_options=http_options)
        self._api_key = api_key
        self._default_model = self._resolve_model(default_model)

    def _resolve_model(self, model: str) -> str:
        """Resolve model alias to full model ID."""
        return self.MODEL_ALIASES.get(model, model)

    @property
    def name(self) -> str:
        return "google"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_system_prompt=True,
            supports_prompt_caching=False,
            supports_json_mode=True,
            supports_streaming=True,
            max_context_tokens=1000000,  # Gemini has very large context
        )

    # get_model_for_tier inherited from LLMProvider base class

    def complete(
        self,
        user_prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        use_cache: bool = False,
        json_mode: bool = False,
    ) -> LLMResponse:
        """
        Generate a completion using Gemini.

        Args:
            user_prompt: The user message
            system_prompt: Optional system prompt
            model: Model to use (defaults to instance default)
            max_tokens: Maximum response tokens
            temperature: Sampling temperature
            use_cache: Ignored for Google
            json_mode: Request JSON-formatted response

        Returns:
            LLMResponse with generated text
        """
        resolved_model = self._resolve_model(model) if model else self._default_model

        # Build generation config
        if resolved_model.startswith(self.ALWAYS_THINKING_PREFIX):
            config_kwargs = {
                "max_output_tokens": max_tokens + self.THINKING_HEADROOM_TOKENS,
                "thinking_config": types.ThinkingConfig(thinking_level=self.THINKING_LEVEL),
            }
        else:
            config_kwargs = {
                "max_output_tokens": max_tokens,
                "temperature": temperature,
            }

        # Add system instruction if provided
        if system_prompt:
            config_kwargs["system_instruction"] = system_prompt

        # Add JSON mode if requested
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"

        config = types.GenerateContentConfig(**config_kwargs)

        response = self.client.models.generate_content(
            model=resolved_model,
            contents=user_prompt,
            config=config,
        )

        # Extract usage metadata
        input_tokens = 0
        output_tokens = 0
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            input_tokens = response.usage_metadata.prompt_token_count or 0
            output_tokens = response.usage_metadata.candidates_token_count or 0

        return LLMResponse(
            text=response.text,
            model=resolved_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=0,
            metadata={
                "provider": "google",
            }
        )

    def complete_with_cacheable_prefix(
        self,
        system_prompt: str,
        instruction_prompt: str,
        dynamic_content: str,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMResponse:
        """
        Generate completion with structured prompts.

        For Google, this uses system_instruction for the system prompt
        and combines instruction_prompt + dynamic_content as the user message.

        Args:
            system_prompt: System prompt
            instruction_prompt: Static instructions
            dynamic_content: Variable content
            model: Model to use
            max_tokens: Maximum response tokens
            temperature: Sampling temperature

        Returns:
            LLMResponse with generated text
        """
        # Combine instruction and dynamic content
        user_prompt = f"{instruction_prompt}\n\n{dynamic_content}"

        return self.complete(
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    # ------------------------------------------------------------------
    # Structured output (the style tool)
    # ------------------------------------------------------------------

    def structured_config(
        self, system: str, schema: dict, thinking: str = "", max_tokens: int = STRUCTURED_MAX_TOKENS
    ) -> types.GenerateContentConfig:
        """The config for one structured call. `thinking` ("low", "high", ...) is left to the
        model's own default when empty."""
        kwargs = {
            "system_instruction": system,
            "response_mime_type": "application/json",
            "response_json_schema": clean_schema(schema),
            "max_output_tokens": max_tokens,
        }
        if thinking:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking.upper())
        return types.GenerateContentConfig(**kwargs)

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: dict,
        model: str | None = None,
        thinking: str = "",
        max_tokens: int = STRUCTURED_MAX_TOKENS,
        on_usage: UsageHook | None = None,
    ) -> dict:
        """
        One JSON object matching `schema`, via `response_json_schema`.

        Raises StructuredOutputError when no usable object comes back; API and
        network errors are the SDK's own (`google.genai.errors.APIError`).
        """
        resolved = self._resolve_model(model) if model else self._default_model
        response = self.client.models.generate_content(
            model=resolved,
            contents=user,
            config=self.structured_config(system, schema, thinking, max_tokens),
        )
        meta = getattr(response, "usage_metadata", None)
        if meta is not None:
            prompt = getattr(meta, "prompt_token_count", 0) or 0
            cached = getattr(meta, "cached_content_token_count", 0) or 0
            out = (getattr(meta, "candidates_token_count", 0) or 0) + (
                getattr(meta, "thoughts_token_count", 0) or 0
            )
            report_usage(on_usage, "gemini:" + resolved, {
                "input_tokens": max(prompt - cached, 0),
                "cache_read_input_tokens": cached,
                "output_tokens": out,
            })
        text = getattr(response, "text", None)
        if not text:
            reason = ""
            try:
                reason = str(response.candidates[0].finish_reason)
            except (AttributeError, IndexError, TypeError):
                pass
            if "MAX_TOKENS" in reason:
                raise StructuredOutputError("Gemini ran out of room before finishing its answer.")
            raise StructuredOutputError(
                "Gemini returned no answer%s." % (f" ({reason})" if reason else "")
            )
        return apply_caps(parse_object(text, "Gemini"), schema)
