"""
Structured output across providers: the shared schema handling, and each provider's
`complete_structured` (Anthropic, Google, Ollama). Moved from the style tool, so these pin the
request shapes it relied on.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from dpcommon.llm import (
    AnthropicProvider,
    OllamaProvider,
    RefusalError,
    StructuredOutputError,
    apply_caps,
    clean_schema,
)
from dpcommon.llm.google import GoogleProvider

SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "maxItems": 2,
            "items": {
                "type": "object",
                "properties": {"passage": {"type": "string", "maxLength": 200}},
                "required": ["passage"],
            },
        }
    },
    "required": ["findings"],
}
ANSWER = {"findings": [{"passage": "a"}, {"passage": "b"}, {"passage": "c"}]}


# ---------------------------------------------------------------------------
# Shared schema handling
# ---------------------------------------------------------------------------


def test_clean_schema_drops_limits_and_closes_every_object():
    cleaned = clean_schema(SCHEMA)
    assert cleaned["additionalProperties"] is False
    findings = cleaned["properties"]["findings"]
    assert "maxItems" not in findings
    item = findings["items"]
    assert item["additionalProperties"] is False
    assert "maxLength" not in item["properties"]["passage"]
    assert SCHEMA["properties"]["findings"]["maxItems"] == 2, "input must not be modified"


def test_apply_caps_cuts_lists_to_max_items():
    assert apply_caps(ANSWER, SCHEMA) == {"findings": [{"passage": "a"}, {"passage": "b"}]}


# ---------------------------------------------------------------------------
# Anthropic
# ---------------------------------------------------------------------------


def _claude_response(text=json.dumps(ANSWER), stop_reason="end_turn", category=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking="..."), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category=category) if category else None,
        usage=SimpleNamespace(
            input_tokens=100, output_tokens=20, cache_read_input_tokens=80, cache_creation_input_tokens=0
        ),
    )


class FakeMessages:
    def __init__(self, response=None):
        self.kwargs = None
        self.response = response or _claude_response()

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


class FakeAsyncMessages(FakeMessages):
    async def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


@pytest.fixture
def claude():
    p = AnthropicProvider(api_key="test-key")
    p.client = SimpleNamespace(messages=FakeMessages())
    return p


def test_claude_structured_request_shape(claude):
    claude.complete_structured(
        system="the standard", user="the copy", schema=SCHEMA, model="opus", effort="high"
    )
    sent = claude.client.messages.kwargs
    assert sent["model"] == "claude-opus-5-5"
    assert sent["system"] == [{"type": "text", "text": "the standard", "cache_control": {"type": "ephemeral"}}]
    assert sent["messages"] == [{"role": "user", "content": "the copy"}]
    assert sent["output_config"]["effort"] == "high"
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": clean_schema(SCHEMA)}
    # With an effort, the model thinks: no thinking override, no added headroom
    assert "thinking" not in sent
    assert sent["max_tokens"] == 16000
    assert sent["extra_body"] == {"fallbacks": "default"}


def test_claude_structured_returns_capped_object_and_reports_usage(claude):
    seen = []
    out = claude.complete_structured(
        system="s", user="u", schema=SCHEMA, on_usage=lambda m, u: seen.append((m, u))
    )
    assert out == {"findings": [{"passage": "a"}, {"passage": "b"}]}
    assert seen[0][0] == "claude:claude-sonnet-5-5"
    assert seen[0][1]["cache_read_input_tokens"] == 80


def test_a_failing_usage_hook_does_not_fail_the_call(claude):
    def broken(model, usage):
        raise ValueError("bookkeeping bug")

    assert claude.complete_structured(system="s", user="u", schema=SCHEMA, on_usage=broken)


def test_without_effort_the_model_rules_apply_as_before(claude):
    kwargs = claude.prepare_request(messages=[{"role": "user", "content": "hi"}], model="claude-opus-5-5")
    assert kwargs["output_config"] == {"effort": "low"}
    assert kwargs["max_tokens"] == 1024 + AnthropicProvider.THINKING_HEADROOM_TOKENS
    sonnet = claude.prepare_request(messages=[{"role": "user", "content": "hi"}], model="claude-sonnet-5-5")
    assert sonnet["thinking"] == {"type": "between_tools"}


@pytest.mark.parametrize("model", ["claude-fable-5-2", "claude-fable-5-1", "claude-opus-5", "claude-opus-5-5"])
def test_fable_and_opus_5_take_the_server_side_fallback(claude, model):
    kwargs = claude.prepare_request(messages=[{"role": "user", "content": "hi"}], model=model)
    assert kwargs["extra_body"] == {"fallbacks": "default"}


def test_haiku_takes_no_fallback(claude):
    kwargs = claude.prepare_request(messages=[{"role": "user", "content": "hi"}], model="claude-haiku-5-5")
    assert "extra_body" not in kwargs


def test_fable_alias():
    assert AnthropicProvider(api_key="k", default_model="fable")._default_model == "claude-fable-5-2"


@pytest.mark.parametrize(
    ("response", "error", "match"),
    [
        (_claude_response(stop_reason="max_tokens"), StructuredOutputError, "ran out of room"),
        (_claude_response(text="not json"), StructuredOutputError, "valid JSON"),
        (_claude_response(text="[1, 2]"), StructuredOutputError, "not an object"),
        (_claude_response(stop_reason="refusal", category="cyber"), RefusalError, "cyber"),
    ],
)
def test_claude_structured_failures(claude, response, error, match):
    claude.client.messages.response = response
    with pytest.raises(error, match=match):
        claude.complete_structured(system="s", user="u", schema=SCHEMA)


def test_claude_structured_async(claude):
    claude.async_client = SimpleNamespace(
        messages=FakeAsyncMessages(), with_options=lambda **kw: claude.async_client
    )
    out = asyncio.run(claude.complete_structured_async(system="s", user="u", schema=SCHEMA, effort="medium"))
    assert len(out["findings"]) == 2
    assert claude.async_client.messages.kwargs["output_config"]["effort"] == "medium"


# ---------------------------------------------------------------------------
# Google
# ---------------------------------------------------------------------------


class FakeModels:
    def __init__(self, text=json.dumps(ANSWER), finish="STOP"):
        self.kwargs = None
        self.text = text
        self.finish = finish

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            text=self.text,
            candidates=[SimpleNamespace(finish_reason=self.finish)],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100, cached_content_token_count=60,
                candidates_token_count=10, thoughts_token_count=30,
            ),
        )


@pytest.fixture
def gemini():
    p = GoogleProvider(api_key="test-key")
    p.client = SimpleNamespace(models=FakeModels())
    return p


def test_gemini_structured_request_shape_and_usage(gemini):
    seen = []
    out = gemini.complete_structured(
        system="sys", user="copy", schema=SCHEMA, model="carbon", thinking="high",
        on_usage=lambda m, u: seen.append((m, u)),
    )
    sent = gemini.client.models.kwargs
    config = sent["config"]
    assert sent["model"] == "gemini-4-carbon"
    assert config.system_instruction == "sys"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == clean_schema(SCHEMA)
    assert config.thinking_config.thinking_level.value.lower() == "high"
    assert out == {"findings": [{"passage": "a"}, {"passage": "b"}]}
    assert seen == [("gemini:gemini-4-carbon", {"input_tokens": 40, "cache_read_input_tokens": 60, "output_tokens": 40})]


def test_gemini_structured_leaves_thinking_to_the_model_by_default(gemini):
    gemini.complete_structured(system="s", user="u", schema=SCHEMA)
    assert gemini.client.models.kwargs["config"].thinking_config is None


def test_gemini_structured_out_of_room(gemini):
    gemini.client.models = FakeModels(text=None, finish="FinishReason.MAX_TOKENS")
    with pytest.raises(StructuredOutputError, match="ran out of room"):
        gemini.complete_structured(system="s", user="u", schema=SCHEMA)


def test_gemini_retries_are_opt_in():
    assert GoogleProvider(api_key="k", retries=4).client is not None


# ---------------------------------------------------------------------------
# Ollama, against a stub server on localhost
# ---------------------------------------------------------------------------


class _Ollama(BaseHTTPRequestHandler):
    reply: dict = {}
    status = 200
    seen: list = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        type(self).seen.append(body)
        self.send_response(type(self).status)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(type(self).reply).encode())

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"models": [{"name": "qwen4:14b"}, {"model": "llama5"}]}).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def ollama():
    _Ollama.seen = []
    _Ollama.status = 200
    server = HTTPServer(("127.0.0.1", 0), _Ollama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield OllamaProvider(model="qwen4:14b", base_url=f"http://127.0.0.1:{server.server_port}", retries=0)
    server.shutdown()


def test_ollama_structured_request_and_answer(ollama):
    _Ollama.reply = {
        "message": {"content": json.dumps(ANSWER)}, "done_reason": "stop",
        "prompt_eval_count": 10, "eval_count": 5,
    }
    seen = []
    out = ollama.complete_structured(system="s", user="u", schema=SCHEMA, on_usage=lambda m, u: seen.append(m))
    body = _Ollama.seen[0]
    assert body["format"] == clean_schema(SCHEMA)
    assert body["options"]["num_ctx"] == 32768
    assert body["messages"][0] == {"role": "system", "content": "s"}
    assert out == {"findings": [{"passage": "a"}, {"passage": "b"}]}
    assert seen == ["local:qwen4:14b"]


def test_ollama_refuses_an_answer_to_a_truncated_prompt(ollama):
    _Ollama.reply = {"message": {"content": "{}"}, "prompt_eval_count": 100}
    with pytest.raises(StructuredOutputError, match="context is too small"):
        ollama.complete_structured(system="x" * 4000, user="y" * 4000, schema=SCHEMA)


def test_ollama_missing_model(ollama):
    _Ollama.status = 404
    _Ollama.reply = {"error": "model not found"}
    with pytest.raises(StructuredOutputError, match="ollama pull qwen4:14b"):
        ollama.complete_structured(system="s", user="u", schema=SCHEMA)


def test_ollama_unreachable():
    p = OllamaProvider(model="m", base_url="http://127.0.0.1:9", retries=0, timeout=2)
    with pytest.raises(StructuredOutputError, match="Is it running"):
        p.complete_structured(system="s", user="u", schema=SCHEMA)
    assert p.list_models(timeout=0.5) is None


def test_ollama_lists_models(ollama):
    assert ollama.list_models() == ["qwen4:14b", "llama5"]
