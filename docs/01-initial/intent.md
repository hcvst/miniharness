# miniharness — Intent

## What

A small, readable Python coding agent that runs in the terminal. The user chats with an LLM in a REPL; the model can read and change files in the current working directory and run shell commands to get coding tasks done.

## Why

- Understand and own every line of an agent harness: the loop, tool calls, streaming, persistence and permissions.
- Keep it small enough to read in one sitting and easy to hack on.

## Principles

- **Tiny codebase.** Aim for a few hundred lines. Prefer plain functions and dicts over frameworks and class hierarchies.
- **Minimal dependencies.** Use the stdlib where it's reasonable. Add a dependency only when it removes real complexity (e.g. an HTTP client with streaming).
- **Transparent.** Show the user what the model is doing: tool calls, their arguments and their results.
- **Safe by default.** Nothing that changes the system runs without the user's consent.

## Scope (v1)

### Interface
- Interactive CLI REPL started from a project directory (`miniharness` or `python -m miniharness`).
- Ctrl-C interrupts the current model turn. Ctrl-D (or `/exit`) quits.

### LLM provider
- Speaks the OpenAI-compatible Chat Completions API, targeting **OpenRouter**.
- Configured via vendor-neutral environment variables: `MINIHARNESS_API_KEY` (falling back to `OPENROUTER_API_KEY` / `OPENAI_API_KEY`), plus optional `MINIHARNESS_MODEL`, `MINIHARNESS_BASE_URL` and `MINIHARNESS_REASONING_EFFORT`, so any OpenAI-compatible endpoint works.
- Default model: a cheap but capable agent model (`meta/muse-ember-1.1:free` on OpenRouter); good enough to exercise the harness without hiding its bugs.

### Agent loop
- Send the conversation and tool schemas to the model. If it returns tool calls, run them (subject to permissions), add the results to the conversation and call the model again. Repeat until the model replies with no tool calls.
- A guard caps the number of iterations per user turn.

### Streaming
- Stream assistant text to the terminal token by token.
- Build up streamed tool-call deltas into complete calls before running them.

### Tools
| Tool    | Purpose                                                         | Permission |
|---------|-----------------------------------------------------------------|------------|
| `read`  | Read a file (with optional line range)                          | auto       |
| `write` | Create or overwrite a file                                      | ask        |
| `edit`  | Replace an exact, unique string in a file                       | ask        |
| `bash`  | Run a shell command with a timeout and capture stdout/stderr/exit code | ask |

- Tools are plain Python functions registered with a JSON schema.
- Large outputs are truncated before they go back to the model.

### Permissions
- Read-only tools run automatically.
- Tools that change things (`write`, `edit`, `bash`) prompt: **y**es / **n**o / **a**lways (for this tool, for the rest of the session).
- A denial is sent back to the model as the tool result, so it can change course.
- File tools (`read`, `write`, `edit`) refuse paths outside the current working directory.

### Session persistence
- Each session is saved as a JSONL transcript (one message per line) under `./.miniharness/sessions/` in the project.
- The user can resume the latest session or a named one (e.g. `--resume [id]`).

## Non-goals (v1)

- Context compaction or summarization.
- MCP (Model Context Protocol) support.
- Subagents or multi-agent orchestration.
- Sandboxing (containers or OS-level isolation). Safety relies on permission prompts.
- Dedicated search tools (grep/glob) or web fetch. The model can use `bash` for these.
- A TUI or rich UI beyond plain terminal output.
- Provider-specific SDKs or multi-provider abstractions beyond the OpenAI-compatible API.

## Tooling

- Dev environment: **devenv/nix**, with Python 3.12+ and `uv` inside it.
- Packaging: a `uv`-managed `pyproject.toml` with a console-script entry point.
- Likely dependency: `httpx`, for streaming HTTP (SSE). Everything else comes from the stdlib.

## Done when

- `miniharness` starts a REPL in a repo and can complete a small coding task end to end: read the code, edit a file, run the tests, report back.
- Write, edit and bash actions all prompt for approval, and "always" sticks for the session.
- Assistant output streams live.
- Quitting and running with `--resume` restores the conversation.
- The core stays small and readable.
