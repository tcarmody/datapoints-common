"""
Structured output: one JSON object matching a schema, from any provider.

Each provider asks for structured output its own way (Claude's `output_config.format`, Gemini's
`response_json_schema`, Ollama's `format`). What they share lives here:

- **One schema for all.** Claude's structured output requires `additionalProperties: false` on
  every object and rejects length and range limits; the others accept or ignore both. So every
  schema goes out with the first added and the second removed (`clean_schema`), and list caps
  are applied to the answer afterwards (`apply_caps`). A schema that asked for at most six items
  still gets at most six.
- **One error for a bad answer.** `StructuredOutputError` says, in a sentence a user can read,
  why no usable object came back: the model ran out of room, returned nothing, or returned
  something that isn't a JSON object. API and network errors stay the SDK's own.
- **One usage hook.** `UsageHook` is called with the model and its token counts after each call,
  so an application can total its spend without each provider knowing how.

Moved here from the style tool's `batchstyle/llm.py`.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Callable

# Called after each structured call: (provider:model, {input_tokens, output_tokens,
# cache_read_input_tokens, and for Claude cache_creation_input_tokens}).
UsageHook = Callable[[str, dict[str, int]], None]

# Room for one answer. Current models think before answering and the thinking counts against
# this, so the default sits well above the longest answer a structured call writes.
STRUCTURED_MAX_TOKENS = 16000


class StructuredOutputError(RuntimeError):
    """No usable JSON object came back. The message is written for the user."""


# Keywords Claude's structured output does not support. Gemini and Ollama accept or ignore them,
# so leaving them out costs nothing there; list caps are applied to the answer instead.
_UNSUPPORTED = {
    "maxItems", "minItems", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "multipleOf", "minLength", "maxLength", "uniqueItems", "minProperties", "maxProperties",
    "pattern",
}


def clean_schema(schema: dict) -> dict:
    """The schema as every provider accepts it: no length or range limits, and no extra
    properties on any object. The input is not modified."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            out = {k: walk(v) for k, v in node.items() if k not in _UNSUPPORTED}
            if out.get("type") == "object" or "properties" in out:
                out["additionalProperties"] = False
                out.setdefault("properties", {})
            return out
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(copy.deepcopy(schema))


def apply_caps(data: Any, schema: dict) -> Any:
    """Cut every list in the answer to the schema's maxItems, which the request couldn't carry."""
    if not isinstance(schema, dict):
        return data
    if isinstance(data, list):
        cap = schema.get("maxItems")
        items = schema.get("items") or {}
        data = [apply_caps(x, items) for x in data]
        return data[:cap] if isinstance(cap, int) else data
    if isinstance(data, dict):
        props = schema.get("properties") or {}
        return {k: apply_caps(v, props.get(k, {})) for k, v in data.items()}
    return data


def parse_object(text: str | None, who: str) -> dict:
    """The answer as a dict, or StructuredOutputError naming `who` answered."""
    try:
        data = json.loads(text or "")
    except (TypeError, ValueError):
        raise StructuredOutputError(f"{who} did not return valid JSON.") from None
    if not isinstance(data, dict):
        raise StructuredOutputError(f"{who} returned JSON that is not an object.")
    return data


def report_usage(hook: UsageHook | None, model_key: str, usage: dict[str, int]) -> None:
    """Call the hook, if any. A failing hook never fails the call it reports on."""
    if hook is None:
        return
    try:
        hook(model_key, usage)
    except Exception:  # noqa: BLE001 - accounting must not break a request
        pass
