"""
Anthropic Claude provider.

Every request goes through `prepare_request`, which applies the per-model
request shape the current Claude models require (thinking, effort, server-side
fallback). Sync methods serve DataPoints; the async ones (`*_async`,
`create_message_async`, `stream_chat_async`) serve Composer; `complete_structured`
serves the style tool.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import anthropic

from .base import LLMProvider, LLMResponse, ModelTier, ProviderCapabilities
from .structured import (
    STRUCTURED_MAX_TOKENS,
    StructuredOutputError,
    UsageHook,
    apply_caps,
    clean_schema,
    parse_object,
    report_usage,
)


class RefusalError(RuntimeError):
    """
    Claude declined the request: HTTP 200, stop_reason "refusal", no answer.

    Subclasses RuntimeError so callers written against the old
    `raise RuntimeError(...)` keep catching it.
    """

    def __init__(self, category: str | None):
        self.category = category or "unspecified"
        super().__init__(f"Claude declined the request (category: {self.category})")


@dataclass(frozen=True)
class StreamEnd:
    """Last item from `stream_chat_async`, after every text delta."""

    stop_reason: str | None
    refusal_category: str | None = None


class AnthropicProvider(LLMProvider):
    """Anthropic Claude provider with prompt caching support."""

    # 5.5 model IDs are pinned snapshots with no date suffix
    TIER_MODELS = {
        ModelTier.FAST: "claude-haiku-5-5",
        ModelTier.STANDARD: "claude-sonnet-5-5",
        ModelTier.ADVANCED: "claude-opus-5-5",
    }

    MODEL_ALIASES = {
        "haiku": "claude-haiku-5-5",
        "sonnet": "claude-sonnet-5-5",
        "opus": "claude-opus-5-5",
        "fable": "claude-fable-5-2",
    }

    # Every caller makes single-pass structured requests, so thinking stays off
    # wherever the model allows it and max_tokens means "room for the answer".
    # Models from Sonnet 5 / Opus 4.7 onwards think by default out of the
    # max_tokens budget, and each turns thinking off differently. Checked in
    # order, so the 5.5 IDs must come before the "claude-sonnet-5" /
    # "claude-opus-5" prefixes they also match.
    THINKING_CONFIG = (
        # Thinking can't be disabled on Opus 5.5 - see _apply_model_rules
        ("claude-opus-5-5", None),
        # Sonnet 5.5 rejects "disabled"; "between_tools" is its lowest setting
        ("claude-sonnet-5-5", {"type": "between_tools"}),
        ("claude-haiku-5-5", {"type": "disabled"}),
        ("claude-sonnet-5", {"type": "disabled"}),
        ("claude-opus-5", {"type": "disabled"}),
        ("claude-opus-4-7", {"type": "disabled"}),
        ("claude-opus-4-8", {"type": "disabled"}),
        ("claude-fable-5", {"type": "disabled"}),
    )

    # Opus 5.5 always thinks. Low effort keeps it short, and the headroom stops
    # thinking tokens from truncating an answer sized by the caller's max_tokens.
    ALWAYS_THINKING_EFFORT = "low"
    THINKING_HEADROOM_TOKENS = 8192

    # Models whose safety classifiers can decline a request and that support
    # server-side fallback: Anthropic retries some declines on the previous
    # model inside the same call. Haiku 5.5 can also decline but has no fallback.
    # Prefixes: "claude-opus-5" covers Opus 5 and 5.5, "claude-fable-5" Fable 5.1 and 5.2.
    SERVER_FALLBACK_MODELS = ("claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")
    SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(
        self,
        api_key: str,
        default_model: str = "claude-sonnet-5-5",
        workspace_id: str | None = None,
    ):
        """
        Args:
            api_key: Anthropic API key
            default_model: Model (or alias) used when a call names none
            workspace_id: Workspace for keys that aren't scoped to one;
                defaults to the ANTHROPIC_WORKSPACE_ID environment variable
        """
        if workspace_id is None:
            workspace_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
        workspace_id = workspace_id.strip()
        # A key that isn't scoped to a workspace gets a 400 on every request
        # that doesn't name one
        headers = {"anthropic-workspace-id": workspace_id} if workspace_id else None
        self.client = anthropic.Anthropic(api_key=api_key, default_headers=headers)
        self.async_client = anthropic.AsyncAnthropic(api_key=api_key, default_headers=headers)
        self._default_model = self._resolve_model(default_model)

    @property
    def name(self) -> str:
        return "anthropic"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_system_prompt=True,
            supports_prompt_caching=True,
            supports_json_mode=False,  # Claude has no native JSON mode
            supports_streaming=True,
            max_context_tokens=1_000_000,
        )

    # ------------------------------------------------------------------
    # Request shaping
    # ------------------------------------------------------------------

    def _resolve_model(self, model: str) -> str:
        return self.MODEL_ALIASES.get(model, model)

    def prepare_request(
        self,
        *,
        messages: list[dict],
        model: str | None = None,
        max_tokens: int = 1024,
        system: str | list[dict] | None = None,
        effort: str | None = None,
        **params: Any,
    ) -> dict:
        """
        Build Messages API kwargs with the model's required request shape.

        `params` passes through (e.g. `tools`, `stop_sequences`). Sampling
        parameters are never sent: API version 2026-10-21 rejects
        temperature / top_p / top_k on every model.

        `effort` ("low" through "max") is for judgment work that should think:
        it sets `output_config.effort` and leaves the model's thinking on, in
        place of the per-model rules that turn thinking off or down. Without
        it, those rules apply, as they always have.
        """
        for key in ("temperature", "top_p", "top_k"):
            params.pop(key, None)
        resolved = self._resolve_model(model) if model else self._default_model
        kwargs: dict[str, Any] = {
            "model": resolved,
            "max_tokens": max_tokens,
            "messages": messages,
            **params,
        }
        if system:
            kwargs["system"] = system
        self._apply_model_rules(kwargs, effort=effort)
        return kwargs

    @classmethod
    def _apply_model_rules(cls, kwargs: dict, effort: str | None = None) -> None:
        model = kwargs["model"]
        if effort:
            # The caller wants the model to think, at this effort
            kwargs["output_config"] = {**kwargs.get("output_config", {}), "effort": effort}
        for prefix, thinking in (() if effort else cls.THINKING_CONFIG):
            if model.startswith(prefix):
                if thinking is not None:
                    kwargs["thinking"] = dict(thinking)
                else:
                    kwargs["max_tokens"] += cls.THINKING_HEADROOM_TOKENS
                    kwargs["output_config"] = {
                        **kwargs.get("output_config", {}),
                        "effort": cls.ALWAYS_THINKING_EFFORT,
                    }
                break

        if model.startswith(cls.SERVER_FALLBACK_MODELS):
            # `fallbacks` isn't typed on messages.create, so it goes in extra_body
            kwargs.setdefault("extra_body", {})["fallbacks"] = "default"
            kwargs.setdefault("extra_headers", {})["anthropic-beta"] = cls.SERVER_FALLBACK_BETA

    @staticmethod
    def _cached_system(system_prompt: str | None, use_cache: bool) -> str | list[dict] | None:
        if not system_prompt or not use_cache:
            return system_prompt
        return [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}]

    # ------------------------------------------------------------------
    # Response handling
    # ------------------------------------------------------------------

    @staticmethod
    def raise_for_refusal(response) -> None:
        """A refusal comes back as HTTP 200 with no usable text."""
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise RefusalError(getattr(details, "category", None))

    @classmethod
    def extract_text(cls, response, *, last_block_only: bool = False) -> str:
        """
        Return the answer text, reading blocks by type: a response can start
        with thinking or fallback blocks. With server tools such as web
        search, Claude narrates between tool calls and the answer is the last
        text block, so pass last_block_only=True.
        """
        cls.raise_for_refusal(response)
        texts = [
            block.text
            for block in response.content
            if getattr(block, "type", None) == "text"
        ]
        if last_block_only:
            nonempty = [t for t in texts if t.strip()]
            return nonempty[-1] if nonempty else ""
        return "".join(texts)

    def _to_response(self, response, model: str) -> LLMResponse:
        usage = response.usage
        return LLMResponse(
            text=self.extract_text(response),
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            metadata={"stop_reason": response.stop_reason, "provider": "anthropic"},
        )

    # ------------------------------------------------------------------
    # Sync API (DataPoints)
    # ------------------------------------------------------------------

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
        """`temperature` and `json_mode` are accepted for interface parity and ignored."""
        kwargs = self.prepare_request(
            messages=[{"role": "user", "content": user_prompt}],
            model=model,
            max_tokens=max_tokens,
            system=self._cached_system(system_prompt, use_cache),
        )
        return self._to_response(self.client.messages.create(**kwargs), kwargs["model"])

    def complete_chat(
        self,
        messages: list[dict],
        system_prompt: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        use_cache: bool = False,
    ) -> LLMResponse:
        """Native multi-turn. `temperature` is accepted for interface parity and ignored."""
        kwargs = self.prepare_request(
            messages=[{"role": m["role"], "content": m["content"]} for m in messages],
            model=model,
            max_tokens=max_tokens,
            system=self._cached_system(system_prompt, use_cache),
        )
        return self._to_response(self.client.messages.create(**kwargs), kwargs["model"])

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
        Two cache breakpoints for the summarization shape: the system prompt and
        the instructions never change; only `dynamic_content` does.
        """
        kwargs = self.prepare_request(
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": instruction_prompt,
                        "cache_control": {"type": "ephemeral"},
                    },
                    {"type": "text", "text": dynamic_content},
                ],
            }],
            model=model,
            max_tokens=max_tokens,
            system=[{
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }],
        )
        return self._to_response(self.client.messages.create(**kwargs), kwargs["model"])

    # ------------------------------------------------------------------
    # Structured output (the style tool)
    # ------------------------------------------------------------------

    def prepare_structured(
        self,
        *,
        system: str,
        user: str,
        schema: dict,
        model: str | None = None,
        effort: str | None = None,
        max_tokens: int = STRUCTURED_MAX_TOKENS,
    ) -> dict:
        """Messages API kwargs for one structured call; kept separate so a test can
        see exactly what goes out. The system prompt is cached: it's the part that
        repeats from one call to the next."""
        kwargs = self.prepare_request(
            messages=[{"role": "user", "content": user}],
            model=model,
            max_tokens=max_tokens,
            system=self._cached_system(system, True),
            effort=effort,
        )
        kwargs["output_config"] = {
            **kwargs.get("output_config", {}),
            "format": {"type": "json_schema", "schema": clean_schema(schema)},
        }
        return kwargs

    def _structured_result(self, response, model: str, schema: dict, on_usage: UsageHook | None) -> dict:
        usage = getattr(response, "usage", None)
        if usage is not None:
            report_usage(on_usage, "claude:" + model, {
                "input_tokens": getattr(usage, "input_tokens", 0) or 0,
                "output_tokens": getattr(usage, "output_tokens", 0) or 0,
                "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
                "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
            })
        self.raise_for_refusal(response)
        if response.stop_reason == "max_tokens":
            raise StructuredOutputError("The model ran out of room before finishing its answer.")
        text = next(
            (b.text for b in response.content if getattr(b, "type", None) == "text"), None
        )
        if text is None:
            raise StructuredOutputError("The model returned no answer.")
        return apply_caps(parse_object(text, "Claude"), schema)

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: dict,
        model: str | None = None,
        effort: str | None = None,
        max_tokens: int = STRUCTURED_MAX_TOKENS,
        on_usage: UsageHook | None = None,
    ) -> dict:
        """
        One JSON object matching `schema`, via structured output.

        Raises RefusalError on a refusal that survives the server-side fallback,
        StructuredOutputError when no usable object comes back, and the SDK's
        own errors for API and network failures.
        """
        kwargs = self.prepare_structured(
            system=system, user=user, schema=schema, model=model, effort=effort, max_tokens=max_tokens
        )
        response = self.client.messages.create(**kwargs)
        return self._structured_result(response, kwargs["model"], schema, on_usage)

    async def complete_structured_async(
        self,
        *,
        system: str,
        user: str,
        schema: dict,
        model: str | None = None,
        effort: str | None = None,
        max_tokens: int = STRUCTURED_MAX_TOKENS,
        on_usage: UsageHook | None = None,
        timeout: float | None = None,
    ) -> dict:
        """`complete_structured`, on the async client."""
        kwargs = self.prepare_structured(
            system=system, user=user, schema=schema, model=model, effort=effort, max_tokens=max_tokens
        )
        response = await self._async(timeout).messages.create(**kwargs)
        return self._structured_result(response, kwargs["model"], schema, on_usage)

    # ------------------------------------------------------------------
    # Async API (Composer)
    # ------------------------------------------------------------------

    def _async(self, timeout: float | None):
        return self.async_client.with_options(timeout=timeout) if timeout else self.async_client

    async def create_message_async(
        self,
        *,
        messages: list[dict],
        model: str | None = None,
        max_tokens: int = 1024,
        system: str | list[dict] | None = None,
        timeout: float | None = None,
        **params: Any,
    ):
        """
        One Messages API call with the model's request shape applied; returns
        the SDK Message. For requests the helpers below don't cover, such as
        server tools. Raises RefusalError on a refusal.
        """
        kwargs = self.prepare_request(
            messages=messages, model=model, max_tokens=max_tokens, system=system, **params
        )
        response = await self._async(timeout).messages.create(**kwargs)
        self.raise_for_refusal(response)
        return response

    async def complete_async(
        self,
        user_prompt: str,
        system_prompt: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        use_cache: bool = False,
        json_mode: bool = False,
        *,
        system: list[dict] | None = None,
        timeout: float | None = None,
    ) -> LLMResponse:
        """
        Native async `complete`. Pass `system` instead of `system_prompt` for a
        multi-block system prompt with your own cache breakpoints.
        """
        kwargs = self.prepare_request(
            messages=[{"role": "user", "content": user_prompt}],
            model=model,
            max_tokens=max_tokens,
            system=system or self._cached_system(system_prompt, use_cache),
        )
        response = await self._async(timeout).messages.create(**kwargs)
        return self._to_response(response, kwargs["model"])

    async def complete_chat_async(
        self,
        messages: list[dict],
        system_prompt: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
        use_cache: bool = False,
    ) -> LLMResponse:
        kwargs = self.prepare_request(
            messages=[{"role": m["role"], "content": m["content"]} for m in messages],
            model=model,
            max_tokens=max_tokens,
            system=self._cached_system(system_prompt, use_cache),
        )
        response = await self.async_client.messages.create(**kwargs)
        return self._to_response(response, kwargs["model"])

    async def stream_chat_async(
        self,
        messages: list[dict],
        system_prompt: str | None = None,
        model: str | None = None,
        max_tokens: int = 1024,
        use_cache: bool = False,
        timeout: float | None = None,
    ) -> AsyncIterator[str | StreamEnd]:
        """
        Stream a multi-turn reply: yields each text delta as a `str`, then one
        `StreamEnd`. A refusal ends the stream with `stop_reason == "refusal"`
        rather than raising, since some text may already have been sent.
        """
        kwargs = self.prepare_request(
            messages=[{"role": m["role"], "content": m["content"]} for m in messages],
            model=model,
            max_tokens=max_tokens,
            system=self._cached_system(system_prompt, use_cache),
        )
        async with self._async(timeout).messages.stream(**kwargs) as stream:
            async for text in stream.text_stream:
                if text:
                    yield text
            final = await stream.get_final_message()
        category = None
        if final.stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
        yield StreamEnd(stop_reason=final.stop_reason, refusal_category=category)
