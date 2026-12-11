# miniharness — Spec (v1)

Derived from [intent.md](intent.md). Where this spec decides something the intent leaves open, the decision is marked **(decided)**.

## 1. Overview

`miniharness` is a terminal REPL coding agent in Python. The user types a message; the model answers with streamed text and/or tool calls (`read`, `write`, `edit`, `bash`); the harness runs the tools (asking permission for anything that changes the system), feeds the results back, and loops until the model replies without tool calls.

Budget: the core (everything under `miniharness/`) stays **under ~500 lines** of Python.

## 2. Package layout

```
pyproject.toml          # uv-managed, console script: miniharness = "miniharness.cli:main"
devenv.nix / devenv.yaml# Python 3.12+, uv
miniharness/
  __init__.py
  __main__.py           # python -m miniharness -> cli.main()
  cli.py                # arg parsing, REPL, slash commands, Ctrl-C/Ctrl-D handling
  llm.py                # streaming Chat Completions client (httpx + SSE), retries
  agent.py              # agent loop, tool-call dispatch, permission prompts
  tools.py              # tool functions + JSON schemas + registry, truncation, path checks
  session.py            # JSONL transcript save/load/resume
  ui.py                 # tiny output helpers (colors, dim text, tool-call display)
tests/                  # pytest unit tests (no network)
```

Plain functions and dicts throughout; no classes unless one clearly removes code.

## 3. Configuration (decided)

All settings use one vendor-neutral prefix. OpenRouter is OpenAI Chat Completions–compatible, so any compatible endpoint works by changing the base URL.

| Env var | Default | Notes |
|---|---|---|
| `MINIHARNESS_API_KEY` | — | Falls back to `OPENROUTER_API_KEY`, then `OPENAI_API_KEY`. Missing key → error message and exit 1. |
| `MINIHARNESS_BASE_URL` | `https://openrouter.ai/api/v1` | `/chat/completions` is appended. |
| `MINIHARNESS_MODEL` | `meta/muse-ember-1.1:free` | Cheap agent-oriented model (Meta, Dec 2026). **(decided)** OpenRouter lists only `meta/muse-ember-1.1:free` and the unpinned `meta/muse-ember` (checked 2026-12-10); the free variant is pinned to 1.1 and costs nothing, but may be rate-limited. |
| `MINIHARNESS_REASONING_EFFORT` | unset | If set (`low`/`medium`/`high`/…), sent as `"reasoning": {"effort": ...}` (OpenRouter style). |

Note: this deviates from intent.md, which names `OPENROUTER_API_KEY`; that name still works via the fallback.

Internal constants (in code, not configurable): max agent iterations per turn **25**, tool-output cap **30,000 chars**, bash default timeout **120 s** (max 600 s), HTTP retries **3**.

## 4. CLI

```
miniharness                 # new session in the current directory
miniharness --resume        # resume the latest session of this project
miniharness --resume <id>   # resume a specific session
python -m miniharness ...   # same
```

- Uses `argparse`. `--resume` takes an optional id (`nargs="?"`).
- Startup banner: one line with model, cwd and session id.
- Prompt: `> ` via `input()`; `import readline` for line editing and in-session history. Single-line input in v1.
- REPL commands: `/exit` quits. Unknown `/commands` print a short help line and are not sent to the model.
- **Ctrl-D** at the prompt quits. **Ctrl-C** at the prompt clears the line (does not quit). Ctrl-C during a turn interrupts it (§7).

## 5. LLM client (`llm.py`)

- `POST {base_url}/chat/completions` with `httpx`, `stream: true`, `stream_options: {"include_usage": true}`, `model`, `messages`, `tools`, and optional `reasoning`.
- Headers: `Authorization: Bearer <key>`; plus `X-Title: miniharness` (harmless for non-OpenRouter endpoints).
- SSE parsing: read lines; ignore blank lines and `:` comment lines (OpenRouter sends keep-alive comments); parse `data: {json}`; stop at `data: [DONE]`. A chunk containing `error` raises.
- Yields events to the caller: text deltas, reasoning deltas, tool-call deltas, usage, finish.
- Tool-call accumulation: deltas are keyed by `index`; the first delta carries `id` and `function.name`, later ones append to `function.arguments`. After the stream ends, the result is a complete assistant message `{role, content, tool_calls}`.
- Retries: on connect errors, HTTP 429 and 5xx, retry up to 3 times with exponential backoff (1 s, 2 s, 4 s; honor `Retry-After` if present) — only before any content has been streamed. Other HTTP errors: print status and body, end the turn.

## 6. Agent loop (`agent.py`)

```
append user message
for step in range(MAX_STEPS):
    stream assistant reply → print text live, collect tool calls
    append assistant message (save)
    if no tool_calls: break
    for each tool call, in order:
        parse JSON arguments (invalid → error result)
        unknown tool → error result
        check permission (§8) → run tool or "denied" result
        append {"role":"tool","tool_call_id":id,"content":result} (save)
else:
    print "stopped: reached 25 steps" — the user can type "continue"
```

- System prompt (regenerated each run, **not** stored in the transcript): short role description, cwd, OS, today's date, tool usage tips (read before edit, prefer `edit` over `write` for changes, use `bash` for search with `grep`/`find`/`rg`).
- Reasoning deltas, if the provider sends them, are printed dimmed and not stored.
- After each model call, print a dim usage line: `tokens in/out` (and `cost` if the provider reports it).
- Every `tool_call` id must get exactly one `tool` message before the next model call — the API rejects the conversation otherwise. All error paths (invalid args, denial, interrupt, exception) produce a result string.

## 7. Interrupts (Ctrl-C during a turn) (decided)

`KeyboardInterrupt` is caught in the turn loop; the conversation is left valid:

- **While streaming:** close the stream. If any text was received, append it as the assistant message (with ` [interrupted]` appended); discard partial tool calls.
- **During a permission prompt or tool execution:** the current and all remaining tool calls of that assistant message get the result `Interrupted by user.`; a running `bash` process group is killed.
- Then return to the `> ` prompt. The model is not called again.

## 8. Permissions (decided)

- `read`: auto.
- `write`, `edit`, `bash`: prompt before running. The prompt shows what will happen:
  - `write`: path, whether it creates or overwrites, and the content (first 20 lines + "… N more lines").
  - `edit`: path and a unified diff (`difflib`) of the change.
  - `bash`: the full command and timeout.
- Prompt: `Allow? [y]es / [n]o / [a]lways: `. Empty input or anything else = **no**.
- **always** adds the tool name to a session-scoped set; later calls to that tool run without asking. For `bash` this approves *every* later command — accepted trade-off. Not persisted: a resumed session starts with an empty set.
- Denial result sent to the model: `User denied this tool call.`

## 9. Tools (`tools.py`)

Each tool is a plain function returning a string, registered in a dict `{name: (fn, json_schema, needs_permission)}`. Exceptions inside a tool are caught and returned as `Error: <message>`.

### Path confinement (decided)
`read`, `write` and `edit` resolve the path (`Path(cwd, p).resolve()`, following symlinks) and refuse anything outside the cwd: `Error: path is outside the working directory`. `bash` is not confined (it runs only with permission).

### `read(path, offset=1, limit=2000)`
- Returns lines with 1-based line numbers (`{n:>6}\t{line}`), starting at `offset`, up to `limit` lines. Appends `… (file has N lines)` if more remain.
- Decodes UTF-8 with `errors="replace"`. Directories → error suggesting `bash ls`.

### `write(path, content)`
- Creates parent directories; overwrites existing files. Returns `Wrote N lines to <path>`.

### `edit(path, old_string, new_string)`
- `old_string` must occur exactly once in the file. 0 occurrences → error ("not found"); >1 → error with the count ("make it unique by adding context"). Returns `Edited <path>`.

### `bash(command, timeout=120)`
- `subprocess.run(["bash", "-c", command], cwd=cwd, stdin=DEVNULL, capture_output=True, text=True, timeout=min(timeout, 600), start_new_session=True)`.
- Result: `exit code: N\n--- stdout ---\n...\n--- stderr ---\n...` (empty sections omitted).
- Timeout → kill the process group, return partial output plus `Timed out after N s`.

### Truncation
Any tool result over 30,000 chars is cut to the first 15,000 + `\n… [truncated N chars] …\n` + the last 15,000.

### Display
Each call is shown as `⏺ tool(short args)` (e.g. `⏺ bash(pytest -q)`, `⏺ read(src/app.py:1-200)`), followed by the first ~10 lines of the result, dimmed, with `… (N more lines)`.

## 10. Sessions (`session.py`) (decided)

- Location: `./.miniharness/sessions/<id>.jsonl` under the cwd. On first use, the harness creates `./.miniharness/.gitignore` containing `*` so transcripts never get committed.
- Session id: local timestamp `YYYYMMDD-HHMMSS` — sortable, so "latest" = max filename.
- Format: one chat message (the exact dict sent to the API) per line. Messages are appended and flushed as soon as they are final, so a crash loses at most the in-flight message. The system prompt is not stored.
- `--resume`: loads the latest (or given) session and keeps appending to the same file. Unknown id → error listing available ids. No sessions → error.
- Repair on load: if the last assistant message has tool calls without matching tool results (crash mid-turn), synthesize `Interrupted by user.` results for the missing ones.
- On resume, print a short recap: number of messages and the last user message and assistant reply (truncated).

## 11. Output

- Plain text with minimal ANSI: dim for reasoning, tool results and usage; bold/color for tool-call headers and prompts. Disabled when stdout is not a TTY or `NO_COLOR` is set.
- Assistant text is written with `print(..., end="", flush=True)` per delta.

## 12. Tooling

- `pyproject.toml` (uv): `requires-python >= 3.12`, dependency `httpx`; dev dependency `pytest`; console script `miniharness`.
- `devenv.nix`: Python 3.12 and `uv`.
- Tests (no network): SSE parsing and tool-call delta accumulation (from recorded chunks), each tool including path confinement, `edit` uniqueness, truncation, bash timeout, session save/load/repair.

## 13. Known limitations (v1)

- Reasoning content/`reasoning_details` is not sent back to the model; some providers work better when it is.
- No context-window management: very long sessions eventually fail with a context-length error (shown to the user).
- Single-line input only.
- Not in v1 (per intent): compaction, MCP, subagents, sandboxing, grep/glob/web tools, TUI, provider SDKs.

## 14. Acceptance criteria

From intent.md, made checkable:

1. In a small repo with failing tests, `miniharness` + "fix the failing test" → the model reads code, proposes an edit (prompted), runs the tests via bash (prompted), reports the result.
2. `write`, `edit` and `bash` each prompt; answering `a` suppresses further prompts for that tool only, for the rest of the session.
3. Assistant text appears incrementally while streaming.
4. `/exit`, then `miniharness --resume` → the recap shows the previous conversation, and the model can refer to it.
5. Ctrl-C mid-stream and mid-tool returns to the prompt, and the next message works (no API error about missing tool results).
6. `read ../outside.txt` and `write /tmp/x` are refused.
7. Core line count (`miniharness/*.py`) ≤ ~500.
