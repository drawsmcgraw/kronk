"""Thin OpenAI-compatible client for LiteLLM."""
import json
import logging
import os
import uuid
from typing import AsyncIterator

import httpx

import model_lock
import telemetry

logger = logging.getLogger(__name__)

LLM_SERVICE_URL = os.getenv("LLM_SERVICE_URL", "http://localhost:8002")


async def stream(
    messages: list[dict],
    model: str,
    tools: list[dict] | None = None,
    max_tokens: int | None = None,
    tool_choice: str = "auto",
    thinking: bool = True,
) -> AsyncIterator[dict]:
    """Streaming chat completion, holding the model server's lock for the
    whole generation (sprint M9 step 2; model_lock). Yields what
    _stream_body yields. With MODEL_LOCK=pipeline (rollback) no lock is
    taken here: main._run_pipeline holds the pipeline-wide one instead.
    max_tokens caps the generation (M24: config/voice.yaml
    max_reply_tokens); None sends no cap. tool_choice is sent with tools:
    "auto" everywhere but an agent with tools_required ("required", M43:
    llama.cpp's grammar then admits no reply without a tool call).
    thinking=False sends chat_template_kwargs {"enable_thinking": false}
    (M44 step 1, tuning agent_loop.thinking); True sends nothing extra, so
    the request body is what it was before the switch."""
    cap = {"max_tokens": max_tokens} if max_tokens is not None else {}
    if tool_choice != "auto":
        cap["tool_choice"] = tool_choice
    if not thinking:
        cap["thinking"] = False
    if model_lock.mode() == "pipeline":
        async for chunk in _stream_body(messages, model, tools, **cap):
            yield chunk
        return
    name, lock = model_lock.for_model(model)
    async with model_lock.held(lock, name):
        async for chunk in _stream_body(messages, model, tools, **cap):
            yield chunk


async def _stream_body(
    messages: list[dict],
    model: str,
    tools: list[dict] | None = None,
    max_tokens: int | None = None,
    tool_choice: str = "auto",
    thinking: bool = True,
) -> AsyncIterator[dict]:
    """Streaming chat completion.

    Yields:
      {"token": str}          — incremental content delta
      {"tool_calls": [...]}   — accumulated tool_calls (once, at end of stream, if any)
      {"timings": {...}}      — llama.cpp's own figures for the call (prompt_n,
                                prompt_ms, cache_n, predicted_n, predicted_ms,
                                draft_n, draft_n_accepted), from the finish chunk
      {"finish_reason": str}  — why the generation stopped ("length": max_tokens)
    Terminates when the server sends [DONE] or the connection closes.

    No stream_options.include_usage (work item M42): with it, llama.cpp
    puts `timings` on a last chunk with no choices, and LiteLLM v1.88.1
    drops that chunk's extra fields; without it, `timings` rides on the
    finish chunk, which LiteLLM passes through. The token counts come from
    `timings` (the same llama.cpp counters `usage` reported).

    The tool_call accumulator merges streamed deltas keyed by their `index`:
    `id` and `function.name` arrive in the first delta(s) for an index; subsequent
    deltas append to `function.arguments`. The arguments JSON string is parsed
    only at end of stream (partial JSON is never valid).
    """
    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if not thinking:
        # The chat template's reasoning switch, passed through LiteLLM to
        # llama.cpp (as tool_service's decision call sends it).
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    # index -> {"id": str|None, "function": {"name": str, "arguments": str}}
    tool_acc: dict[int, dict] = {}

    # Generation can be legitimately slow (long research synthesis) but must
    # not hang forever on a wedged upstream: 10 min read ceiling.
    stream_timeout = httpx.Timeout(connect=10, read=600, write=30, pool=10)
    async with httpx.AsyncClient(timeout=stream_timeout) as client:
        async with client.stream(
            "POST",
            f"{LLM_SERVICE_URL}/v1/chat/completions",
            json=payload,
        ) as resp:
            if resp.status_code >= 400:
                # Error responses carry a JSON body, not an SSE stream. Read it
                # so the raised message is actionable, then fail loudly — the
                # caller turns this into a user-visible error / coordinator fallback.
                raw = await resp.aread()
                detail = raw.decode("utf-8", errors="replace")[:500]
                try:
                    detail = json.loads(detail)["error"]["message"]
                except (json.JSONDecodeError, KeyError, TypeError):
                    pass
                raise RuntimeError(f"LiteLLM returned {resp.status_code}: {detail}")
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                body = line[len("data:"):].strip()
                if not body or body == "[DONE]":
                    break
                try:
                    chunk = json.loads(body)
                except json.JSONDecodeError:
                    continue

                if isinstance(chunk.get("timings"), dict):
                    yield {"timings": chunk["timings"]}

                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}

                content = delta.get("content")
                if content:
                    yield {"token": content}

                for tc_delta in delta.get("tool_calls") or []:
                    idx = tc_delta.get("index")
                    if idx is None:
                        continue
                    entry = tool_acc.setdefault(
                        idx,
                        {"id": None, "function": {"name": "", "arguments": ""}},
                    )
                    if tc_delta.get("id"):
                        entry["id"] = tc_delta["id"]
                    fn_delta = tc_delta.get("function") or {}
                    if fn_delta.get("name"):
                        entry["function"]["name"] += fn_delta["name"]
                    if fn_delta.get("arguments"):
                        entry["function"]["arguments"] += fn_delta["arguments"]

                if choices[0].get("finish_reason"):
                    yield {"finish_reason": choices[0]["finish_reason"]}

    if tool_acc:
        finalized = []
        for idx in sorted(tool_acc.keys()):
            entry = tool_acc[idx]
            args_str = entry["function"]["arguments"]
            try:
                args = json.loads(args_str) if args_str else {}
            except json.JSONDecodeError:
                # Recover with empty args, but leave a trace — a tool called
                # with {} "mysteriously" usually starts here.
                # The fragment is what the model wrote: text (M12 fix 1, F5).
                logger.warning(
                    "tool-call arguments were not valid JSON for %s; using {}. Fragment (%d chars): %s",
                    entry["function"]["name"], len(args_str), telemetry.text(args_str, 200),
                )
                args = {}
            finalized.append({
                "id": entry["id"] or f"call_{uuid.uuid4().hex[:12]}",
                "function": {
                    "name": entry["function"]["name"],
                    "arguments": args,
                },
            })
        yield {"tool_calls": finalized}


async def complete(messages: list[dict], tools: list[dict], model: str) -> dict:
    """Non-streaming LLM completion via LiteLLM.

    Returns:
      {
        "message":     raw assistant message (safe to append to history verbatim),
        "content":     convenience string (may be empty when tool_calls is set),
        "tool_calls":  [{"id": str, "function": {"name": str, "arguments": dict}}],
        "usage":       {prompt_tokens, completion_tokens, eval_duration_ns},
      }
    """
    payload: dict = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    async with httpx.AsyncClient(timeout=300) as client:
        resp = await client.post(f"{LLM_SERVICE_URL}/v1/chat/completions", json=payload)
        resp.raise_for_status()
        data = resp.json()

    message = data["choices"][0]["message"]

    # Ensure every returned tool_call has an id — some models/templates drop it.
    raw_calls = message.get("tool_calls") or []
    for tc in raw_calls:
        if not tc.get("id"):
            tc["id"] = f"call_{uuid.uuid4().hex[:12]}"
        tc.setdefault("type", "function")

    tool_calls = []
    for tc in raw_calls:
        fn = tc.get("function", {})
        args = fn.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                logger.warning(
                    "tool-call arguments were not valid JSON for %s; using {}. Fragment (%d chars): %s",
                    fn.get("name", "?"), len(args), telemetry.text(args, 200),
                )
                args = {}
        tool_calls.append({
            "id": tc["id"],
            "function": {"name": fn.get("name", ""), "arguments": args},
        })

    usage = data.get("usage", {})
    return {
        "message":    message,
        "content":    message.get("content") or "",
        "tool_calls": tool_calls,
        "usage": {
            "prompt_tokens":     usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "eval_duration_ns":  0,
        },
    }
