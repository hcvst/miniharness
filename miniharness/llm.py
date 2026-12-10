import json
import os
import sys
import time

import httpx

RETRIES = 3


class LLMError(Exception):
    def __init__(self, status, body):
        super().__init__(f"{status or 'error'}: {body}")


def config():
    env = os.environ.get
    key = env("MINIHARNESS_API_KEY") or env("OPENROUTER_API_KEY") or env("OPENAI_API_KEY")
    if not key:
        print("Set MINIHARNESS_API_KEY (or OPENROUTER_API_KEY / OPENAI_API_KEY).", file=sys.stderr)
        sys.exit(1)
    return {"key": key,
            "base_url": env("MINIHARNESS_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
            "model": env("MINIHARNESS_MODEL", "meta/muse-ember-1.1:free"),
            "effort": env("MINIHARNESS_REASONING_EFFORT")}


def parse_sse(lines):
    """Yield parsed JSON chunks from Server-Sent Event lines."""
    for line in lines:
        if not line.startswith("data:"):
            continue  # blank lines, ": keep-alive" comments, event:/id: fields
        data = line[5:].strip()
        if data == "[DONE]":
            return
        chunk = json.loads(data)
        if "error" in chunk:
            raise LLMError(None, json.dumps(chunk["error"]))
        yield chunk


def accumulate(chunks):
    """Turn chunks into ("text"|"reasoning"|"usage", value) events, ending with ("message", msg)."""
    text, calls = "", {}
    for chunk in chunks:
        if chunk.get("usage"):
            yield "usage", chunk["usage"]
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if r := delta.get("reasoning") or delta.get("reasoning_content"):
                yield "reasoning", r
            if c := delta.get("content"):
                text += c
                yield "text", c
            for tc in delta.get("tool_calls") or []:
                call = calls.setdefault(tc.get("index", 0), {
                    "id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                call["id"] = tc.get("id") or call["id"]
                fn = tc.get("function") or {}
                call["function"]["name"] += fn.get("name") or ""
                call["function"]["arguments"] += fn.get("arguments") or ""
    msg = {"role": "assistant", "content": text or (None if calls else "")}
    if calls:
        msg["tool_calls"] = [calls[i] for i in sorted(calls)]
    yield "message", msg


def stream(messages, tools, cfg):
    body = {"model": cfg["model"], "messages": messages, "tools": tools, "stream": True,
            "stream_options": {"include_usage": True}}
    if cfg["effort"]:
        body["reasoning"] = {"effort": cfg["effort"]}
    headers = {"Authorization": f"Bearer {cfg['key']}", "X-Title": "miniharness"}
    for attempt in range(RETRIES + 1):
        delay = 2 ** attempt
        try:
            with httpx.stream("POST", cfg["base_url"] + "/chat/completions", json=body, headers=headers,
                              timeout=httpx.Timeout(300, connect=10)) as r:
                if r.status_code != 200:
                    r.read()
                    if (r.status_code == 429 or r.status_code >= 500) and attempt < RETRIES:
                        try:
                            delay = float(r.headers.get("retry-after", delay))
                        except ValueError:
                            pass
                        time.sleep(delay)
                        continue
                    raise LLMError(r.status_code, r.text)
                yield from accumulate(parse_sse(r.iter_lines()))
                return
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            if attempt == RETRIES:
                raise LLMError(None, f"connection failed: {e}")
            time.sleep(delay)
        except httpx.HTTPError as e:
            raise LLMError(None, f"{type(e).__name__}: {e}")
