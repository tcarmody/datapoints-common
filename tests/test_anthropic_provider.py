"""
Anthropic provider tests.

Request shaping is checked on a fake client (fast, exact kwargs). The wire
format is checked through the real SDK with an httpx2 mock transport, so an
SDK upgrade that changes what goes over the network fails here.
"""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from dpcommon.llm import AnthropicProvider, ModelTier, RefusalError, StreamEnd


# ---------------------------------------------------------------------------
# Request shaping (fake client)
# ---------------------------------------------------------------------------


class FakeMessages:
    """Captures the kwargs the provider sends to the Messages API."""

    def __init__(self):
        self.kwargs = None
        self.content = [SimpleNamespace(type="text", text="ok")]
        self.stop_reason = "end_turn"
        self.stop_details = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            content=self.content,
            stop_reason=self.stop_reason,
            stop_details=self.stop_details,
            usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0),
        )


@pytest.fixture
def provider():
    p = AnthropicProvider(api_key="test-key")
    p.client = SimpleNamespace(messages=FakeMessages())
    return p


def _sent(provider):
    return provider.client.messages.kwargs


class TestTierModels:
    def test_tiers_map_to_5_5_models(self, provider):
        assert provider.get_model_for_tier(ModelTier.FAST) == "claude-haiku-5-5"
        assert provider.get_model_for_tier(ModelTier.STANDARD) == "claude-sonnet-5-5"
        assert provider.get_model_for_tier(ModelTier.ADVANCED) == "claude-opus-5-5"

    def test_default_model_is_sonnet_5_5(self, provider):
        provider.complete(user_prompt="hi")
        assert _sent(provider)["model"] == "claude-sonnet-5-5"

    def test_aliases_resolve(self):
        for alias, model in [
            ("haiku", "claude-haiku-5-5"),
            ("sonnet", "claude-sonnet-5-5"),
            ("opus", "claude-opus-5-5"),
        ]:
            assert AnthropicProvider(api_key="k", default_model=alias)._default_model == model


class TestSamplingParametersNeverSent:
    """API version 2026-10-21 rejects temperature/top_p/top_k on every model."""

    @pytest.mark.parametrize(
        "model",
        ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5", "claude-sonnet-5", "claude-haiku-4-5"],
    )
    def test_complete_drops_temperature(self, provider, model):
        provider.complete(user_prompt="hi", temperature=0.7, model=model)
        assert "temperature" not in _sent(provider)

    def test_complete_chat_drops_temperature(self, provider):
        provider.complete_chat(messages=[{"role": "user", "content": "hi"}], temperature=0.7)
        assert "temperature" not in _sent(provider)

    def test_prepare_request_strips_sampling_params(self, provider):
        kwargs = provider.prepare_request(
            messages=[{"role": "user", "content": "hi"}], temperature=0.2, top_p=0.9, top_k=5
        )
        assert not {"temperature", "top_p", "top_k"} & kwargs.keys()


class TestSonnet55:
    """"disabled" thinking is a 400 on Sonnet 5.5, so send between_tools."""

    def test_turns_thinking_off(self, provider):
        provider.complete(user_prompt="hi", max_tokens=300, model="claude-sonnet-5-5")
        sent = _sent(provider)
        assert sent["thinking"] == {"type": "between_tools"}
        assert sent["max_tokens"] == 300

    def test_cacheable_prefix_keeps_breakpoints(self, provider):
        provider.complete_with_cacheable_prefix(
            system_prompt="sys", instruction_prompt="inst", dynamic_content="content",
            model="claude-sonnet-5-5",
        )
        sent = _sent(provider)
        assert sent["thinking"] == {"type": "between_tools"}
        assert sent["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert sent["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}

    def test_requests_server_side_fallback(self, provider):
        provider.complete(user_prompt="hi", model="claude-sonnet-5-5")
        sent = _sent(provider)
        assert sent["extra_body"] == {"fallbacks": "default"}
        assert sent["extra_headers"] == {"anthropic-beta": "server-side-fallback-2026-07-01"}

    def test_use_cache_marks_system_prompt(self, provider):
        provider.complete(user_prompt="hi", system_prompt="sys", use_cache=True)
        assert _sent(provider)["system"] == [
            {"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}
        ]


class TestOpus55:
    """Thinking can't be turned off: low effort plus max_tokens headroom."""

    def test_low_effort_with_headroom_and_fallback(self, provider):
        provider.complete(user_prompt="hi", max_tokens=300, model="claude-opus-5-5")
        sent = _sent(provider)
        assert "thinking" not in sent
        assert sent["max_tokens"] == 300 + AnthropicProvider.THINKING_HEADROOM_TOKENS
        assert sent["output_config"] == {"effort": "low"}
        assert sent["extra_body"] == {"fallbacks": "default"}


class TestHaiku55:
    """Thinking can still be disabled; no server-side fallback."""

    def test_disables_thinking_without_fallback(self, provider):
        provider.complete(user_prompt="hi", model="claude-haiku-5-5")
        sent = _sent(provider)
        assert sent["thinking"] == {"type": "disabled"}
        assert "extra_body" not in sent
        assert "extra_headers" not in sent


class TestPreviousGenerationModels:
    def test_sonnet_5_keeps_disabled_thinking(self, provider):
        provider.complete(user_prompt="hi", model="claude-sonnet-5")
        assert _sent(provider)["thinking"] == {"type": "disabled"}
        assert "extra_body" not in _sent(provider)

    def test_haiku_4_5_gets_no_thinking_config(self, provider):
        provider.complete(user_prompt="hi", model="claude-haiku-4-5")
        assert "thinking" not in _sent(provider)


class TestResponseParsing:
    def test_reads_text_blocks_by_type(self, provider):
        provider.client.messages.content = [
            SimpleNamespace(type="fallback"),
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="ok"),
        ]
        assert provider.complete(user_prompt="hi").text == "ok"

    def test_refusal_raises_with_category(self, provider):
        provider.client.messages.content = []
        provider.client.messages.stop_reason = "refusal"
        provider.client.messages.stop_details = SimpleNamespace(category="cyber")
        with pytest.raises(RefusalError, match="declined.*cyber") as info:
            provider.complete(user_prompt="hi")
        assert info.value.category == "cyber"

    def test_refusal_is_a_runtime_error(self, provider):
        # Callers written against the old `raise RuntimeError` keep catching it
        provider.client.messages.content = []
        provider.client.messages.stop_reason = "refusal"
        with pytest.raises(RuntimeError, match="unspecified"):
            provider.complete_chat(messages=[{"role": "user", "content": "hi"}])

    def test_last_block_only_skips_narration(self):
        response = SimpleNamespace(
            stop_reason="end_turn",
            content=[
                SimpleNamespace(type="text", text="Let me search for that."),
                SimpleNamespace(type="server_tool_use"),
                SimpleNamespace(type="text", text='{"verdict": "supported"}'),
                SimpleNamespace(type="text", text="  "),
            ],
        )
        assert AnthropicProvider.extract_text(response, last_block_only=True) == '{"verdict": "supported"}'


class TestWorkspaceHeader:
    """
    Keys that aren't scoped to a workspace (the Console's default for new
    personal keys) get a 400 unless every request names the workspace.
    """

    def test_explicit_workspace_id(self):
        p = AnthropicProvider(api_key="k", workspace_id="wrkspc_test")
        assert p.client.default_headers["anthropic-workspace-id"] == "wrkspc_test"
        assert p.async_client.default_headers["anthropic-workspace-id"] == "wrkspc_test"

    def test_workspace_id_from_environment(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", " wrkspc_env ")
        p = AnthropicProvider(api_key="k")
        assert p.client.default_headers["anthropic-workspace-id"] == "wrkspc_env"

    def test_no_header_without_workspace_id(self, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_WORKSPACE_ID", raising=False)
        p = AnthropicProvider(api_key="k")
        assert "anthropic-workspace-id" not in p.client.default_headers

    def test_explicit_empty_overrides_environment(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_env")
        p = AnthropicProvider(api_key="k", workspace_id="")
        assert "anthropic-workspace-id" not in p.client.default_headers


# ---------------------------------------------------------------------------
# Wire format (real SDK, mock transport)
# ---------------------------------------------------------------------------


def _message(text="ok", stop_reason="end_turn", model="claude-sonnet-5-5", extra=None):
    body = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}] if text is not None else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 12, "output_tokens": 3, "cache_read_input_tokens": 7},
    }
    body.update(extra or {})
    return body


def _sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def _stream_events(chunks, stop_reason="end_turn", extra_delta=None):
    start = _message(text=None, stop_reason=None)
    events = [
        {"type": "message_start", "message": start},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    ]
    events += [
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": c}}
        for c in chunks
    ]
    delta = {"stop_reason": stop_reason, "stop_sequence": None, **(extra_delta or {})}
    events += [
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": delta, "usage": {"output_tokens": len(chunks)}},
        {"type": "message_stop"},
    ]
    return events


class Recorder:
    def __init__(self, body=None, sse=None):
        self.requests: list[httpx2.Request] = []
        self.body = body or _message()
        self.sse = sse

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.sse is not None:
            return httpx2.Response(
                200, text=self.sse, headers={"content-type": "text/event-stream"}
            )
        return httpx2.Response(200, json=self.body)

    @property
    def json(self) -> dict:
        return json.loads(self.requests[-1].content)

    @property
    def headers(self):
        return self.requests[-1].headers


def _wired(recorder, *, workspace_id="wrkspc_wire"):
    p = AnthropicProvider(api_key="sk-test", workspace_id=workspace_id)
    transport = httpx2.MockTransport(recorder)
    p.client = p.client.copy(http_client=anthropic.DefaultHttpxClient(transport=transport))
    p.async_client = p.async_client.copy(
        http_client=anthropic.DefaultAsyncHttpxClient(transport=transport)
    )
    return p


class TestWireFormat:
    def test_sync_request_on_the_wire(self):
        rec = Recorder()
        result = _wired(rec).complete(user_prompt="hi", temperature=0.5, max_tokens=200)

        assert result.text == "ok"
        assert (result.input_tokens, result.output_tokens, result.cached_tokens) == (12, 3, 7)
        assert rec.headers["anthropic-version"] == "2026-10-21"
        assert rec.headers["authorization"] == "Bearer sk-test"
        assert rec.headers["anthropic-workspace-id"] == "wrkspc_wire"
        assert "server-side-fallback-2026-07-01" in rec.headers["anthropic-beta"]
        body = rec.json
        assert body["model"] == "claude-sonnet-5-5"
        assert body["max_tokens"] == 200
        assert body["thinking"] == {"type": "between_tools"}
        assert body["fallbacks"] == "default"
        assert "temperature" not in body

    def test_opus_output_config_on_the_wire(self):
        rec = Recorder(body=_message(model="claude-opus-5-5"))
        _wired(rec).complete(user_prompt="hi", model="opus", max_tokens=100)
        assert rec.json["output_config"] == {"effort": "low"}
        assert rec.json["max_tokens"] == 100 + AnthropicProvider.THINKING_HEADROOM_TOKENS

    async def test_async_create_message_passes_tools(self):
        rec = Recorder()
        tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 2}]
        msg = await _wired(rec).create_message_async(
            messages=[{"role": "user", "content": "check"}], tools=tools, timeout=5
        )
        assert rec.json["tools"] == tools
        assert AnthropicProvider.extract_text(msg) == "ok"

    async def test_async_refusal_raises(self):
        rec = Recorder(
            body=_message(text=None, stop_reason="refusal",
                          extra={"stop_details": {"type": "refusal", "category": "bio", "explanation": None}})
        )
        with pytest.raises(RefusalError) as info:
            await _wired(rec).complete_async(user_prompt="hi")
        assert info.value.category == "bio"

    async def test_complete_async_with_system_blocks(self):
        rec = Recorder(body=_message(model="claude-haiku-5-5"))
        system = [
            {"type": "text", "text": "a", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "b", "cache_control": {"type": "ephemeral"}},
        ]
        await _wired(rec).complete_async(user_prompt="hi", model="haiku", system=system)
        assert rec.json["system"] == system
        assert rec.json["thinking"] == {"type": "disabled"}

    async def test_stream_yields_text_then_end(self):
        rec = Recorder(sse=_sse(_stream_events(["Hel", "lo"])))
        items = [
            item async for item in _wired(rec).stream_chat_async(
                messages=[{"role": "user", "content": "hi"}], system_prompt="sys"
            )
        ]
        assert items == ["Hel", "lo", StreamEnd(stop_reason="end_turn")]
        assert rec.json["stream"] is True
        assert rec.json["thinking"] == {"type": "between_tools"}

    async def test_stream_refusal_ends_with_category(self):
        events = _stream_events(
            ["partial"], stop_reason="refusal",
            extra_delta={"stop_details": {"type": "refusal", "category": "cyber", "explanation": None}},
        )
        rec = Recorder(sse=_sse(events))
        items = [
            item async for item in _wired(rec).stream_chat_async(
                messages=[{"role": "user", "content": "hi"}]
            )
        ]
        assert items[0] == "partial"
        assert items[-1].stop_reason == "refusal"
        assert items[-1].refusal_category in ("cyber", "unspecified")
