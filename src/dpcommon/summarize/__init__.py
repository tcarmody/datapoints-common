"""
Article summaries: the prompts, the request, and the parser that DataPoints and
Composer share, so both write summaries in the same voice.

    from dpcommon.summarize import summarize

    result = summarize(provider, content, title=title, url=url)
    result.headline, result.summary, result.key_points, result.content_type

`summarize_async` is the same for an async caller. Both make one request at the
STANDARD tier and parse the JSON it returns. DataPoints layers its critic pass,
cache, and model choice on top, using `request_summary` (the raw text) and
`parse_summary`; Composer calls `summarize_async` as is.

Content is sent as given: strip HTML first if it might have any.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..llm import AnthropicProvider, LLMProvider, ModelTier
from .prompts import CRITIC_PROMPT, HOUSE_STYLE, INSTRUCTION_PROMPT, SYSTEM_PROMPT

__all__ = [
    "CRITIC_PROMPT",
    "HOUSE_STYLE",
    "INSTRUCTION_PROMPT",
    "MAX_CONTENT_LENGTH",
    "MAX_OUTPUT_TOKENS",
    "SYSTEM_PROMPT",
    "SummaryResult",
    "build_article_content",
    "loads_json",
    "parse_summary",
    "request_summary",
    "request_summary_async",
    "summarize",
    "summarize_async",
]

# Characters of article text sent; the rest is cut with a note saying so.
MAX_CONTENT_LENGTH = 30000

# Output budget for a summary or critic pass. Comfortably above the ~600 tokens a
# summary needs; newer Claude tokenizers count more tokens for the same text, so
# leave headroom rather than risk a truncated JSON object.
MAX_OUTPUT_TOKENS = 2048

HEADLINE_MAX_CHARS = 200
MAX_KEY_POINTS = 5


@dataclass
class SummaryResult:
    """A parsed summary. `from_json` is False when the reply wasn't the JSON
    asked for and the fields were recovered from prose, best effort."""

    headline: str
    summary: str
    key_points: list[str] = field(default_factory=list)
    content_type: str | None = None
    from_json: bool = True
    model: str | None = None


def build_article_content(content: str, title: str = "", url: str = "") -> str:
    """The part of the request that changes: title, URL, and the article, cut to
    MAX_CONTENT_LENGTH."""
    title_line = f"Original title: {title}\n" if title else ""
    url_line = f"URL: {url}\n" if url else ""
    truncated = content[:MAX_CONTENT_LENGTH]
    if len(content) > MAX_CONTENT_LENGTH:
        truncated += "\n\n[Content truncated...]"
    return f"""{title_line}{url_line}
Article:
{truncated}"""


def loads_json(text: str) -> dict | None:
    """The JSON object in a model reply, allowing a Markdown code fence around
    it; None if there isn't one."""
    raw = text.strip()
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def request_summary(
    provider: LLMProvider,
    content: str,
    title: str = "",
    url: str = "",
    *,
    tier: ModelTier = ModelTier.STANDARD,
    max_tokens: int = MAX_OUTPUT_TOKENS,
):
    """One first-pass summary request; returns the provider's LLMResponse.

    On Anthropic the system prompt and the instructions are separate cache
    breakpoints, so only the article is billed in full after the first call.
    """
    model = provider.get_model_for_tier(tier)
    article = build_article_content(content, title, url)
    if isinstance(provider, AnthropicProvider):
        return provider.complete_with_cacheable_prefix(
            system_prompt=SYSTEM_PROMPT,
            instruction_prompt=INSTRUCTION_PROMPT,
            dynamic_content=article,
            model=model,
            max_tokens=max_tokens,
        )
    return provider.complete(
        user_prompt=f"{INSTRUCTION_PROMPT}\n\n{article}",
        system_prompt=SYSTEM_PROMPT,
        model=model,
        max_tokens=max_tokens,
        json_mode=provider.capabilities.supports_json_mode,
    )


async def request_summary_async(
    provider: LLMProvider,
    content: str,
    title: str = "",
    url: str = "",
    *,
    tier: ModelTier = ModelTier.STANDARD,
    max_tokens: int = MAX_OUTPUT_TOKENS,
    timeout: float | None = None,
):
    """Async `request_summary`. `timeout` applies on Anthropic only."""
    model = provider.get_model_for_tier(tier)
    article = build_article_content(content, title, url)
    if isinstance(provider, AnthropicProvider):
        return await provider.complete_async(
            user_prompt=article,
            model=model,
            max_tokens=max_tokens,
            system=[
                {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": INSTRUCTION_PROMPT, "cache_control": {"type": "ephemeral"}},
            ],
            timeout=timeout,
        )
    return await provider.complete_async(
        user_prompt=f"{INSTRUCTION_PROMPT}\n\n{article}",
        system_prompt=SYSTEM_PROMPT,
        model=model,
        max_tokens=max_tokens,
        json_mode=provider.capabilities.supports_json_mode,
    )


def summarize(
    provider: LLMProvider,
    content: str,
    title: str = "",
    url: str = "",
    *,
    tier: ModelTier = ModelTier.STANDARD,
) -> SummaryResult:
    """Summarize an article in one request and parse the reply."""
    response = request_summary(provider, content, title, url, tier=tier)
    result = parse_summary(response.text, title)
    result.model = response.model
    return result


async def summarize_async(
    provider: LLMProvider,
    content: str,
    title: str = "",
    url: str = "",
    *,
    tier: ModelTier = ModelTier.STANDARD,
    timeout: float | None = None,
) -> SummaryResult:
    """Async `summarize`."""
    response = await request_summary_async(
        provider, content, title, url, tier=tier, timeout=timeout
    )
    result = parse_summary(response.text, title)
    result.model = response.model
    return result


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_summary(text: str, title: str = "") -> SummaryResult:
    """Parse a summary or critic reply.

    Expects the JSON the prompts ask for. Anything else is read as the older
    "Headline: / Summary: / Key points:" prose, and failing that the first
    sentence becomes the headline and the whole reply the summary, with
    `from_json` False so a caller can refuse it instead.
    """
    data = loads_json(text)
    if data is not None:
        headline = str(data.get("headline") or "").strip()
        summary_text = str(data.get("summary") or "").strip()
        raw_points = data.get("key_points")
        key_points = (
            [str(p).strip() for p in raw_points if p and str(p).strip()]
            if isinstance(raw_points, list) else []
        )
        content_type = data.get("content_type")
        from_json = True
    else:
        headline, summary_text, key_points = _parse_legacy(text, title)
        content_type = None
        from_json = False

    headline = headline[:HEADLINE_MAX_CHARS]
    key_points = key_points[:MAX_KEY_POINTS]

    if not summary_text:
        summary_text = _strip_markdown(text)
    if not headline:
        sentences = text.split(".")
        headline = _strip_markdown(sentences[0]) + "." if sentences else _strip_markdown(text[:150])

    return SummaryResult(
        headline=headline,
        summary=summary_text,
        key_points=key_points,
        content_type=content_type if isinstance(content_type, str) else None,
        from_json=from_json,
    )


def _strip_markdown(s: str) -> str:
    """Remove **bold** and leading #s."""
    s = s.strip()
    while s.startswith("#"):
        s = s[1:].strip()
    return s.replace("**", "").strip()


def _parse_legacy(text: str, title: str = "") -> tuple[str, str, list[str]]:
    """Read the pre-JSON prose format. Returns (headline, summary, key points)."""
    headline = ""
    summary_text = ""
    key_points: list[str] = []

    def is_section_header(line: str, section: str) -> bool:
        cleaned = _strip_markdown(line).lower()
        return cleaned == f"{section}:" or cleaned.startswith(f"{section}:")

    def extract_after_colon(line: str) -> str:
        return _strip_markdown(line.split(":", 1)[1]) if ":" in line else ""

    current_section: str | None = None
    current_content: list[str] = []

    for line in text.strip().split("\n"):
        line_stripped = line.strip()
        if not line_stripped:
            continue

        if line_stripped.startswith("#") and title and _strip_markdown(line_stripped) == title:
            continue

        if is_section_header(line_stripped, "headline"):
            if current_section == "summary":
                summary_text = "\n".join(current_content).strip()
            current_section = "headline"
            current_content = []
            if rest := extract_after_colon(line_stripped):
                current_content.append(rest)
        elif is_section_header(line_stripped, "summary"):
            if current_section == "headline":
                headline = " ".join(current_content).strip()
            current_section = "summary"
            current_content = []
            if rest := extract_after_colon(line_stripped):
                current_content.append(rest)
        elif is_section_header(line_stripped, "url"):
            if current_section == "summary":
                summary_text = "\n".join(current_content).strip()
                current_content = []
            current_section = "url"
        elif (is_section_header(line_stripped, "key points")
              or "key point" in _strip_markdown(line_stripped).lower()):
            if current_section == "summary":
                summary_text = "\n".join(current_content).strip()
            elif current_section == "headline":
                headline = " ".join(current_content).strip()
            current_section = "points"
            current_content = []
        elif current_section == "points":
            cleaned = _strip_markdown(line_stripped)
            if cleaned.startswith(("•", "-", "·")):
                if point := cleaned.lstrip("•-·").strip():
                    key_points.append(point)
            elif cleaned and cleaned[0].isdigit():
                if point := cleaned.lstrip("0123456789.)").strip():
                    key_points.append(point)
        elif current_section == "url":
            pass
        elif current_section and line_stripped:
            current_content.append(_strip_markdown(line_stripped))

    if current_section == "headline" and not headline:
        headline = " ".join(current_content).strip()
    elif current_section == "summary" and not summary_text:
        summary_text = "\n".join(current_content).strip()

    return headline, summary_text, key_points
