"""
dpcommon.summarize: the shared summary prompts, request, and parser.

Requests are checked through the real Anthropic SDK on a mock transport (the
shape Anthropic sees, cache breakpoints included) and on a plain provider for
everything else.
"""

import json

import anthropic
import httpx2
import pytest

from dpcommon.llm import AnthropicProvider, LLMProvider, LLMResponse, ModelTier, ProviderCapabilities
from dpcommon.summarize import (
    CRITIC_PROMPT,
    HOUSE_STYLE,
    INSTRUCTION_PROMPT,
    MAX_CONTENT_LENGTH,
    SYSTEM_PROMPT,
    build_article_content,
    loads_json,
    parse_summary,
    summarize,
    summarize_async,
)

REPLY = {
    "headline": "SQLite 3.50 adds JSONB indexes for faster document queries",
    "summary": "SQLite released version 3.50. It indexes JSONB columns.",
    "key_points": ["Version 3.50", "JSONB indexes", "", "Faster queries"],
    "content_type": "news",
}


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


def test_prompts_ask_for_the_four_keys_the_parser_reads():
    for key in ("headline", "summary", "key_points", "content_type"):
        assert f'"{key}"' in INSTRUCTION_PROMPT
    assert '"revisions_made"' in CRITIC_PROMPT
    assert "software developers" in SYSTEM_PROMPT
    assert "technology columnist" not in SYSTEM_PROMPT  # the voice both apps retired


def test_both_passes_carry_the_house_style():
    assert HOUSE_STYLE in INSTRUCTION_PROMPT
    assert HOUSE_STYLE in CRITIC_PROMPT
    for rule in ('"62%,"', '"U.S.,"', "serial comma", "per million tokens", "Google DeepMind",
                 '"24GB,"', '"Nvidia,"', "past tense", "sentence case"):
        assert rule in HOUSE_STYLE, rule


def test_prompts_no_longer_contradict_the_data_points_guide():
    for prompt in (INSTRUCTION_PROMPT, CRITIC_PROMPT):
        assert '"percent" not "%"' not in prompt
        assert '"8 billion" not "8B"' not in prompt
        assert 'words: "new,"' not in prompt  # the guide allows "new"
    # The worked example follows the rules it sits beside.
    assert "$3 per million input tokens. OpenAI reported a 12-point gain" in INSTRUCTION_PROMPT


# ---------------------------------------------------------------------------
# Article block
# ---------------------------------------------------------------------------


def test_article_block_carries_title_url_and_text():
    assert build_article_content("Body.", "T", "https://x.test") == (
        "Original title: T\nURL: https://x.test\n\nArticle:\nBody."
    )
    assert build_article_content("Body.") == "\nArticle:\nBody."


def test_long_articles_are_cut_with_a_note():
    block = build_article_content("x" * (MAX_CONTENT_LENGTH + 10))
    assert block.endswith("x" * 10 + "\n\n[Content truncated...]")
    assert block.count("x") == MAX_CONTENT_LENGTH


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_parses_the_json_reply():
    result = parse_summary(json.dumps(REPLY))
    assert result.from_json
    assert result.headline == REPLY["headline"]
    assert result.key_points == ["Version 3.50", "JSONB indexes", "Faster queries"]
    assert result.content_type == "news"


def test_parses_json_inside_a_code_fence():
    assert parse_summary("```json\n" + json.dumps(REPLY) + "\n```").headline == REPLY["headline"]
    assert loads_json("```\n{\"a\": 1}") == {"a": 1}
    assert loads_json("[1, 2]") is None


def test_enforces_the_limits():
    reply = dict(REPLY, headline="h" * 300, key_points=[f"p{i}" for i in range(8)])
    result = parse_summary(json.dumps(reply))
    assert len(result.headline) == 200
    assert len(result.key_points) == 5


def test_reads_the_older_prose_format():
    text = (
        "# Original title\n"
        "**Headline:** SQLite adds JSONB indexes\n"
        "**Summary:**\nSQLite released 3.50.\n"
        "**Key points:**\n- Version 3.50\n2. JSONB indexes\n"
    )
    result = parse_summary(text, title="Original title")
    assert not result.from_json
    assert result.headline == "SQLite adds JSONB indexes"
    assert result.summary == "SQLite released 3.50."
    assert result.key_points == ["Version 3.50", "JSONB indexes"]


def test_falls_back_to_first_sentence_and_whole_text():
    result = parse_summary("SQLite shipped. It is fast.")
    assert not result.from_json
    assert result.headline == "SQLite shipped."
    assert result.summary == "SQLite shipped. It is fast."


# ---------------------------------------------------------------------------
# Requests: any provider
# ---------------------------------------------------------------------------


class PlainProvider(LLMProvider):
    """A non-Anthropic provider that records its calls."""

    def __init__(self, text):
        self.text = text
        self.calls = []

    @property
    def name(self):
        return "plain"

    @property
    def capabilities(self):
        return ProviderCapabilities(supports_json_mode=True)

    def get_model_for_tier(self, tier):
        return f"plain-{tier.value}"

    def complete(self, user_prompt, system_prompt=None, model=None, max_tokens=1024,
                 temperature=0.0, use_cache=False, json_mode=False):
        self.calls.append(dict(user_prompt=user_prompt, system_prompt=system_prompt,
                               model=model, max_tokens=max_tokens, json_mode=json_mode))
        return LLMResponse(text=self.text, model=model)


def test_plain_provider_gets_both_prompts_and_json_mode():
    provider = PlainProvider(json.dumps(REPLY))
    result = summarize(provider, "Body.", "T")
    (call,) = provider.calls
    assert call["system_prompt"] == SYSTEM_PROMPT
    assert call["user_prompt"].startswith(INSTRUCTION_PROMPT + "\n\nOriginal title: T")
    assert call["json_mode"] is True
    assert call["model"] == "plain-standard"
    assert call["max_tokens"] == 2048
    assert result.model == "plain-standard"
    assert result.headline == REPLY["headline"]


async def test_plain_provider_async():
    provider = PlainProvider(json.dumps(REPLY))
    result = await summarize_async(provider, "Body.", tier=ModelTier.FAST)
    assert provider.calls[0]["model"] == "plain-fast"
    assert result.summary == REPLY["summary"]


# ---------------------------------------------------------------------------
# Requests: Anthropic, on the wire
# ---------------------------------------------------------------------------


def _api_message(text, model="claude-sonnet-5-5"):
    return {
        "id": "msg_t", "type": "message", "role": "assistant", "model": model,
        "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    }


@pytest.fixture
def wired():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_api_message(json.dumps(REPLY)))

    provider = AnthropicProvider(api_key="sk-test", workspace_id="")
    transport = httpx2.MockTransport(handler)
    provider.client = provider.client.copy(http_client=anthropic.DefaultHttpxClient(transport=transport))
    provider.async_client = provider.async_client.copy(
        http_client=anthropic.DefaultAsyncHttpxClient(transport=transport)
    )
    return provider, sent


def test_anthropic_caches_system_and_instructions(wired):
    provider, sent = wired
    result = summarize(provider, "Body.", "T", "https://x.test")
    (body,) = sent
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 2048
    assert body["system"] == [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
    instruction, article = body["messages"][0]["content"]
    assert instruction == {"type": "text", "text": INSTRUCTION_PROMPT, "cache_control": {"type": "ephemeral"}}
    assert article["text"].startswith("Original title: T\nURL: https://x.test")
    assert "cache_control" not in article
    assert result.headline == REPLY["headline"]


async def test_anthropic_async_caches_system_and_instructions(wired):
    provider, sent = wired
    result = await summarize_async(provider, "Body.", "T", timeout=30)
    (body,) = sent
    assert body["model"] == "claude-sonnet-5-5"
    assert [b["text"] for b in body["system"]] == [SYSTEM_PROMPT, INSTRUCTION_PROMPT]
    assert all(b["cache_control"] == {"type": "ephemeral"} for b in body["system"])
    assert body["messages"][0]["content"].startswith("Original title: T")
    assert result.content_type == "news"
