import json

import pytest

from miniharness import llm

# Recorded-style stream: keep-alive comment, text, two parallel tool calls split across deltas,
# then a usage-only chunk with empty choices.
CHUNKS = [
    {"choices": [{"delta": {"role": "assistant", "content": "Let me "}}]},
    {"choices": [{"delta": {"reasoning": "thinking…"}}]},
    {"choices": [{"delta": {"content": "look."}}]},
    {"choices": [{"delta": {"tool_calls": [
        {"index": 0, "id": "call_a", "type": "function", "function": {"name": "read", "arguments": ""}}]}}]},
    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{\"path\": "}}]}}]},
    {"choices": [{"delta": {"tool_calls": [
        {"index": 1, "id": "call_b", "type": "function", "function": {"name": "bash", "arguments": "{\"comm"}}]}}]},
    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"a.py\"}"}}]}}]},
    {"choices": [{"delta": {"tool_calls": [{"index": 1, "function": {"arguments": "and\": \"ls\"}"}}]}}]},
    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}},
]


def sse_lines(chunks):
    lines = [": OPENROUTER PROCESSING", ""]
    for c in chunks:
        lines += [f"data: {json.dumps(c)}", ""]
    return lines + ["data: [DONE]", "", "data: {\"ignored\": true}"]


def test_parse_sse_skips_comments_and_stops_at_done():
    assert list(llm.parse_sse(sse_lines(CHUNKS))) == CHUNKS


def test_parse_sse_error_chunk():
    with pytest.raises(llm.LLMError, match="overloaded"):
        list(llm.parse_sse(['data: {"error": {"message": "overloaded"}}']))


def test_accumulate():
    events = list(llm.accumulate(CHUNKS))
    assert [v for k, v in events if k == "text"] == ["Let me ", "look."]
    assert ("reasoning", "thinking…") in events
    assert ("usage", CHUNKS[-1]["usage"]) in events
    kind, msg = events[-1]
    assert kind == "message"
    assert msg["content"] == "Let me look."
    assert [(c["id"], c["function"]["name"], json.loads(c["function"]["arguments"]))
            for c in msg["tool_calls"]] == [("call_a", "read", {"path": "a.py"}),
                                            ("call_b", "bash", {"command": "ls"})]


def test_accumulate_text_only():
    events = list(llm.accumulate([{"choices": [{"delta": {"content": "hi"}}]}]))
    assert events[-1] == ("message", {"role": "assistant", "content": "hi"})


def test_config_key_fallback(monkeypatch):
    for k in ("MINIHARNESS_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "MINIHARNESS_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(SystemExit):
        llm.config()
    monkeypatch.setenv("OPENAI_API_KEY", "k2")
    assert llm.config()["key"] == "k2"
    monkeypatch.setenv("OPENROUTER_API_KEY", "k1")
    cfg = llm.config()
    assert cfg["key"] == "k1" and cfg["base_url"] == "https://openrouter.ai/api/v1"


class FakeResponse:
    def __init__(self, status, lines=(), headers=None):
        self.status_code, self.lines, self.headers, self.text = status, lines, headers or {}, "body"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        pass

    def iter_lines(self):
        return iter(self.lines)


def fake_stream(monkeypatch, responses):
    sleeps = []
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    monkeypatch.setattr(llm.httpx, "stream", lambda *a, **k: responses.pop(0))
    return sleeps


CFG = {"key": "k", "base_url": "http://x", "model": "m", "effort": None}


def test_stream_retries_then_succeeds(monkeypatch):
    ok = FakeResponse(200, sse_lines(CHUNKS[:1]))
    sleeps = fake_stream(monkeypatch, [FakeResponse(503), FakeResponse(429, headers={"retry-after": "7"}), ok])
    events = list(llm.stream([], [], CFG))
    assert events[-1][1]["content"] == "Let me "
    assert sleeps == [1, 7]


def test_stream_gives_up_and_non_retryable(monkeypatch):
    fake_stream(monkeypatch, [FakeResponse(500) for _ in range(4)])
    with pytest.raises(llm.LLMError, match="500"):
        list(llm.stream([], [], CFG))
    sleeps = fake_stream(monkeypatch, [FakeResponse(400)])
    with pytest.raises(llm.LLMError, match="400: body"):
        list(llm.stream([], [], CFG))
    assert sleeps == []
