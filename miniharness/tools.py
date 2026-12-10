import difflib
import os
import signal
import subprocess
from pathlib import Path

CWD = Path.cwd()
MAX_OUTPUT = 30_000


class ToolError(Exception):
    pass


def _confine(p):
    path = Path(CWD, p).resolve()
    if not path.is_relative_to(CWD.resolve()):
        raise ToolError("path is outside the working directory")
    return path


def read(path, offset=1, limit=2000):
    p = _confine(path)
    if p.is_dir():
        raise ToolError(f"{path} is a directory; use bash `ls` to list it")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(offset, 1) - 1
    chunk = lines[start:start + limit]
    out = "\n".join(f"{start + i + 1:>6}\t{line}" for i, line in enumerate(chunk))
    if start + limit < len(lines):
        out += f"\n… (file has {len(lines)} lines)"
    return out


def write(path, content):
    p = _confine(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Wrote {len(content.splitlines())} lines to {path}"


def _replace(path, old_string, new_string):
    p = _confine(path)
    text = p.read_text(encoding="utf-8")
    count = text.count(old_string) if old_string else 0
    if count == 0:
        raise ToolError(f"old_string not found in {path}")
    if count > 1:
        raise ToolError(f"old_string occurs {count} times in {path}; make it unique by adding context")
    return p, text, text.replace(old_string, new_string, 1)


def edit(path, old_string, new_string):
    p, _, new = _replace(path, old_string, new_string)
    p.write_text(new, encoding="utf-8")
    return f"Edited {path}"


def bash(command, timeout=120):
    timeout = min(timeout, 600)
    proc = subprocess.Popen(["bash", "-c", command], cwd=CWD, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    note = ""
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
        note = f"\nTimed out after {timeout} s"
    except KeyboardInterrupt:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    result = f"exit code: {proc.returncode}"
    if out:
        result += f"\n--- stdout ---\n{out.rstrip()}"
    if err:
        result += f"\n--- stderr ---\n{err.rstrip()}"
    return result + note


def truncate(s, limit=MAX_OUTPUT):
    if len(s) <= limit:
        return s
    half = limit // 2
    return f"{s[:half]}\n… [truncated {len(s) - limit} chars] …\n{s[-half:]}"


def _schema(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


S, I = {"type": "string"}, {"type": "integer"}
TOOLS = {
    "read": (read, _schema("read", "Read a text file. Returns numbered lines.",
                           {"path": S, "offset": I | {"description": "1-based start line"},
                            "limit": I | {"description": "max lines (default 2000)"}}, ["path"]), False),
    "write": (write, _schema("write", "Create or overwrite a file with the given content.",
                             {"path": S, "content": S}, ["path", "content"]), True),
    "edit": (edit, _schema("edit", "Replace old_string with new_string in a file. old_string must "
                           "occur exactly once; include surrounding context to make it unique.",
                           {"path": S, "old_string": S, "new_string": S},
                           ["path", "old_string", "new_string"]), True),
    "bash": (bash, _schema("bash", "Run a bash command in the working directory. Returns exit code, "
                           "stdout and stderr.", {"command": S, "timeout": I | {
                               "description": "seconds (default 120, max 600)"}}, ["command"]), True),
}
SCHEMAS = [schema for _, schema, _ in TOOLS.values()]


def run_tool(name, args):
    if name not in TOOLS:
        return f"Error: unknown tool {name!r}"
    try:
        return truncate(TOOLS[name][0](**args))
    except KeyboardInterrupt:
        raise
    except Exception as e:
        return truncate(f"Error: {e}")


def preview(name, args):
    if name == "bash":
        return f"$ {args.get('command')}\n(timeout {min(args.get('timeout', 120), 600)} s)"
    try:
        if name == "write":
            exists = _confine(args["path"]).exists()
            lines = str(args.get("content", "")).splitlines()
            body = "\n".join(lines[:20]) + (f"\n… {len(lines) - 20} more lines" if len(lines) > 20 else "")
            return f"{'Overwrite' if exists else 'Create'} {args['path']}:\n{body}"
        if name == "edit":
            _, old, new = _replace(args["path"], args["old_string"], args["new_string"])
            return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                args["path"], args["path"]))
    except Exception as e:
        return f"{name} {args.get('path')} (preview failed: {e})"
    return str(args)
