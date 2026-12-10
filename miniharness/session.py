import json
from datetime import datetime
from pathlib import Path

ROOT = Path(".miniharness")
INTERRUPTED = "Interrupted by user."


def _dir():
    d = ROOT / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    gi = ROOT / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n")
    return d


def new_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def append(sid, msg):
    with open(_dir() / f"{sid}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        f.flush()


def list_ids():
    d = ROOT / "sessions"
    return sorted(p.stem for p in d.glob("*.jsonl")) if d.is_dir() else []


def load(sid=None):
    ids = list_ids()
    if not ids:
        raise SystemExit("No sessions to resume in this directory.")
    if not sid:
        sid = ids[-1]
    elif sid not in ids:
        raise SystemExit(f"Unknown session {sid!r}. Available: {', '.join(ids)}")
    lines = (_dir() / f"{sid}.jsonl").read_text(encoding="utf-8").splitlines()
    return sid, [json.loads(line) for line in lines if line.strip()]


def repair(messages):
    """Tool results for calls of the last assistant message that never got one (crash mid-turn)."""
    for i in range(len(messages) - 1, -1, -1):
        if messages[i]["role"] == "assistant":
            answered = {m.get("tool_call_id") for m in messages[i + 1:]}
            return [{"role": "tool", "tool_call_id": c["id"], "content": INTERRUPTED}
                    for c in messages[i].get("tool_calls") or [] if c["id"] not in answered]
    return []


def _clip(s, n=200):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def recap(messages):
    user = next((m for m in reversed(messages) if m["role"] == "user"), None)
    reply = next((m for m in reversed(messages) if m["role"] == "assistant" and m.get("content")), None)
    out = [f"Resumed {len(messages)} messages."]
    if user:
        out.append(f"last user: {_clip(user['content'])}")
    if reply:
        out.append(f"last reply: {_clip(reply['content'])}")
    return "\n".join(out)
