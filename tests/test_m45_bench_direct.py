"""The direct sets of scripts/coordinator_model_bench.py (work item M45):
music probe, cold set, cache pairs, render. No network: the stream goes
through httpx.MockTransport or a fake streamer, apply-template through a
fake post.

What these pin: each request is built by the orchestrator's own
run_stream (not a copy), shaped by litellm/hooks.py _normalize as LiteLLM
shapes it, and parsed by llm._stream_body, with timings read from the
finish chunk."""
import asyncio
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("LLM_SERVICE_URL", "http://fake-llm:8002")
os.environ.setdefault("TOOL_SERVICE_URL", "http://fake-tools:8003")

_SPEC = importlib.util.spec_from_file_location(
    "coordinator_model_bench_m45",
    Path(__file__).resolve().parent.parent / "scripts" / "coordinator_model_bench.py",
)
bench = importlib.util.module_from_spec(_SPEC)
sys.modules["coordinator_model_bench_m45"] = bench
_SPEC.loader.exec_module(bench)


TIMINGS = {"prompt_n": 12, "prompt_ms": 40.5, "cache_n": 1090, "predicted_n": 30,
           "predicted_ms": 300.0, "draft_n": 20, "draft_n_accepted": 15}


def _fake_streamer(script, seen=None):
    """script: list of dicts (content, calls, timings, finish) per call."""
    it = iter(script)

    async def streamer(messages, model, tools=None, max_tokens=None, tool_choice="auto"):
        if seen is not None:
            seen.append({"messages": messages, "tools": tools, "max_tokens": max_tokens,
                         "tool_choice": tool_choice})
        step = next(it)
        if step.get("sleep"):
            await asyncio.sleep(step["sleep"])
        if step.get("content"):
            yield {"token": step["content"]}
        if step.get("timings", TIMINGS) is not None:
            yield {"timings": step.get("timings", TIMINGS)}
        yield {"finish_reason": step.get("finish", "tool_calls" if step.get("calls") else "stop")}
        if step.get("calls"):
            yield {"tool_calls": [{"id": f"c{i}", "function": {"name": n, "arguments": a}}
                                  for i, (n, a) in enumerate(step["calls"])]}
    return streamer


# ── the request is Kronk's ──────────────────────────────────────────────────

def test_music_request_is_run_streams_pinned_round_one():
    req = bench.capture_round1("music", "play some jazz", allow_escalation=True)
    assert req["tool_choice"] == "required"
    assert [d["function"]["name"] for d in req["tools"]] == \
        ["play_music", "refresh_music_library", "escalate"]                          # M61-step4
    play = req["tools"][0]["function"]["parameters"]["properties"]
    assert "pick" in play                     # the music agent keeps its candidate round
    assert req["max_tokens"] is None
    sysprompt, _ = bench.agents.prompt_and_rounds(bench.agents.AGENTS["music"])
    assert req["messages"][0]["content"].startswith(sysprompt)
    assert [m["role"] for m in req["messages"]] == ["system", "system", "user"]
    assert req["messages"][-1]["content"] == "play some jazz"


def test_shaping_merges_the_time_message_without_history_as_litellm_does():
    body = bench.shaped(bench.capture_round1("music", "play some jazz", allow_escalation=True))
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert "[The local time is" in body["messages"][0]["content"]
    assert body["tool_choice"] == "required" and "max_tokens" not in body


def test_history_keeps_the_time_message_separate():
    hist = bench.sessions.specialist_turns(bench.M44_HISTORY)
    body = bench.shaped(bench.capture_round1("music", "play that album in the kitchen",
                                             history=hist, allow_escalation=True))
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "system", "user"]
    assert body["messages"][1]["content"] == "play Modern Times by Bob Dylan"
    assert body["messages"][3]["content"].startswith("[The local time is")


def test_capture_runs_no_tool_and_restores_the_stream():
    real = bench.agents.llm.stream
    bench.capture_round1("home", "what's the weather tonight")
    assert bench.agents.llm.stream is real


def test_coordinator_request_carries_the_coordinator_menu():
    req = bench.capture_round1("coordinator", bench.COLD_TASK)
    names = [d["function"]["name"] for d in req["tools"]]
    assert "ask_music" in names and "ask_home" in names
    assert req["tool_choice"] == "auto"


def test_render_uses_a_fixed_instant():
    posted = []

    def post(url, body):
        posted.append((url, body))
        return {"prompt": "rendered"}

    a = bench.render_requests("http://x", post=post)
    b = bench.render_requests("http://x", post=post)
    assert a["music"]["request"] == b["music"]["request"]
    assert a["coordinator"]["request"] == b["coordinator"]["request"]
    assert posted[0][0] == "http://x/apply-template" and a["music"]["prompt"] == "rendered"


# ── the stream is parsed by llm._stream_body ───────────────────────────────

def _sse(*chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def test_stream_round_parses_through_llm_stream_body_and_adds_extra_fields(monkeypatch):
    got = {}

    def handler(request):
        got["url"] = str(request.url)
        got["body"] = json.loads(request.content)
        body = _sse(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "t1",
                                                     "function": {"name": "play_music", "arguments": '{"query": "ja'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'zz"}'}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "timings": TIMINGS},
        )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    class Client(httpx.AsyncClient):
        def __init__(self, *a, **kw):
            super().__init__(*a, transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(bench.llm, "httpx", types.SimpleNamespace(AsyncClient=Client, Timeout=httpx.Timeout))
    body = {"messages": [{"role": "user", "content": "play jazz"}], "tools": [{"type": "function"}],
            "tool_choice": "required", **bench.THINKING_OFF}
    r = bench.stream_round("http://bench:1", body)
    assert got["url"] == "http://bench:1/v1/chat/completions"
    assert got["body"]["stream"] is True and got["body"]["tool_choice"] == "required"
    assert got["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert r["tool_calls"][0]["function"] == {"name": "play_music", "arguments": {"query": "jazz"}}
    assert r["timings"] == TIMINGS and r["finish_reason"] == "tool_calls" and not r["deadline"]
    assert bench.llm.LLM_SERVICE_URL != "http://bench:1"      # restored


def test_stream_round_deadline_ends_the_round():
    r = bench.stream_round("http://x", {"messages": []}, deadline_s=0.05,
                           streamer=_fake_streamer([{"sleep": 1}]))
    assert r["deadline"] and r["elapsed_s"] < 1


def test_stream_round_error_is_a_row():
    async def boom(*a, **kw):
        raise RuntimeError("LiteLLM returned 500: no")
        yield  # pragma: no cover
    r = bench.stream_round("http://x", {"messages": []}, streamer=boom)
    assert r["error"].startswith("RuntimeError")


# ── records and checks ──────────────────────────────────────────────────────

def test_call_as_text_catches_the_template_syntax_only():
    assert bench.call_as_text('<|tool_call>call:play_music{query:<|"|>jazz<|"|>}<tool_call|>')
    assert bench.call_as_text('play_music{album:<|"|>Blood on the Tracks<|"|>}')
    assert not bench.call_as_text("I didn't catch what to play.")
    assert not bench.call_as_text("")


def test_music_tasks_are_the_77_music_rows_of_m43_post3():
    tasks = bench.music_tasks()
    assert len(tasks) == 77
    runs = json.loads(bench.MUSIC_CORPUS.read_text())["runs"]
    by_id = {r["id"]: r for r in runs}
    assert all(by_id[t["id"]]["rule"] == "music/music" and by_id[t["id"]]["text_sent"] == t["text"]
               for t in tasks)


def test_music_probe_counts_calls_text_calls_and_history_cap():
    seen = []
    script = ([{"calls": [("play_music", {"query": "jazz"})]},
               {"content": '<|tool_call>call:play_music{query:<|"|>x<|"|>}', "calls": None},
               {"content": "", "timings": None}]
              + [{"calls": [("play_music", {"query": "Modern Times"})]}] * 4)
    probe = bench.run_music_probe("http://x", tasks=[{"id": "a", "text": "play jazz"},
                                                     {"id": "b", "text": "play x"},
                                                     {"id": "c", "text": "play y"}],
                                  history_tries=2, streamer=_fake_streamer(script, seen))
    rows = probe["rows"]
    assert [r["play_call"] for r in rows] == [True, False, False]
    assert [r["call_as_text"] for r in rows] == [False, True, False]
    assert rows[2]["timings_present"] is False and rows[0]["cache_n"] == 1090
    assert seen[0]["tool_choice"] == "required" and seen[0]["max_tokens"] is None
    hist = probe["history"]
    assert len(hist) == 4 and all(r["play_call"] for r in hist)
    assert all(s["max_tokens"] == 600 for s in seen[3:])
    assert [m["role"] for m in seen[3]["messages"]] == ["system", "user", "assistant", "system", "user"]
    s = bench.music_summary(rows)
    assert s["play_call"] == 1 and s["call_as_text"] == 1 and s["timings_present"] == 2
    assert s["drafted_rounds"] == 2 and s["draft_acceptance"] == 0.75


def test_cold_set_puts_a_fresh_nonce_at_the_head_of_the_system_message():
    seen = []
    out = bench.run_cold("http://x", n=2, streamer=_fake_streamer([{}, {}], seen))
    heads = [s["messages"][0]["content"].split("\n", 1)[0] for s in seen]
    assert all(h.startswith("[bench nonce ") for h in heads) and heads[0] != heads[1]
    assert seen[0]["messages"][0]["role"] == "system"
    assert out[0]["prompt_tps"] == round(12 / 40.5 * 1000, 1)


def test_cache_pairs_interleave_and_wait_between_rounds():
    seen, slept = [], []
    out = bench.run_cache_pairs("http://x", sends=2, interval_s=60,
                                streamer=_fake_streamer([{}] * 4, seen), sleep=slept.append)
    assert [r["conversation"] for r in out] == ["home", "coordinator", "home", "coordinator"]
    assert [r["pair"] for r in out] == [None, None, 1, 1]
    assert len(slept) == 1 and 0 < slept[0] <= 60
    assert out[0]["prompt_total"] == 1102 and out[0]["cached_share"] == round(1090 / 1102, 3)
    assert seen[0]["messages"][-1]["content"] == "what's the weather tonight"


# ── flags and scoreboard ────────────────────────────────────────────────────

def test_no_set_flag_runs_the_battery_as_before():
    label, sets, names = bench.parse_args(["x", "gemma-4-e4b"])
    assert (label, sets, names) == ("x", {"base"}, ["gemma-4-e4b"])
    _, sets, _ = bench.parse_args(["x", "--music", "--cold", "gemma-4-e4b"])
    assert sets == {"music", "cold"}
    with pytest.raises(SystemExit):
        bench.parse_args(["x", "--musik"])
    with pytest.raises(SystemExit):
        bench.parse_args(["x", "nope"])


def test_scoreboard_shows_direct_sets_and_skips_an_unrun_battery():
    row = bench.music_record("a", "play jazz", {
        "content": "", "tool_calls": [{"id": "1", "function": {"name": "play_music", "arguments": {}}}],
        "timings": TIMINGS, "finish_reason": "tool_calls", "deadline": False, "error": None,
        "elapsed_s": 0.4})
    res = {"music": {"rows": [row], "history": []},
           "cold": [{"elapsed_s": 1, "prompt_tps": 1500.0, "error": None, **TIMINGS}],
           "cache_pairs": []}
    md = bench.scoreboard({"label": "t", "stamp": "s", "models": {"m": res}})
    assert "## Base battery" not in md
    assert "## Direct sets: m" in md and "| corpus rows | 1 | 1 | 0 |" in md
    assert "p50 prompt tok/s 1500.0" in md


def test_battery_scoreboard_reports_round_time_and_drafted_rounds():
    run = {"ok": True, "leak": False, "gen_tps": 40, "elapsed_s": 2, "reasoning_chars": 0,
           "completion_tokens": 50, "draft_n": 30}
    comp = {"ok": True, "leak": False, "gen_tps": 40, "elapsed_s": 9, "reasoning_chars": 0}
    models = {"m": {p["id"]: [run] for p in bench.PROBES} | {bench.COMPOSITE["id"]: [comp]}}
    md = bench.scoreboard({"label": "t", "stamp": "s", "models": models})
    assert "| 2 | 50 | 7/7 |" in md        # composite excluded from round time
