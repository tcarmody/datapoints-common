"""
A local model, through Ollama's own `/api/chat`.

Ollama has no official Python SDK, so this is plain HTTP over the standard library: nothing to
install. Moved here from the style tool's `batchstyle/llm.py`, where its hybrid plan sends the
lighter reading passes to a model on the editor's Mac.

Two things a local model does that a cloud one doesn't, handled here:

- **A small default context.** Ollama's default can be 4,096 tokens on a small machine, far less
  than a long prompt, and its docs don't say what happens to a prompt that doesn't fit. So the
  context is set on every call (`num_ctx`), and an answer whose reported prompt length is far
  short of what was sent is refused rather than trusted: the model didn't read the whole prompt.
- **Slow answers.** A local model can take minutes; the default timeout is 15 minutes.
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request

from .base import LLMProvider, LLMResponse, ModelTier, ProviderCapabilities
from .structured import (
    StructuredOutputError,
    UsageHook,
    apply_caps,
    clean_schema,
    parse_object,
    report_usage,
)

RETRYABLE = (408, 409, 429, 500, 502, 503, 504)
MAX_BACKOFF = 30.0


def _backoff(attempt: int) -> float:
    return min(2 ** attempt + random.uniform(0, 1), MAX_BACKOFF)


class OllamaProvider(LLMProvider):
    """A model served by Ollama, by default on this machine."""

    TIER_MODELS: dict[ModelTier, str] = {}  # whatever the user has pulled; see `model`

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        num_ctx: int = 32768,
        keep_alive: str = "15m",
        timeout: float = 900.0,
        retries: int = 2,
    ):
        """
        Args:
            model: An Ollama model name, as `ollama list` shows it
            base_url: Where Ollama listens
            num_ctx: The context to give the model, in tokens
            keep_alive: How long Ollama keeps the model loaded after a call
            timeout: Seconds to wait for one answer
            retries: Further attempts after a retryable failure
        """
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.num_ctx = int(num_ctx)
        self.keep_alive = keep_alive
        self.timeout = timeout
        self.retries = retries

    @property
    def name(self) -> str:
        return "ollama"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_system_prompt=True,
            supports_prompt_caching=False,
            supports_json_mode=True,
            supports_streaming=False,
            max_context_tokens=self.num_ctx,
        )

    def get_model_for_tier(self, tier: ModelTier) -> str:
        return self.model

    # ------------------------------------------------------------------

    def chat_request(self, system: str, user: str, schema: dict | None, model: str | None = None) -> dict:
        """The `/api/chat` body; kept separate so a test can see exactly what goes out."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": user})
        body = {
            "model": model or self.model,
            "messages": messages,
            "stream": False,
            "options": {"num_ctx": self.num_ctx, "temperature": 0},
            "keep_alive": self.keep_alive,
        }
        if schema is not None:
            body["format"] = clean_schema(schema)
        return body

    def _post(self, body: dict) -> dict:
        url = self.base_url + "/api/chat"
        data = json.dumps(body).encode("utf-8")
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                url, data=data, method="POST", headers={"content-type": "application/json"}
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in RETRYABLE and attempt < self.retries:
                    time.sleep(_backoff(attempt))
                    continue
                if exc.code == 404:
                    raise StructuredOutputError(
                        f"Ollama has no model {body['model']!r}. Pull it with "
                        f"`ollama pull {body['model']}`."
                    ) from None
                raise StructuredOutputError(f"Ollama refused the request: {detail or exc.code}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt < self.retries:
                    time.sleep(_backoff(attempt))
                    continue
                raise StructuredOutputError(
                    f"Could not reach Ollama at {self.base_url}: {exc}. Is it running?"
                ) from None
        raise StructuredOutputError("Ollama gave no answer.")  # not reached

    def _check_read(self, data: dict, system: str, user: str) -> None:
        read = int(data.get("prompt_eval_count") or 0) + int(data.get("prompt_eval_cached_count") or 0)
        # A prompt cut to fit the context reads as a shorter one with no error. Four characters
        # a token is generous to English; half of that is a wide margin.
        sent = (len(system) + len(user)) / 4
        if read and read < sent * 0.5:
            raise StructuredOutputError(
                "The local model read about %d of the %d or so tokens sent, so its context is "
                "too small for this prompt. Raise num_ctx." % (read, sent)
            )
        if data.get("done_reason") == "length":
            raise StructuredOutputError("The local model ran out of room before finishing its answer.")

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: dict,
        model: str | None = None,
        on_usage: UsageHook | None = None,
    ) -> dict:
        """One JSON object matching `schema`, via Ollama's `format`. Every failure, network
        included, raises StructuredOutputError with a message for the user."""
        body = self.chat_request(system, user, schema, model)
        data = self._post(body)
        report_usage(on_usage, "local:" + body["model"], {
            "input_tokens": int(data.get("prompt_eval_count") or 0),
            "cache_read_input_tokens": int(data.get("prompt_eval_cached_count") or 0),
            "output_tokens": int(data.get("eval_count") or 0),
        })
        self._check_read(data, system, user)
        content = (data.get("message") or {}).get("content") or ""
        return apply_caps(parse_object(content, "The local model"), schema)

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
        """Plain text. `max_tokens`, `temperature`, `use_cache` and `json_mode` are accepted for
        interface parity; use `complete_structured` for JSON."""
        body = self.chat_request(system_prompt or "", user_prompt, None, model)
        data = self._post(body)
        self._check_read(data, system_prompt or "", user_prompt)
        return LLMResponse(
            text=(data.get("message") or {}).get("content") or "",
            model=body["model"],
            input_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
            cached_tokens=int(data.get("prompt_eval_cached_count") or 0),
            metadata={"provider": "ollama", "done_reason": data.get("done_reason")},
        )

    def list_models(self, timeout: float = 1.5) -> list[str] | None:
        """The models Ollama has pulled, or None when it isn't reachable."""
        try:
            with urllib.request.urlopen(self.base_url + "/api/tags", timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError):
            return None
        names = (m.get("name") or m.get("model") for m in data.get("models") or [])
        return [n for n in names if n]
