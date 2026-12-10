import json

import pytest

from miniharness import agent, llm, session, tools


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "ROOT", tmp_path / ".miniharness")
    monkeypatch.setattr(tools, "CWD", tmp_path)
    return {"sid": "test", "messages": [], "always": set(), "cfg": {}}


def call(i, name, **args):
    return {"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def script(monkeypatch, replies):
    """Fake llm.stream: each model call yields the next scripted list of events."""
    seen = []

    def fake_stream(messages, schemas, cfg):
        seen.append(messages)
        yield from replies.pop(0)

    monkeypatch.setattr(llm, "stream", fake_stream)
    return seen


def reply(text="", calls=None):
    msg = {"role": "assistant", "content": text or None}
    if calls:
        msg["tool_calls"] = calls
    return [("text", text)] * bool(text) + [("message", msg)]


def answers(monkeypatch, *values):
    values = list(values)
    monkeypatch.setattr("builtins.input", lambda prompt="": values.pop(0))


def assert_all_answered(messages):
    for i, m in enumerate(messages):
        for c in m.get("tool_calls") or []:
            assert sum(r.get("tool_call_id") == c["id"] for r in messages[i + 1:]) == 1


def test_tool_loop_read_auto_and_denial(state, monkeypatch, tmp_path):
    (tmp_path / "a.txt").write_text("hello\n")
    seen = script(monkeypatch, [
        reply("Reading.", [call("1", "read", path="a.txt"), call("2", "bash", command="echo hi")]),
        reply("Done."),
    ])
    answers(monkeypatch, "n")
    agent.run_turn(state, "go")
    tool_msgs = [m for m in state["messages"] if m["role"] == "tool"]
    assert "hello" in tool_msgs[0]["content"]
    assert tool_msgs[1]["content"] == agent.DENIED
    assert state["messages"][-1]["content"] == "Done."
    assert seen[1][0]["role"] == "system" and len(seen) == 2
    assert session.load("test")[1] == state["messages"]
    assert_all_answered(state["messages"])


def test_always_sticks_per_tool(state, monkeypatch, tmp_path):
    script(monkeypatch, [
        reply(calls=[call("1", "bash", command="echo 1")]),
        reply(calls=[call("2", "bash", command="echo 2"), call("3", "write", path="f", content="x")]),
        reply("ok"),
    ])
    answers(monkeypatch, "a", "y")  # always for bash; write still asks once
    agent.run_turn(state, "go")
    assert state["always"] == {"bash"}
    assert (tmp_path / "f").read_text() == "x"
    assert "exit code: 0" in state["messages"][-3]["content"]


def test_bad_json_and_unknown_tool(state, monkeypatch):
    bad = {"id": "1", "type": "function", "function": {"name": "read", "arguments": "{nope"}}
    script(monkeypatch, [reply(calls=[bad, call("2", "fly")]), reply("sorry")])
    agent.run_turn(state, "go")
    results = [m["content"] for m in state["messages"] if m["role"] == "tool"]
    assert results[0].startswith("Error: invalid JSON") and results[1].startswith("Error: unknown tool")
    assert_all_answered(state["messages"])


def test_interrupt_during_tools(state, monkeypatch):
    script(monkeypatch, [reply(calls=[call("1", "read", path="x"), call("2", "bash", command="sleep 9"),
                                      call("3", "bash", command="ls")])])

    def boom(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", boom)
    agent.run_turn(state, "go")  # must not call the model again (script has one reply)
    results = [m["content"] for m in state["messages"] if m["role"] == "tool"]
    assert results[1:] == [session.INTERRUPTED] * 2
    assert_all_answered(state["messages"])


def test_interrupt_while_streaming(state, monkeypatch):
    def fake_stream(*a):
        yield "text", "partial"
        raise KeyboardInterrupt

    monkeypatch.setattr(llm, "stream", fake_stream)
    agent.run_turn(state, "go")
    assert state["messages"][-1] == {"role": "assistant", "content": "partial [interrupted]"}


def test_step_cap(state, monkeypatch, capsys):
    monkeypatch.setattr(agent, "MAX_STEPS", 2)
    script(monkeypatch, [reply(calls=[call(str(i), "read", path="x")]) for i in range(2)])
    agent.run_turn(state, "go")
    assert "reached 2 steps" in capsys.readouterr().out
    assert_all_answered(state["messages"])
