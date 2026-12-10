import pytest

from miniharness import session


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "ROOT", tmp_path / ".miniharness")
    return tmp_path / ".miniharness"


def test_roundtrip_and_gitignore(root):
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello ünïcode"}]
    for m in msgs:
        session.append("20260101-000000", m)
    assert session.load() == ("20260101-000000", msgs)
    assert (root / ".gitignore").read_text() == "*\n"


def test_latest_and_unknown():
    session.append("20260101-000000", {"role": "user", "content": "old"})
    session.append("20260102-000000", {"role": "user", "content": "new"})
    assert session.load()[0] == "20260102-000000"
    assert session.load("20260101-000000")[1][0]["content"] == "old"
    with pytest.raises(SystemExit, match="Available: 20260101-000000, 20260102-000000"):
        session.load("nope")


def test_no_sessions():
    with pytest.raises(SystemExit, match="No sessions"):
        session.load()


def test_repair():
    call = lambda i: {"id": i, "type": "function", "function": {"name": "bash", "arguments": "{}"}}
    msgs = [{"role": "user", "content": "go"},
            {"role": "assistant", "content": None, "tool_calls": [call("a"), call("b"), call("c")]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"}]
    assert session.repair(msgs) == [
        {"role": "tool", "tool_call_id": "b", "content": "Interrupted by user."},
        {"role": "tool", "tool_call_id": "c", "content": "Interrupted by user."}]
    assert session.repair(msgs[:1]) == []
    assert session.repair([{"role": "assistant", "content": "done"}]) == []


def test_recap():
    r = session.recap([{"role": "user", "content": "fix it"}, {"role": "assistant", "content": "fixed"}])
    assert "2 messages" in r and "fix it" in r and "fixed" in r
