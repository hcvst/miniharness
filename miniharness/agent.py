import json
import os
import platform
from datetime import date

from . import llm, session, tools, ui

MAX_STEPS = 25
DENIED = "User denied this tool call."


def system_prompt():
    return f"""You are miniharness, a coding agent working in the user's terminal.
Help with software tasks in the working directory by reading files, editing them and running commands.

Working directory: {os.getcwd()}
OS: {platform.system()} {platform.release()}
Today: {date.today().isoformat()}

Tools:
- read: read files (with line numbers). Always read a file before editing it.
- edit: change a file by replacing a unique exact string. Prefer it over write for changes.
- write: create new files or fully rewrite small ones.
- bash: run commands, e.g. tests, git, and searching with grep, find or rg.
write, edit and bash need the user's approval; if denied, change course or ask.
Be concise. When done, briefly report what you did and the result."""


def save(state, msg):
    state["messages"].append(msg)
    session.append(state["sid"], msg)


def run_turn(state, text):
    save(state, {"role": "user", "content": text})
    for _ in range(MAX_STEPS):
        msg = model_step(state)
        if not msg or not msg.get("tool_calls") or not run_calls(state, msg["tool_calls"]):
            return
    print(ui.dim(f"stopped: reached {MAX_STEPS} steps (type 'continue' to go on)"))


def model_step(state):
    """Stream one assistant reply; return it, or None if interrupted or failed."""
    messages = [{"role": "system", "content": system_prompt()}] + state["messages"]
    text, last, usage, msg = "", None, None, None
    events = llm.stream(messages, tools.SCHEMAS, state["cfg"])
    try:
        for kind, value in events:
            if kind in ("text", "reasoning"):
                if last and last != kind:
                    print()
                print(value if kind == "text" else ui.dim(value), end="", flush=True)
                last = kind
                text += value if kind == "text" else ""
            elif kind == "usage":
                usage = value
            else:
                msg = value
    except KeyboardInterrupt:
        print("\n" + ui.dim("[interrupted]"))
        if text:
            save(state, {"role": "assistant", "content": text + " [interrupted]"})
        return None
    except llm.LLMError as e:
        print("\n" + ui.color(f"API error {e}", "31"))
        return None
    finally:
        events.close()
    if last:
        print()
    if usage:
        cost = f" · cost ${usage['cost']:.4f}" if usage.get("cost") is not None else ""
        print(ui.dim(f"tokens in {usage.get('prompt_tokens')} / out {usage.get('completion_tokens')}{cost}"))
    save(state, msg)
    return msg


def run_calls(state, calls):
    """Run tool calls in order. On Ctrl-C, answer the rest with 'Interrupted by user.'"""
    try:
        for call in calls:
            save(state, {"role": "tool", "tool_call_id": call["id"], "content": run_call(state, call)})
        return True
    except KeyboardInterrupt:
        print("\n" + ui.dim("[interrupted]"))
        for msg in session.repair(state["messages"]):
            save(state, msg)
        return False


def run_call(state, call):
    name = call["function"]["name"]
    try:
        args = json.loads(call["function"]["arguments"] or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be a JSON object")
    except ValueError as e:
        result = f"Error: invalid JSON arguments: {e}"
        ui.show_tool_call(name, {})
        ui.show_result(result)
        return result
    ui.show_tool_call(name, args)
    if name in tools.TOOLS and tools.TOOLS[name][2] and not allowed(state, name, args):
        result = DENIED
    else:
        result = tools.run_tool(name, args)
    ui.show_result(result)
    return result


def allowed(state, name, args):
    if name in state["always"]:
        return True
    print(tools.preview(name, args))
    try:
        answer = input(ui.prompt("Allow? [y]es / [n]o / [a]lways: ")).strip().lower()
    except EOFError:
        return False
    if answer in ("a", "always"):
        state["always"].add(name)
    return answer in ("y", "yes", "a", "always")
