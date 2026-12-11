# miniharness v1 — Implementation plan

From [intent.md](intent.md) and [spec.md](spec.md) (commit 29eeed3). The spec is the source of truth for behaviour; this plan fixes file layout, interfaces, order of work, risks and proof.

## Context
Greenfield repo (only intent.md / spec.md). Goal: a ~500-line Python terminal coding agent — streaming OpenAI-compatible client (OpenRouter default), agent loop with `read`/`write`/`edit`/`bash`, y/n/always permissions, Ctrl-C interrupts, JSONL sessions with `--resume`. Built bottom-up so each layer is unit-tested before the next depends on it.

**Process (per the AI-native SDLC playbook):** the first commit of the build adds this plan as `plan.md` next to intent.md/spec.md (originally at the repo root; since moved to `docs/01-initial/`). If implementation departs from the plan, `plan.md` is updated in the same commit as the code.

## Files that change
| File | Purpose | ~Lines |
|---|---|---|
| `plan.md` | this plan, committed | — |
| `pyproject.toml`, `devenv.nix`, `devenv.yaml`, `.gitignore` | uv package (hatchling, `httpx`, dev `pytest`, script `miniharness`), Python 3.12 + uv | — |
| `miniharness/__init__.py`, `__main__.py` | package, `python -m miniharness` | 3 |
| `miniharness/ui.py` | ANSI helpers (off if not TTY / `NO_COLOR`), `⏺ tool(short)` header, 10-line dimmed result | 30 |
| `miniharness/tools.py` | tools, schemas, registry, confinement, truncation, permission previews | 130 |
| `miniharness/session.py` | JSONL append/load/list, repair, recap, `.miniharness/.gitignore` | 50 |
| `miniharness/llm.py` | config, SSE parsing, delta accumulation, streaming + retries | 90 |
| `miniharness/agent.py` | system prompt, turn loop, permissions, interrupts, usage line | 110 |
| `miniharness/cli.py` | argparse, banner, recap, REPL, `/exit`, Ctrl-C/Ctrl-D | 60 |
| `tests/test_{llm,tools,session,agent}.py` | unit tests, no network | — |

## Order of work
1. **Commit `plan.md`** (this file) on a feature branch.
2. **Scaffolding**: pyproject, devenv, package stubs; `uv sync` works.
3. **`ui.py`**: `dim/bold/color`, `show_tool_call(name, args)` (bash → command line 1; read → `path:offset-end`; write/edit → path), `show_result(text)`.
4. **`tools.py`** + `test_tools.py`:
   - `CWD = Path.cwd()`; `_confine(p)` → `Path(CWD, p).resolve()` must be `is_relative_to(CWD.resolve())`.
   - `read`/`write`/`edit` per spec §9.
   - `bash` via `Popen(["bash","-c",cmd], start_new_session=True, stdin=DEVNULL)` + `communicate(timeout)`; on `TimeoutExpired` or `KeyboardInterrupt` → `os.killpg(SIGKILL)`, collect partial output (re-raise KeyboardInterrupt).
   - `truncate` (30k → 15k + marker + 15k); `TOOLS = {name: (fn, schema, needs_permission)}`, `SCHEMAS`.
   - `run_tool(name, args)`: unknown tool / bad args / exception → `Error: ...`, always truncated.
   - `preview(name, args)`: write (create/overwrite + first 20 lines), edit (`difflib` unified diff), bash (command + timeout).
5. **`session.py`** + `test_session.py`: `new_id()` (`%Y%m%d-%H%M%S`), `append(sid, msg)` (flush per line), `list_ids()`, `load(sid|None)` (errors → `SystemExit` with available ids), `repair(messages)` → synthesized `Interrupted by user.` tool msgs, `recap(messages)`.
6. **`llm.py`** + `test_llm.py`:
   - `config()` per spec §3 (key fallback chain, missing → exit 1).
   - `parse_sse(lines)` (pure): skip blanks/`:` comments, stop at `[DONE]`, raise on `error`.
   - `accumulate(chunks)` (pure): yields `("text"|"reasoning"|"usage", …)` then `("message", {role, content, tool_calls?})`; tool-call deltas merged by `index`.
   - `stream(messages, tools, cfg)`: `httpx.stream`, `Timeout(connect=10, read=300)`, retry ×3 (1/2/4 s, honour `Retry-After`) on connect error/429/5xx before first byte; other status → `LLMError(status, body)`.
7. **`agent.py`** + `test_agent.py`: `system_prompt()`; `run_turn(state, text)` with `state = {sid, messages, always, cfg}`; loop ≤25 steps per spec §6; live text, dimmed reasoning and usage line; `ask_permission` (`y`/`a`, else no; `a` adds tool to `always`); invalid JSON args → error result; interrupts per spec §7 (partial text + ` [interrupted]`, or `Interrupted by user.` for current + remaining calls); `LLMError` → print and return to prompt.
8. **`cli.py`**: `--resume` (`nargs="?"`, `const=""` = latest), load + repair or new session, banner, recap, `import readline`, REPL with `/exit`, unknown `/cmd` help, Ctrl-D quits, Ctrl-C at prompt clears line.
9. **Manual end-to-end run** (Proof §3–6), then README-free wrap-up; line-count check.

Commits: one per step (2–8), each with its tests green.

## Risks
- **Orphaned tool_call ids** (highest risk) — any path that skips a `tool` result makes the next API call fail. Mitigation: invalid args, unknown tools and denials all return a result string; on Ctrl-C `agent.run_calls` reuses `session.repair(messages)` (the same function that fixes crashed transcripts on resume) to answer every still-unanswered call, so there is one source of truth; `test_agent.py` asserts every id is answered in denial, bad-JSON, unknown-tool, interrupt and step-cap cases.
- **Ctrl-C inside `httpx` streaming / `input()`** — KeyboardInterrupt can land anywhere; the stream must be closed (context manager) and state stay consistent. Mitigation: catch only at the two phase boundaries in `run_turn`; save messages only when final.
- **Killing bash on Ctrl-C** — the terminal's SIGINT also reaches the child unless it is in its own session; `start_new_session=True` + explicit `killpg` handles both.
- **Provider quirks** — OpenRouter keep-alive comments, `usage` in a final chunk with empty `choices`, tool-call deltas without `index` on some providers (fallback: index 0). Default model slug: `meta/muse-ember-1.1` did not exist on OpenRouter (checked 2026-12-10); the default is now `meta/muse-ember-1.1:free`, decided by the user.
- **Line budget** — `agent.py` is the likeliest to overflow; keep display logic in `ui.py`, previews in `tools.py`.
- **Not done (alternatives rejected):** classes/dataclasses for messages, `rich`/`prompt_toolkit`, the OpenAI SDK, async — all against the intent's minimalism.

## Proof
1. `uv run pytest -q` green:
   - `test_llm`: SSE comments/[DONE]/error chunk; multi-index tool-call delta accumulation; usage-only final chunk.
   - `test_tools`: read numbering/offset/limit/"file has N lines", dir error; write creates parents; edit 0/1/>1; confinement of `../outside.txt`, `/tmp/x`, symlink escape; truncation; bash exit/stdout/stderr; bash timeout (`sleep 5`, timeout=1).
   - `test_session`: roundtrip, latest selection, unknown id error, repair.
   - `test_agent` (fake `llm.stream`, patched `input`): tool loop, denial text, `always` sticks per tool only, every tool_call id answered.
2. `wc -l miniharness/*.py` ≤ ~500 (acceptance 7).
3. Scratch repo with a failing pytest: `uv run miniharness` → "fix the failing test" → read auto, edit + bash prompt, `a` silences later bash prompts only, text streams live (acceptance 1–3).
4. Ctrl-C mid-stream and during `bash sleep 30` → back at prompt; next message works (acceptance 5).
5. `/exit`, `uv run miniharness --resume` → recap shown, model recalls context (acceptance 4).
6. Ask model to read `../outside.txt` / write `/tmp/x` → refused (acceptance 6).
