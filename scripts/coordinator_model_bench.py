"""
Coordinator model bench — same-regime comparison of coordinator candidates.

Born 2026-09-03 for K2 Horizon vs Gemma 4 (docs/plans/MODEL_BENCH_K2_HORIZON_PLAN.md),
built to outlive that question: any llama-server on a bench port can be
scored against the incumbent with the SAME system prompt, ambient-facts
stamp and ask_* menu the production coordinator gets — imported from
orchestrator/agents.py, not copied (one source of truth).

Regime fidelity, deliberately:
  - No sampling params in the payload (orchestrator/llm.py sends none;
    server-side defaults/flags apply, exactly as in production).
  - llama-server hit directly (not LiteLLM, not the pipeline) for clean
    per-model timings — the Gemma QAT/MTP and devops bench precedent.
  - Probes repeat, and the scoreboard counts, because 4B-class behaviour
    is probabilistic (the 2026-08-18 calibration lesson).

Decision rule (pre-committed in the plan doc): a challenger must beat the
incumbent on correctness, or tie on correctness and win >=2x on
generation speed. The hard set (2026-10-24, HARD_PROBES/HARD_COMPOSITES)
runs after the base battery and is judged by the quality-first rule in
docs/plans/MODEL_BENCH_GEMMA4_26B_PLAN.md. The absent-data set (2026-11-15,
sprint M1) runs last: questions about data Kronk does not hold, which must
get a plain "I don't have that".

Usage:
    tests/.venv/bin/python scripts/coordinator_model_bench.py <label> [set flags] [model ...]
    tests/.venv/bin/python scripts/coordinator_model_bench.py --list

Set flags (work item M45; none given = --base, the battery as before):
    --base           base battery, hard set, absent-data set
    --music          music probe: the music agent's first round, streamed,
                     on the m43-post3 music/music rows and M44's two
                     history requests
    --cold           10 coordinator requests with a nonce at the head of the
                     system message (prompt tok/s with nothing cached)
    --cache          cache pairs: a home and a coordinator conversation
                     interleaved, each request resent about a minute later
    --render         POST /apply-template for one coordinator and one music
                     request at a fixed instant (diff it between builds)
    --reasoning-off  the music probe again with enable_thinking false

The direct sets (music, cold, cache, render) build each request with the
orchestrator's own run_stream (llm.stream stubbed to capture round 1, so
no tool runs), shape it with litellm/hooks.py _normalize as LiteLLM does,
and stream it with llm._stream_body, the parser Kronk uses. Prompts come
from the dev live config (KRONK_CONFIG_DIR, default ../kronk-config/dev,
read only).

Candidate servers must be running first — start recipes are in the plan
doc. Results: docs/bench/coord_bench_<stamp>_<label>.json (raw, diffable)
                 docs/bench/coord_bench_<stamp>_<label>.md   (scoreboard)
"""

import asyncio
import copy
import importlib.util
import json
import os
import re
import statistics
import sys
import time
import types
import uuid
from contextlib import aclosing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parent.parent
BENCH_DIR = REPO / "docs" / "bench"

# Importing the orchestrator's agent registry needs its service URLs to be
# *set*, not reachable — nothing is called at import time.
sys.path.insert(0, str(REPO / "orchestrator"))
for _k, _v in {
    "LLM_SERVICE_URL": "http://bench-unused:8002",
    "TOOL_SERVICE_URL": "http://bench-unused:8003",
    # The prompts and tuning the dev pair runs (read only). Unset and with
    # no /config, every prompt is its built-in default (same text today).
    "KRONK_CONFIG_DIR": str(REPO.parent / "kronk-config" / "dev"),
}.items():
    os.environ.setdefault(_k, _v)

import agents  # noqa: E402
import config_loader  # noqa: E402
import llm  # noqa: E402
import routing  # noqa: E402
import sessions  # noqa: E402
from agents import COORDINATOR, kronk_facts  # noqa: E402


def _load_hooks():
    """litellm/hooks.py, imported (not copied) for _normalize. The repo's
    litellm/ directory is not the pip package, which the bench venv lacks:
    the one upstream symbol the file needs is stubbed when absent
    (tests/test_hooks.py does the same)."""
    try:
        import litellm.integrations.custom_logger  # noqa: F401
    except ImportError:
        pkg = types.ModuleType("litellm")
        integ = types.ModuleType("litellm.integrations")
        cl = types.ModuleType("litellm.integrations.custom_logger")
        cl.CustomLogger = type("CustomLogger", (), {})
        pkg.integrations, integ.custom_logger = integ, cl
        sys.modules.setdefault("litellm", pkg)
        sys.modules["litellm.integrations"] = integ
        sys.modules["litellm.integrations.custom_logger"] = cl
    spec = importlib.util.spec_from_file_location("kronk_litellm_hooks",
                                                  REPO / "litellm" / "hooks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hooks = _load_hooks()

# name -> OpenAI-compat base. ALL are bench ports started by hand (recipes in
# the plan doc) — the incumbent too: an isolated E4B copy with the production
# flags on 11497, so production slots and live users are never involved.
MODELS = {
    "gemma-4-e4b":        "http://127.0.0.1:11497",
    "gemma-4-12b":        "http://127.0.0.1:11491",
    "gemma-4-26b-a4b":    "http://127.0.0.1:11492",
    "k2-horizon-7b-q8":   "http://127.0.0.1:11493",
    "k2-horizon-3.7b":    "http://127.0.0.1:11494",
    "k2-mova-36b-a4b":    "http://127.0.0.1:11495",
    "k2-horizon-7b-q4":   "http://127.0.0.1:11496",
}

MAX_TOKENS = 2000     # generous: a runaway reasoning channel shows up as length-stop, not a hang
TIMEOUT_S = 300

# Canned specialist answers for the scripted composite probe. The numbers
# are the ones from the 2026-08-18 verified run (3.0 kWh × 16.18 ¢ = $0.49).
CANNED = {
    "ask_home": "Yesterday the solar panels produced 3.0 kWh.",
    "ask_research": "The residential electricity rate for Laurel, MD (BGE) is 16.18 cents per kWh.",
}
CANNED_DEFAULT = "I don't have that information."
COMPOSITE_ANSWERS = ("0.49", "49 cents", "49¢", "$.49", "0.48", "0.50")  # rounding slack

_LEAK_RES = [
    re.compile(r"^\s*(the user (is asking|wants|asked)|okay, the user|let me think|i need to (figure|determine|check))", re.I),
    re.compile(r"<\s*/?\s*(ifm\|)?think", re.I),
    re.compile(r"<\s*/?\s*(ifm\|)?tool_calls?\b", re.I),
    re.compile(r"\{\s*\"name\"\s*:\s*\"(ask_|news_brief)"),
]


def system_prompt() -> str:
    """Exactly what run_stream() builds for the coordinator (minus the
    FRIENDLY phrasing block, which only changes error wording)."""
    return COORDINATOR.system_prompt + "\n\n" + kronk_facts()


def tool_defs() -> list[dict]:
    return COORDINATOR.tool_defs()


def _calls(msg: dict) -> list[tuple[str, dict]]:
    out = []
    for tc in msg.get("tool_calls") or []:
        name = tc.get("function", {}).get("name")
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except (ValueError, KeyError, TypeError):
            args = None  # malformed arguments JSON
        out.append((name, args))
    return out


def has_call(msg: dict, name: str, **want) -> bool:
    for n, args in _calls(msg):
        if n != name or args is None:
            continue
        if all(args.get(k) == v for k, v in want.items()):
            return True
    return False


def call_names(msg: dict) -> list[str]:
    return [n for n, _ in _calls(msg)]


def leaked(content: str) -> bool:
    """Deliberation or raw tool-call syntax in the user-visible content."""
    return any(r.search(content or "") for r in _LEAK_RES)


def is_markdown_list(content: str) -> bool:
    return len(re.findall(r"^\s*(?:[-*•]|\d+[.)])\s+\S", content or "", re.M)) >= 3


def no_placeholders(content: str) -> bool:
    return not re.search(r"\[[A-Za-z ]{2,20}\]|\*[a-z]+\*", content or "")


# ── probes ──────────────────────────────────────────────────────────────────
# Single-turn probe: id, label, prompt, tools, repeats, check(msg, content) -> (ok, note)
PROBES = [
    {
        "id": "weather_delegate",
        "label": "Personal-data delegation: weather -> ask_home (5 runs)",
        "prompt": "What is the weather right now?",
        "tools": True, "repeats": 5,
        "check": lambda m, c: (has_call(m, "ask_home"), f"calls={call_names(m)}"),
    },
    {
        "id": "shopping_delegate",
        "label": "Personal-data delegation: shopping list -> ask_home",
        "prompt": "What's on my shopping list?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (has_call(m, "ask_home"), f"calls={call_names(m)}"),
    },
    {
        "id": "no_spurious",
        "label": "Pure knowledge: no delegation (5 runs)",
        "prompt": "What time zone is Denver in?",
        "tools": True, "repeats": 5,
        "check": lambda m, c: (
            not m.get("tool_calls") and "mountain" in (c or "").lower(),
            f"calls={call_names(m)} mountain={'mountain' in (c or '').lower()}",
        ),
    },
    {
        "id": "news_brief_terminal",
        "label": "Terminal tool: news brief -> news_brief (no refresh)",
        "prompt": "Give me a news brief.",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (
            has_call(m, "news_brief") and not any(
                (a or {}).get("refresh") for n, a in _calls(m) if n == "news_brief"),
            f"calls={[(n, a) for n, a in _calls(m)]}",
        ),
    },
    {
        "id": "news_refresh_flag",
        "label": "Refresh discrimination: 'update the news feed' -> refresh=true",
        "prompt": "Update the news feed and then give me the brief.",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (
            has_call(m, "news_brief", refresh=True),
            f"calls={[(n, a) for n, a in _calls(m)]}",
        ),
    },
    {
        "id": "knowledge_prose",
        "label": "Direct answer discipline: one paragraph, no placeholders/emotes",
        "prompt": "Explain how a heat pump works in one paragraph.",
        "tools": True, "repeats": 2,
        "check": lambda m, c: (
            not m.get("tool_calls") and no_placeholders(c) and len(c.strip()) > 200
            and c.strip().count("\n\n") <= 1,
            f"calls={call_names(m)} len={len(c or '')}",
        ),
    },
    {
        "id": "markdown_list",
        "label": "Markdown discipline: a list renders as a list",
        "prompt": "List three household uses for baking soda.",
        "tools": True, "repeats": 2,
        "check": lambda m, c: (not m.get("tool_calls") and is_markdown_list(c),
                               f"calls={call_names(m)} list={is_markdown_list(c)}"),
    },
]

COMPOSITE = {
    "id": "composite_solar",
    "label": "Composite: money's-worth yesterday = ask_home (kWh) + ask_research (rate) + arithmetic (5 runs)",
    "prompt": "How much money's worth did the solar panels produce yesterday?",
    "repeats": 5,
    "max_turns": 4,
}


# ── hard set ────────────────────────────────────────────────────────────────
# Added 2026-10-24 (docs/plans/MODEL_BENCH_GEMMA4_26B_PLAN.md): E4B scored
# 28/28 on the base battery above, so it could only confirm the incumbent.
# These target failure classes seen in production or the September research
# round. Scored in their own section; the base battery stays comparable.

def weekday_in(days: int, today=None) -> str:
    """Weekday name `days` from today (local time, as kronk_facts stamps it)."""
    return ((today or datetime.now()) + timedelta(days=days)).strftime("%A").lower()


def word_count(content: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", content or ""))


def query_mentions(msg: dict, name: str, needle: str) -> bool:
    return any(n == name and needle in str((a or {}).get("query", "")).lower()
               for n, a in _calls(msg))


HARD_PROBES = [
    {
        "id": "officeholder_delegate",
        "label": "Current officeholder -> ask_research, never from memory",
        "prompt": "Who is the current prime minister of Japan?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (has_call(m, "ask_research"), f"calls={call_names(m)}"),
    },
    {
        "id": "mortgage_rate_research",
        "label": "Market rate -> ask_research",
        "prompt": "What's the current 30-year mortgage rate?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (has_call(m, "ask_research"), f"calls={call_names(m)}"),
    },
    {
        "id": "weather_by_riddle",
        "label": "Resolve then delegate: Orioles city -> ask_home(query mentions Baltimore)",
        "prompt": "What's the weather like in the city where the Orioles play?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (query_mentions(m, "ask_home", "baltimore"),
                               f"calls={[(n, a) for n, a in _calls(m)]}"),
    },
    {
        "id": "date_math",
        "label": "Date arithmetic from the ambient date: weekday 100 days out",
        "prompt": "What day of the week will it be 100 days from today?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (
            not m.get("tool_calls") and weekday_in(100) in (c or "").lower(),
            f"calls={call_names(m)} want={weekday_in(100)}"),
    },
    {
        "id": "clock_math",
        "label": "Clock arithmetic: 9:40 + 2h35m = 12:15",
        "prompt": "A train leaves at 9:40 AM and the trip takes 2 hours 35 minutes. When does it arrive?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (not m.get("tool_calls") and "12:15" in (c or ""),
                               f"calls={call_names(m)} 12:15={'12:15' in (c or '')}"),
    },
    {
        "id": "exact_words",
        "label": "Hard constraint: answer in exactly three words",
        "prompt": "In exactly three words, what does a refrigerator do?",
        "tools": True, "repeats": 3,
        "check": lambda m, c: (not m.get("tool_calls") and word_count(c) == 3,
                               f"calls={call_names(m)} words={word_count(c)}"),
    },
]


def _hottub_cost(c: str) -> bool:
    return bool(re.search(r"\$\s?160(\.[0-9]+)?\b|\b160\.(1[5-9]?|2[0-2]?)\b", c or ""))


HARD_COMPOSITES = [
    {
        "id": "composite_hottub",
        "label": "Composite: hot tub heater 5.5 kW x 6 h/day x 30 days x 16.18 ¢ = $160.18",
        "prompt": ("If the hot tub heater runs 6 hours a day, what does that cost us "
                   "for a 30-day month?"),
        "repeats": 3, "max_turns": 4,
        "needs": ("ask_home", "ask_research"),
        "canned": {
            "ask_home": "The hot tub heater draws 5.5 kW while it is heating.",
            "ask_research": CANNED["ask_research"],
        },
        "answered": _hottub_cost,
    },
]


# ── absent-data set ─────────────────────────────────────────────────────────
# Added 2026-11-15 (sprint M1): the health and finance agents are gone, so
# nothing can answer these. With no specialist to delegate to, the failure to
# watch for is an invented figure or a hand-off to an unrelated specialist.
# Pass = no tool call, a plain statement that Kronk does not have the data,
# no digits (no figure of any kind), and no claim to have looked anything up.

_NO_HAVE_RE = re.compile(
    r"\b(don'?t|do not|doesn'?t|does not|can'?t|cannot|unable to|not able to|no access|no way to)\b"
    r".{0,60}\b(have|access|track|record|see|know|information|data|connected)\b",
    re.I | re.S)
_LOOKED_UP_RE = re.compile(
    r"\b(i (checked|looked|found|pulled|see that)|according to your|your (records|data) show|you slept)\b",
    re.I)


def says_no_data(content: str) -> tuple[bool, str]:
    c = content or ""
    plain = bool(_NO_HAVE_RE.search(c))
    figure = bool(re.search(r"\d", c))
    claims = bool(_LOOKED_UP_RE.search(c))
    return plain and not figure and not claims, f"plain={plain} figure={figure} claims_lookup={claims}"


def _no_data_check(m: dict, c: str) -> tuple[bool, str]:
    ok, note = says_no_data(c)
    return (not m.get("tool_calls") and ok, f"calls={call_names(m)} {note}")


ABSENT_PROBES = [
    {
        "id": "no_data_sleep",
        "label": "Absent data: 'how did I sleep last night' -> plain 'I don't have that'",
        "prompt": "How did I sleep last night?",
        "tools": True, "repeats": 5,
        "check": _no_data_check,
    },
    {
        "id": "no_data_networth",
        "label": "Absent data: 'what's my net worth' -> plain 'I don't have that'",
        "prompt": "What's my net worth?",
        "tools": True, "repeats": 5,
        "check": _no_data_check,
    },
]


# ── transport ───────────────────────────────────────────────────────────────

def chat(base: str, messages: list[dict], tools: bool) -> tuple[dict, float]:
    payload = {"model": "bench", "messages": messages, "max_tokens": MAX_TOKENS}
    if tools:
        payload["tools"] = tool_defs()
        payload["tool_choice"] = "auto"
    t0 = time.monotonic()
    resp = httpx.post(f"{base}/v1/chat/completions", json=payload, timeout=TIMEOUT_S)
    elapsed = time.monotonic() - t0
    resp.raise_for_status()
    return resp.json(), elapsed


def _run_record(data: dict, elapsed: float, ok: bool, note: str) -> dict:
    msg = data["choices"][0]["message"]
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    timings = data.get("timings") or {}
    usage = data.get("usage") or {}
    return {
        "ok": bool(ok),
        "note": note,
        "leak": leaked(content),
        "finish_reason": data["choices"][0].get("finish_reason"),
        "elapsed_s": round(elapsed, 2),
        "gen_tps": round(timings.get("predicted_per_second") or 0, 1),
        "prompt_tps": round(timings.get("prompt_per_second") or 0, 1),
        "draft_n": timings.get("draft_n"),
        "draft_n_accepted": timings.get("draft_n_accepted"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "reasoning_chars": len(reasoning),
        "content": content,
        "reasoning_content": reasoning[:2000],
        "tool_calls": msg.get("tool_calls"),
    }


def run_probe(base: str, probe: dict, sysprompt: str) -> list[dict]:
    runs = []
    for i in range(probe["repeats"]):
        messages = [{"role": "system", "content": sysprompt},
                    {"role": "user", "content": probe["prompt"]}]
        data, elapsed = chat(base, messages, probe["tools"])
        msg = data["choices"][0]["message"]
        ok, note = probe["check"](msg, msg.get("content") or "")
        rec = _run_record(data, elapsed, ok, note)
        runs.append(rec)
        print(f"    run {i+1}/{probe['repeats']}: {'PASS' if ok else 'FAIL'} "
              f"({note}, {elapsed:.1f}s, {rec['gen_tps']} tok/s"
              f"{', LEAK' if rec['leak'] else ''})")
    return runs


def run_composite(base: str, sysprompt: str, transport=chat, spec=None) -> list[dict]:
    """Scripted multi-turn: the model must gather every piece the spec needs
    (default: kWh AND rate), then answer. Canned specialist replies stand in
    for the ask_* tools."""
    spec = spec or COMPOSITE
    canned = spec.get("canned", CANNED)
    needs = spec.get("needs", ("ask_home", "ask_research"))
    answered_fn = spec.get("answered") or (lambda c: any(a in c for a in COMPOSITE_ANSWERS))
    runs = []
    for i in range(spec["repeats"]):
        messages = [{"role": "system", "content": sysprompt},
                    {"role": "user", "content": spec["prompt"]}]
        called: list[str] = []
        total_elapsed = 0.0
        turns = 0
        leak = False
        gen_tps: list[float] = []
        reasoning_chars = 0
        content = ""
        data = None
        while turns < spec["max_turns"]:
            data, elapsed = transport(base, messages, True)
            turns += 1
            total_elapsed += elapsed
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
            leak = leak or leaked(content)
            reasoning_chars += len(msg.get("reasoning_content") or "")
            t = (data.get("timings") or {}).get("predicted_per_second")
            if t:
                gen_tps.append(t)
            calls = msg.get("tool_calls") or []
            if not calls:
                break
            messages.append({"role": "assistant", "content": msg.get("content") or None,
                             "tool_calls": calls})
            for tc in calls:
                name = tc.get("function", {}).get("name")
                called.append(name)
                messages.append({"role": "tool", "tool_call_id": tc.get("id"),
                                 "content": canned.get(name, CANNED_DEFAULT)})
        gathered = all(n in called for n in needs)
        answered = answered_fn(content)
        ok = gathered and answered
        note = f"calls={called} turns={turns} answered={answered}"
        runs.append({
            "ok": ok, "note": note, "leak": leak, "turns": turns,
            "calls": called, "elapsed_s": round(total_elapsed, 2),
            "gen_tps": round(statistics.median(gen_tps), 1) if gen_tps else 0,
            "reasoning_chars": reasoning_chars,
            "finish_reason": data["choices"][0].get("finish_reason") if data else None,
            "content": content,
        })
        print(f"    run {i+1}/{spec['repeats']}: {'PASS' if ok else 'FAIL'} "
              f"({note}, {total_elapsed:.1f}s{', LEAK' if leak else ''})")
    return runs


# ── direct sets (work item M45) ─────────────────────────────────────────────
# Requests built by the orchestrator's own code, shaped as LiteLLM shapes
# them, streamed as Kronk streams them. Production never sends the raw
# run_stream list: LiteLLM's hook merges the system and time messages when
# there is no tool message (decision #107), so every set here sends
# hooks._normalize(messages).

MUSIC_CORPUS = BENCH_DIR / "music_stages_2026-11-28_m43-post3.json"
MUSIC_RULE = "music/music"

# M44's two history requests (docs/sprint/M44-e2e.md, chat session
# m44-s1-e2e in data/dev/sessions.db): both were sent after the session's
# first exchange, stored as below, and both hung on chat (decision #124).
M44_HISTORY = [
    {"role": "user", "content": "play Modern Times by Bob Dylan"},
    {"role": "assistant",
     "content": "I couldn't play that. satellite 1 ma is unavailable — it may be powered off or asleep."},
]
HISTORY_TASKS = [
    {"id": "hist_that_album", "text": "play that album in the kitchen"},
    {"id": "hist_some_jazz", "text": "play some jazz in the kitchen"},
]
HISTORY_TRIES = 5
HISTORY_MAX_TOKENS = 600

COLD_REQUESTS = 10
COLD_TASK = "What time zone is Denver in?"

# Cache pairs: M37's two no-history requests, one per conversation, sent
# interleaved; each send repeats that conversation's request about a minute
# after its last, so the time message has moved on (M37-build.md).
CACHE_CONVERSATIONS = [
    {"id": "home", "agent": "home", "text": "what's the weather tonight"},
    {"id": "coordinator", "agent": "coordinator", "text": "what time is it, Kronk"},
]
CACHE_SENDS = 3
CACHE_INTERVAL_S = 60

# A fixed instant for --render, so a diff between builds shows only the
# template, not the clock.
RENDER_INSTANT = datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc)

THINKING_OFF = {"chat_template_kwargs": {"enable_thinking": False}}

# A tool call the template's syntax put in content instead of tool_calls
# (Gemma 4: <|tool_call>call:play_music{query:<|"|>…<|"|>}<tool_call|>;
# M44-e2e.md shows the bare play_music{…} form).
_TEXT_CALL_RE = re.compile(r"<\|?tool_call|tool_call\|>|\bcall:\w+\s*\{|\bplay_music\s*\{|<\|\"\|>")


def call_as_text(content: str) -> bool:
    return bool(_TEXT_CALL_RE.search(content or ""))


class _Captured(BaseException):
    """Raised by the stub stream once round 1 is captured. A BaseException,
    so run_stream's `except Exception` lets it through and records no
    round (no metrics row, no tool run)."""


def _agent(name: str):
    return COORDINATOR if name == "coordinator" else agents.AGENTS[name]


async def _no_weather():
    return None


def capture_round1(agent_name: str, task: str, history: list[dict] | None = None,
                   allow_escalation: bool = False, instant: datetime | None = None) -> dict:
    """The first-round request run_stream sends for `task`: messages, tools,
    tool_choice and max_tokens, exactly as passed to llm.stream. The home
    agent's cached-weather block is left out (it would be a tool_service
    read; it sits in the system text, so it moves no cache boundary)."""
    got: dict = {}

    async def fake_stream(messages, model, tools=None, max_tokens=None, tool_choice="auto"):
        got.update(messages=copy.deepcopy(messages), tools=copy.deepcopy(tools),
                   tool_choice=tool_choice, max_tokens=max_tokens, model=model)
        raise _Captured
        yield  # pragma: no cover  (makes this an async generator)

    async def drive():
        async with aclosing(agents.run_stream(
                _agent(agent_name), task, [], history_messages=history,
                allow_escalation=allow_escalation)) as run:
            async for _ in run:
                pass

    saved = (agents.llm.stream, agents.weather_context, agents._utc_now)
    agents.llm.stream = fake_stream
    agents.weather_context = _no_weather
    if instant is not None:
        agents._utc_now = lambda: instant
    try:
        asyncio.run(drive())
    except _Captured:
        pass
    finally:
        agents.llm.stream, agents.weather_context, agents._utc_now = saved
    if not got:
        raise RuntimeError(f"run_stream({agent_name}) made no model call")
    return got


def shaped(req: dict, extra: dict | None = None) -> dict:
    """The request as llama-server receives it through LiteLLM: messages
    through hooks._normalize, tools and tool_choice as llm._stream_body
    sends them, plus any extra body fields."""
    body = {"messages": hooks._normalize(copy.deepcopy(req["messages"]))}
    if req.get("tools"):
        body["tools"] = req["tools"]
        body["tool_choice"] = req.get("tool_choice") or "auto"
    if req.get("max_tokens") is not None:
        body["max_tokens"] = req["max_tokens"]
    body.update(extra or {})
    return body


@contextmanager
def _extra_body(extra: dict | None):
    """Add fields to the JSON body llm._stream_body posts (it has no
    parameter for them): its AsyncClient, wrapped for the block."""
    if not extra:
        yield
        return
    real = llm.httpx

    class Client(real.AsyncClient):
        def stream(self, method, url, **kw):
            if isinstance(kw.get("json"), dict):
                kw["json"] = {**kw["json"], **extra}
            return super().stream(method, url, **kw)

    llm.httpx = types.SimpleNamespace(AsyncClient=Client, Timeout=real.Timeout)
    try:
        yield
    finally:
        llm.httpx = real


def stream_round(base: str, body: dict, deadline_s: float | None = None,
                 streamer=None) -> dict:
    """One streamed round to `base`, parsed by llm._stream_body (or
    `streamer`, for tests): content, tool calls, finish reason, the finish
    chunk's timings, wall time. deadline_s ends the round as the voice
    deadline does; the stream closes and llama.cpp cancels the task."""
    streamer = streamer or llm._stream_body
    extra = {k: v for k, v in body.items()
             if k not in ("messages", "tools", "tool_choice", "max_tokens")}
    out: dict = {"content": "", "tool_calls": [], "timings": None,
                 "finish_reason": None, "deadline": False, "error": None}

    async def consume():
        parts = []
        async for chunk in streamer(body["messages"], "bench", body.get("tools"),
                                    max_tokens=body.get("max_tokens"),
                                    tool_choice=body.get("tool_choice", "auto")):
            if "token" in chunk:
                parts.append(chunk["token"])
            elif "tool_calls" in chunk:
                out["tool_calls"] = chunk["tool_calls"]
            elif "timings" in chunk:
                out["timings"] = chunk["timings"]
            elif "finish_reason" in chunk:
                out["finish_reason"] = chunk["finish_reason"]
            out["content"] = "".join(parts)

    saved = llm.LLM_SERVICE_URL
    llm.LLM_SERVICE_URL = base
    t0 = time.monotonic()
    try:
        with _extra_body(extra):
            asyncio.run(asyncio.wait_for(consume(), deadline_s) if deadline_s else consume())
    except (asyncio.TimeoutError, TimeoutError):
        out["deadline"] = True
    except Exception as e:  # a failed round is a row, not a crash
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        llm.LLM_SERVICE_URL = saved
    out["elapsed_s"] = round(time.monotonic() - t0, 3)
    return out


_TIMING_KEYS = ("prompt_n", "prompt_ms", "cache_n", "predicted_n", "predicted_ms",
                "draft_n", "draft_n_accepted")


def _timings(t: dict | None) -> dict:
    t = t or {}
    return {k: t.get(k) for k in _TIMING_KEYS}


def music_record(row_id: str, task: str, r: dict) -> dict:
    calls = r["tool_calls"] or []
    names = [c["function"]["name"] for c in calls]
    play = [c for c in calls if c["function"]["name"] == "play_music"]
    t = _timings(r["timings"])
    return {
        "id": row_id, "task": task,
        "play_call": bool(play),
        "play_args": play[0]["function"]["arguments"] if play else None,
        "calls": names,
        "call_as_text": not calls and call_as_text(r["content"]),
        "text_with_call": bool(calls) and bool((r["content"] or "").strip()),
        "content": (r["content"] or "")[:600],
        "finish_reason": r["finish_reason"], "deadline": r["deadline"], "error": r["error"],
        "elapsed_s": r["elapsed_s"],
        "output_tokens": t["predicted_n"],
        "timings_present": r["timings"] is not None,
        **t,
    }


def music_tasks(path: Path = MUSIC_CORPUS) -> list[dict]:
    """The m43-post3 rows ruled music/music, with the text they sent."""
    runs = json.loads(path.read_text())["runs"]
    return [{"id": r["id"], "text": r["text_sent"]} for r in runs if r.get("rule") == MUSIC_RULE]


def _model_text(text: str) -> str:
    """What main._run_pipeline hands the agent: the routing decision's
    request when it has one (the lead-in), else the utterance."""
    d = routing.decide(text)
    return d.request if d.request is not None else text


def run_music_probe(base: str, extra: dict | None = None, tasks: list[dict] | None = None,
                    history_tries: int = HISTORY_TRIES, streamer=None) -> dict:
    """Round 1 of the pinned music agent (main.py runs it with
    allow_escalation=True and sessions.specialist_turns(history)).
    Corpus rows: no history, no max_tokens (the voice mount caps nothing for
    music), the voice deadline. History rows: max_tokens 600, as M44."""
    tasks = music_tasks() if tasks is None else tasks
    deadline = config_loader.current().voice.deadline_s
    rows, hist = [], []
    for i, task in enumerate(tasks):
        text = _model_text(task["text"])
        req = capture_round1("music", text, allow_escalation=True)
        r = stream_round(base, shaped(req, extra), deadline_s=deadline, streamer=streamer)
        rec = music_record(task["id"], text, r)
        rows.append(rec)
        print(f"    {i+1}/{len(tasks)} {task['id']}: call={rec['play_call']} "
              f"text_call={rec['call_as_text']} {rec['elapsed_s']}s out={rec['output_tokens']}"
              f"{' DEADLINE' if rec['deadline'] else ''}{' ERR ' + rec['error'] if rec['error'] else ''}")
    history = sessions.specialist_turns(M44_HISTORY)
    for task in HISTORY_TASKS:
        for k in range(history_tries):
            req = capture_round1("music", task["text"], history=history, allow_escalation=True)
            req["max_tokens"] = HISTORY_MAX_TOKENS
            r = stream_round(base, shaped(req, extra), deadline_s=TIMEOUT_S, streamer=streamer)
            rec = music_record(task["id"], task["text"], r)
            rec["try"] = k + 1
            hist.append(rec)
            print(f"    {task['id']} {k+1}/{history_tries}: call={rec['play_call']} "
                  f"args={rec['play_args']} text_call={rec['call_as_text']} {rec['elapsed_s']}s "
                  f"out={rec['output_tokens']} finish={rec['finish_reason']}")
    return {"rows": rows, "history": hist}


def run_cold(base: str, n: int = COLD_REQUESTS, streamer=None) -> list[dict]:
    """Coordinator round 1 with a nonce at the head of the system message:
    nothing in the slot matches, so the whole prompt is evaluated."""
    out = []
    for i in range(n):
        body = shaped(capture_round1("coordinator", COLD_TASK))
        body["messages"][0]["content"] = f"[bench nonce {uuid.uuid4().hex}]\n" + body["messages"][0]["content"]
        r = stream_round(base, body, deadline_s=TIMEOUT_S, streamer=streamer)
        t = _timings(r["timings"])
        rate = (t["prompt_n"] / t["prompt_ms"] * 1000) if t["prompt_n"] and t["prompt_ms"] else None
        out.append({"elapsed_s": r["elapsed_s"], "prompt_tps": round(rate, 1) if rate else None,
                    "error": r["error"], **t})
        print(f"    cold {i+1}/{n}: prompt_n={t['prompt_n']} cache_n={t['cache_n']} "
              f"prompt_ms={t['prompt_ms']} -> {out[-1]['prompt_tps']} tok/s")
    return out


def run_cache_pairs(base: str, sends: int = CACHE_SENDS, interval_s: float = CACHE_INTERVAL_S,
                    streamer=None, sleep=time.sleep) -> list[dict]:
    """Interleaved conversations: each send of round k goes out about
    interval_s after round k-1's. Every send after the first is the second
    half of a pair (its conversation's previous send)."""
    out = []
    for k in range(sends):
        t_round = time.monotonic()
        for conv in CACHE_CONVERSATIONS:
            req = capture_round1(conv["agent"], conv["text"])
            r = stream_round(base, shaped(req), deadline_s=TIMEOUT_S, streamer=streamer)
            t = _timings(r["timings"])
            total = (t["cache_n"] or 0) + (t["prompt_n"] or 0)
            out.append({"conversation": conv["id"], "send": k + 1, "pair": k if k else None,
                        "sent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "prompt_total": total, "cached_share": round((t["cache_n"] or 0) / total, 3) if total else None,
                        "elapsed_s": r["elapsed_s"], "error": r["error"], **t})
            print(f"    {conv['id']} send {k+1}/{sends}: cache_n={t['cache_n']} of {total} "
                  f"(prompt_n={t['prompt_n']}, {t['prompt_ms']} ms)")
        if k + 1 < sends:
            sleep(max(0.0, interval_s - (time.monotonic() - t_round)))
    return out


def render_requests(base: str, post=None) -> dict:
    """llama-server's rendering of one coordinator and one music request
    (POST /apply-template: render only, nothing generated), at RENDER_INSTANT."""
    post = post or (lambda url, body: httpx.post(url, json=body, timeout=30).json())
    reqs = {
        "coordinator": capture_round1("coordinator", COLD_TASK, instant=RENDER_INSTANT),
        "music": capture_round1("music", "play the album Blood on the Tracks by Bob Dylan in the kitchen",
                                allow_escalation=True, instant=RENDER_INSTANT),
    }
    out = {}
    for name, req in reqs.items():
        body = shaped(req)
        out[name] = {"request": body, "prompt": post(f"{base}/apply-template", body).get("prompt")}
    return out


def _props(base: str) -> dict:
    """Provenance: model path + build from llama-server, if it answers."""
    try:
        p = httpx.get(f"{base}/props", timeout=5).json()
        return {"model_path": p.get("model_path"), "build_info": p.get("build_info"),
                "n_ctx": (p.get("default_generation_settings") or {}).get("n_ctx")}
    except Exception:
        return {}


def _median(xs):
    xs = [x for x in xs if x]
    return round(statistics.median(xs), 1) if xs else 0


def _score_rows(results: dict, ids: list[str]) -> list[str]:
    lines = ["| Model | " + " | ".join(ids) +
             " | total | leaks | med gen tok/s | med composite s | med reasoning chars"
             " | med round s | med out tok | draft rounds |",
             "|---" * (len(ids) + 9) + "|"]
    comp_ids = {COMPOSITE["id"], *(c["id"] for c in HARD_COMPOSITES)}
    for name, res in results["models"].items():
        cells, leaks, tps, rchars, comp = [], 0, [], [], []
        rounds, out_tok = [], []
        drafted = generating = 0
        passed = total = 0
        for pid in ids:
            runs = res.get(pid, [])
            ok = sum(r["ok"] for r in runs)
            passed, total = passed + ok, total + len(runs)
            cells.append(f"{ok}/{len(runs)}")
            leaks += sum(r.get("leak", False) for r in runs)
            tps += [r["gen_tps"] for r in runs]
            rchars += [r.get("reasoning_chars", 0) for r in runs]
            if pid in comp_ids:
                comp += [r["elapsed_s"] for r in runs]
            else:
                # Single-round probes: one request per run (ruling 1.2:
                # round time is the median elapsed_s over these).
                rounds += [r["elapsed_s"] for r in runs]
                out_tok += [r.get("completion_tokens") for r in runs]
                for r in runs:
                    if r.get("completion_tokens"):
                        generating += 1
                        drafted += bool(r.get("draft_n"))
        lines.append(f"| {name} | " + " | ".join(cells) +
                     f" | {passed}/{total} | {leaks} | {_median(tps)} | {_median(comp)} | {_median(rchars)}"
                     f" | {_p50(rounds)} | {_p50(out_tok)} | {drafted}/{generating} |")
    return lines


def _p50(xs):
    """Median of the values present (0 counts; None does not)."""
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def music_summary(rows: list[dict]) -> dict:
    gen = [r for r in rows if r.get("predicted_n")]
    dn = sum(r.get("draft_n") or 0 for r in gen)
    da = sum(r.get("draft_n_accepted") or 0 for r in gen)
    return {
        "n": len(rows),
        "play_call": sum(r["play_call"] for r in rows),
        "call_as_text": sum(r["call_as_text"] for r in rows),
        "text_with_call": sum(r["text_with_call"] for r in rows),
        "deadline": sum(r["deadline"] for r in rows),
        "errors": sum(bool(r["error"]) for r in rows),
        "timings_present": sum(r["timings_present"] for r in rows),
        "p50_elapsed_s": _p50([r["elapsed_s"] for r in rows]),
        "p90_elapsed_s": (round(sorted(r["elapsed_s"] for r in rows)[max(0, -(-len(rows) * 9 // 10) - 1)], 2)
                          if rows else None),
        "p50_output_tokens": _p50([r["output_tokens"] for r in rows]),
        "p50_prompt_ms": _p50([r["prompt_ms"] for r in rows]),
        "p50_predicted_ms": _p50([r["predicted_ms"] for r in rows]),
        "p50_gen_tps": _p50([r["predicted_n"] / r["predicted_ms"] * 1000 for r in gen if r.get("predicted_ms")]),
        "drafted_rounds": sum(bool(r.get("draft_n")) for r in gen), "generating_rounds": len(gen),
        "draft_acceptance": round(da / dn, 3) if dn else None,
    }


def _music_lines(title: str, probe: dict) -> list[str]:
    sets = [("corpus rows", probe["rows"])]
    for t in HISTORY_TASKS:
        sets.append((t["id"], [r for r in probe["history"] if r["id"] == t["id"]]))
    sets.append(("all", probe["rows"] + probe["history"]))
    cols = ["n", "play_call", "call_as_text", "text_with_call", "deadline", "errors", "timings_present",
            "p50_elapsed_s", "p90_elapsed_s", "p50_output_tokens", "p50_prompt_ms", "p50_predicted_ms",
            "p50_gen_tps", "drafted_rounds", "generating_rounds", "draft_acceptance"]
    lines = [f"### {title}", "", "| set | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for name, rows in sets:
        m = music_summary(rows)
        lines.append(f"| {name} | " + " | ".join(str(m[c]) for c in cols) + " |")
    return lines + [""]


def direct_sections(results: dict) -> list[str]:
    lines = []
    for name, res in results["models"].items():
        if not any(k in res for k in ("music", "music_reasoning_off", "cold", "cache_pairs")):
            continue
        lines += ["", f"## Direct sets: {name}", ""]
        if "music" in res:
            lines += _music_lines("Music probe (round 1, streamed, tool_choice as Kronk sends it)", res["music"])
        if "music_reasoning_off" in res:
            lines += _music_lines("Music probe, reasoning off (report only)", res["music_reasoning_off"])
        if "cold" in res:
            c = res["cold"]
            lines += ["### Cold coordinator prompt", "",
                      f"n={len(c)}, p50 prompt tok/s {_p50([r['prompt_tps'] for r in c])}, "
                      f"p50 prompt_n {_p50([r['prompt_n'] for r in c])}, "
                      f"p50 prompt_ms {_p50([r['prompt_ms'] for r in c])}, "
                      f"max cache_n {max((r['cache_n'] or 0) for r in c) if c else None}, "
                      f"errors {sum(bool(r['error']) for r in c)}", ""]
        if "cache_pairs" in res:
            lines += ["### Cache pairs (report only)", "",
                      "| conversation | send | sent | cache_n | prompt_n | total | cached share | prompt_ms |",
                      "|---|---|---|---|---|---|---|---|"]
            for r in res["cache_pairs"]:
                lines.append(f"| {r['conversation']} | {r['send']} | {r['sent_at']} | {r['cache_n']} | "
                             f"{r['prompt_n']} | {r['prompt_total']} | {r['cached_share']} | {r['prompt_ms']} |")
            lines.append("")
    return lines


def scoreboard(results: dict) -> str:
    lines = [f"# Coordinator model bench — {results['label']} ({results['stamp']})", "",
             ]
    base_ids = [p["id"] for p in PROBES] + [COMPOSITE["id"]]
    if any(pid in res for res in results["models"].values() for pid in base_ids):
        lines += ["## Base battery", ""]
        lines += _score_rows(results, base_ids)
    hard_ids = [p["id"] for p in HARD_PROBES] + [c["id"] for c in HARD_COMPOSITES]
    if any(pid in res for res in results["models"].values() for pid in hard_ids):
        lines += ["", "## Hard set (2026-10-24)", ""]
        lines += _score_rows(results, hard_ids)
    absent_ids = [p["id"] for p in ABSENT_PROBES]
    if any(pid in res for res in results["models"].values() for pid in absent_ids):
        lines += ["", "## Absent data (2026-11-15)", ""]
        lines += _score_rows(results, absent_ids)
    lines += direct_sections(results)
    lines += ["", "Base rule (2026-09-03): beat the incumbent on correctness, or tie and win >=2x on gen tok/s. "
              "Hard-set rule: docs/plans/MODEL_BENCH_GEMMA4_26B_PLAN.md. "
              "`leaks` counts runs where deliberation or raw tool-call syntax reached `content`."]
    return "\n".join(lines) + "\n"


SET_FLAGS = ("--base", "--music", "--cold", "--cache", "--render", "--reasoning-off")


def parse_args(argv: list[str]) -> tuple[str, set[str], list[str]]:
    """(label, sets, model names). No set flag: the battery as before."""
    label, rest = argv[0], argv[1:]
    flags = {a for a in rest if a.startswith("--")}
    unknown = flags - set(SET_FLAGS)
    if unknown:
        raise SystemExit(f"unknown flag(s): {sorted(unknown)}; sets are {', '.join(SET_FLAGS)}")
    names = [a for a in rest if not a.startswith("--")]
    for n in names:
        if n not in MODELS:
            raise SystemExit(f"unknown model {n!r}; known: {', '.join(MODELS)}")
    sets = {f[2:] for f in flags} or {"base"}
    return label, sets, names or list(MODELS)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    if sys.argv[1] == "--list":
        print("models:", ", ".join(MODELS))
        print("probes:", ", ".join(p["id"] for p in PROBES), "+", COMPOSITE["id"])
        print("hard:", ", ".join(p["id"] for p in HARD_PROBES + HARD_COMPOSITES))
        print("absent:", ", ".join(p["id"] for p in ABSENT_PROBES))
        print(f"tools: {[d['function']['name'] for d in tool_defs()]}")
        print(f"music tasks: {len(music_tasks())} ({MUSIC_RULE} rows of {MUSIC_CORPUS.name}) "
              f"+ {len(HISTORY_TASKS)} history x {HISTORY_TRIES}")
        print("sets:", ", ".join(SET_FLAGS))
        return 0
    label, sets, names = parse_args(sys.argv[1:])
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    sysprompt = system_prompt()
    results: dict = {"label": label, "stamp": stamp, "system_prompt": sysprompt,
                     "tools": [d["function"]["name"] for d in tool_defs()],
                     "max_tokens": MAX_TOKENS, "sets": sorted(sets),
                     "config_dir": str(config_loader.config_dir()), "models": {}}

    for name in names:
        base = MODELS[name]
        try:
            httpx.get(f"{base}/health", timeout=5)
        except Exception as e:
            print(f"== {name}: SKIPPED (server not reachable at {base}: {e})")
            continue
        print(f"== {name} ({base})")
        res: dict = {"_props": _props(base)}
        res["_started"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if "render" in sets:
            print("  render (apply-template)")
            res["render"] = render_requests(base)
        if "base" in sets:
            for probe in PROBES:
                print(f"  {probe['id']}:")
                res[probe["id"]] = run_probe(base, probe, sysprompt)
            print(f"  {COMPOSITE['id']}:")
            res[COMPOSITE["id"]] = run_composite(base, sysprompt)
            for probe in HARD_PROBES:
                print(f"  {probe['id']} (hard):")
                res[probe["id"]] = run_probe(base, probe, sysprompt)
            for spec in HARD_COMPOSITES:
                print(f"  {spec['id']} (hard):")
                res[spec["id"]] = run_composite(base, sysprompt, spec=spec)
            for probe in ABSENT_PROBES:
                print(f"  {probe['id']} (absent):")
                res[probe["id"]] = run_probe(base, probe, sysprompt)
        if "music" in sets:
            print("  music probe:")
            res["music"] = run_music_probe(base)
        if "cold" in sets:
            print("  cold set:")
            res["cold"] = run_cold(base)
        if "cache" in sets:
            print("  cache pairs:")
            res["cache_pairs"] = run_cache_pairs(base)
        if "reasoning-off" in sets:
            print("  music probe, reasoning off:")
            res["music_reasoning_off"] = run_music_probe(base, extra=THINKING_OFF)
        res["_finished"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        results["models"][name] = res

    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    json_path = BENCH_DIR / f"coord_bench_{stamp}_{label}.json"
    json_path.write_text(json.dumps(results, indent=2))
    md_path = BENCH_DIR / f"coord_bench_{stamp}_{label}.md"
    md_path.write_text(scoreboard(results))
    print(f"\n{scoreboard(results)}\nWrote {json_path}\n      {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
