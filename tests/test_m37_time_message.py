"""Work item M37: the clock moves to the end of the prompt.

The time of day was in kronk_facts(), at about token 900 of 4,000 of every
system text, so a request a minute after the last one re-evaluated the rest
of the system text and every tool definition. Now:

- kronk_facts() states the date and no time of day;
- the time is a system message of its own, "[The local time is 4:02 PM
  EST.]", inserted once by run_stream after the history and just before the
  request, from the run's one reading of the clock;
- the weather block states its fetch time of day, not its age in minutes.

Criterion 1 as the ruling rewords it (docs/sprint/M37-criteria.md): for the
coordinator, a pinned specialist and a delegated specialist the system text
holds the date and no time of day; the time message is second to last on
the first round and still there on later rounds; one instant gives both
(2026-11-28 04:59:59.9 UTC); Talkie's run gets it. The pipeline and agent
spans, the session store, the router's input and the `request` event hold
the request text; the generation span records what the model was sent, the
time message included.
"""
import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

os.environ.setdefault("LLM_SERVICE_URL", "http://fake-llm:8002")
os.environ.setdefault("TOOL_SERVICE_URL", "http://fake-tools:8003")

import agents  # noqa: E402
import origin  # noqa: E402
import routing  # noqa: E402
import telemetry  # noqa: E402
from tests.test_direct_dispatch import FakeToolService, client, send  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("no_network")


def _utc(*a, **kw):
    return datetime(*a, tzinfo=timezone.utc, **kw)


# 2026-11-16 09:05 EST, as the M21 pins.
NOW = _utc(2026, 11, 16, 14, 5)
DATE = "- Today is Monday, November 16, 2026.\n"
TIME = {"role": "system", "content": "[The local time is 9:05 AM EST.]"}
# A time of day anywhere in a text.
CLOCK = re.compile(r"\b\d{1,2}:\d{2} [AP]M\b")

_WEATHER = {"age_s": 600, "fetched_at": NOW.timestamp() - 600, "location": "Laurel, MD",
            "summary": "Today: sunny, high 61F, low 40F."}


class _Weather:
    """httpx.AsyncClient stand-in for tool_service's /weather/cached."""
    body: dict | None = None

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, *a, **kw):
        class R:
            pass
        r = R()
        body = _Weather.body
        r.status_code = 200 if body is not None and url.endswith("/weather/cached") else 503
        r.json = lambda: dict(body or {})
        return r


class _Model:
    """llm.stream stand-in: records every call's messages; answers with a
    token, or with `rounds` tool calls to a tool no agent offers (rejected
    without running) before the answer."""

    def __init__(self, rounds=0):
        self.calls = []
        self.rounds = rounds

    async def stream(self, messages, model, tools=None, **kw):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "tools": tools})
        if tools and len(self.calls) <= self.rounds:
            yield {"tool_calls": [{"id": f"c{len(self.calls)}", "function": {
                "name": "no_such_tool", "arguments": {"n": len(self.calls)}}}]}
        else:
            yield {"token": "ok"}
        yield {"usage": {}}


def _run(agent, task="pinned task", *, history=None, escalation=False, now=NOW,
         weather=None, rounds=0, delegated=False):
    """One run_stream (or run_delegated) with the clock frozen; returns the
    calls the model got and how many times the clock was read."""
    model = _Model(rounds)
    reads = []

    def clock():
        reads.append(1)
        return now(len(reads)) if callable(now) else now

    _Weather.body = weather

    async def go():
        if delegated:
            await agents.run_delegated(agent, task, [])
            return
        async for _ in agents.run_stream(agent, task, [], history_messages=history,
                                         allow_escalation=escalation):
            pass

    with patch("agents.llm.stream", new=model.stream), \
         patch("agents.metrics.record", new=lambda **kw: None), \
         patch("agents.httpx.AsyncClient", new=_Weather), \
         patch.object(agents, "_utc_now", clock), \
         patch.dict(os.environ, {"LOCATION": "Laurel, MD", "KRONK_TZ": "America/New_York"}):
        asyncio.run(go())
    return model.calls, len(reads)


HISTORY = [{"role": "user", "content": "what's on the list"},
           {"role": "assistant", "content": "Milk and eggs."}]


# ── The three callers: date in the system text, time just before the request ─

@pytest.mark.parametrize("who", ["coordinator", "pinned", "delegated"])
def test_system_text_has_the_date_and_the_time_is_second_to_last(who):
    if who == "coordinator":
        calls, _ = _run(agents.COORDINATOR, history=HISTORY)
        before = HISTORY
    elif who == "pinned":
        calls, _ = _run(agents.AGENTS["home"], history=HISTORY, escalation=True)
        before = HISTORY
    else:
        calls, _ = _run(agents.AGENTS["home"], delegated=True)
        before = []
    msgs = calls[0]["messages"]
    system = msgs[0]["content"]
    assert DATE in system
    assert "local time" not in system and not CLOCK.search(system)
    assert msgs[1:] == before + [TIME, {"role": "user", "content": "pinned task"}]


@pytest.mark.parametrize("agent", ["coordinator", "home"])
def test_with_weather_the_only_time_of_day_in_the_system_text_is_the_fetch_time(agent):
    a = agents.COORDINATOR if agent == "coordinator" else agents.AGENTS["home"]
    # The coordinator's block is main.py's to add; home adds its own.
    if agent == "coordinator":
        _Weather.body = _WEATHER
        with patch("agents.httpx.AsyncClient", new=_Weather), \
             patch.object(agents, "_utc_now", lambda: NOW), \
             patch.dict(os.environ, {"KRONK_TZ": "America/New_York"}):
            block = asyncio.run(agents.weather_context())
        model = _Model()
        with patch("agents.llm.stream", new=model.stream), \
             patch("agents.metrics.record", new=lambda **kw: None), \
             patch.object(agents, "_utc_now", lambda: NOW), \
             patch.dict(os.environ, {"KRONK_TZ": "America/New_York"}):
            async def go():
                async for _ in agents.run_stream(a, "pinned task", [], system_extra=block):
                    pass
            asyncio.run(go())
        calls = model.calls
    else:
        calls, _ = _run(a, weather=_WEATHER)
    system = calls[0]["messages"][0]["content"]
    assert "fetched at 8:55 AM EST — " in system
    assert CLOCK.findall(system) == ["8:55 AM"]
    assert "minutes ago" not in system
    assert calls[0]["messages"][-2] == TIME


def test_the_time_message_stays_put_on_later_rounds_and_is_sent_once():
    """Tool rounds append after the request; the forced final round reuses
    the list. The time message is in every call once, just before the
    request."""
    home = agents.AGENTS["home"]
    _, max_rounds = agents.prompt_and_rounds(home)
    calls, reads = _run(home, history=HISTORY, escalation=True, rounds=max_rounds)
    assert len(calls) == max_rounds + 1          # every tool round, then the forced answer
    assert calls[-1]["tools"] is None
    k = 1 + len(HISTORY)
    for c in calls:
        msgs = c["messages"]
        assert msgs[k] == TIME
        assert msgs[k + 1] == {"role": "user", "content": "pinned task"}
        assert [m for m in msgs if m == TIME] == [TIME]
        assert msgs[0] == calls[0]["messages"][0]
    assert reads == 1
    assert calls[1]["messages"][k + 2]["role"] == "assistant"   # round 2 has round 1 after


def test_talkies_run_gets_the_time_message():
    calls, _ = _run(agents.AGENTS["talkie"], "what time is it")
    msgs = calls[0]["messages"]
    assert [m["role"] for m in msgs] == ["system", "system", "user"]
    assert msgs[1] == TIME
    assert DATE in msgs[0]["content"] and not CLOCK.search(msgs[0]["content"])


# ── One instant per run ───────────────────────────────────────────────────────

def test_one_instant_gives_the_date_and_the_time_at_midnight():
    """The clock read at 04:59:59.9 UTC (11:59 PM Friday EST); a second read
    would be past midnight. The run states Friday and 11:59 PM, from one read."""
    first = _utc(2026, 11, 28, 4, 59, 59, 900000)
    after = _utc(2026, 11, 28, 5, 0, 0)
    calls, reads = _run(agents.AGENTS["home"], weather=_WEATHER,
                        now=lambda n: first if n == 1 else after)
    msgs = calls[0]["messages"]
    assert "- Today is Friday, November 27, 2026.\n" in msgs[0]["content"]
    assert msgs[-2] == {"role": "system", "content": "[The local time is 11:59 PM EST.]"}
    assert reads == 1


# ── The cache property: a minute later, only the time message differs ────────

@pytest.mark.parametrize("agent", ["home", "coordinator", "talkie"])
def test_a_minute_later_everything_before_the_time_message_is_the_same(agent):
    a = agents.COORDINATOR if agent == "coordinator" else agents.AGENTS[agent]
    one, _ = _run(a, history=HISTORY, weather=_WEATHER, now=NOW)
    two, _ = _run(a, history=HISTORY, weather=_WEATHER, now=_utc(2026, 11, 16, 14, 6, 30))
    m1, m2 = one[0]["messages"], two[0]["messages"]
    assert m1[:-2] == m2[:-2]
    assert one[0]["tools"] == two[0]["tools"]
    assert m1[-2] == TIME
    assert m2[-2] == {"role": "system", "content": "[The local time is 9:06 AM EST.]"}
    assert m1[-1] == m2[-1]


# ── The weather block's fetch time ────────────────────────────────────────────

def _block(body, now=NOW):
    _Weather.body = body
    with patch("agents.httpx.AsyncClient", new=_Weather), \
         patch.object(agents, "_utc_now", lambda: now), \
         patch.dict(os.environ, {"KRONK_TZ": "America/New_York"}):
        return asyncio.run(agents.weather_context())


def test_weather_block_states_its_fetch_time_of_day():
    block = _block(_WEATHER)
    assert block.startswith("[Weather data for Laurel, MD, fetched at 8:55 AM EST — answer")
    assert block.endswith("\nToday: sunny, high 61F, low 40F.")


def test_weather_block_is_the_same_text_as_the_minutes_pass():
    later = dict(_WEATHER, age_s=_WEATHER["age_s"] + 300)
    assert _block(_WEATHER) == _block(later, _utc(2026, 11, 16, 14, 10))


def test_weather_block_without_fetched_at_uses_the_age():
    body = {k: v for k, v in _WEATHER.items() if k != "fetched_at"}
    assert "fetched at 8:55 AM EST — " in _block(body)


def test_weather_block_fetch_time_is_in_the_house_zone_in_summer():
    t = _utc(2026, 7, 4, 16, 30)
    body = dict(_WEATHER, fetched_at=t.timestamp(), age_s=0)
    assert "fetched at 12:30 PM EDT — " in _block(body, t)


def test_kronk_facts_without_an_instant_reads_the_clock():
    with patch.object(agents, "_utc_now", lambda: NOW), \
         patch.dict(os.environ, {"KRONK_TZ": "America/New_York"}):
        assert DATE in agents.kronk_facts()
        assert agents.time_message() == TIME


def test_settings_shows_the_time_message():
    import settings_view
    rows = {r["name"]: r for r in settings_view.code_text()}
    row = rows["Time message"]
    # M60: {playing}, the speakers' line on the coordinator's and home's runs.
    assert row["text"] == agents.TIME_MESSAGE_TEXT == "[The local time is {clock}.{playing}]"
    assert row["where"] == "orchestrator/agents.py TIME_MESSAGE_TEXT"


# ── Through the pipeline: the request text is unchanged where it is recorded ─

@pytest.fixture
def traced(monkeypatch):
    exp = InMemorySpanExporter()
    telemetry.enable_for_tests(exp)
    monkeypatch.setattr(telemetry, "RECORD_TEXT", True)
    # The generation span's input is the whole message list; long enough
    # here that the time message, at its end, is in the preview.
    monkeypatch.setattr(telemetry, "TEXT_PREVIEW_CHARS", 200_000)
    yield exp
    telemetry.ENABLED = False


SAID = "explain how a heat pump works"     # routing rule default: the coordinator
SAID_HOME = "what's the weather tonight"    # rule weather: home, pinned


@pytest.mark.parametrize("mount", ["message", "api_chat", "voice_api_chat"])
@pytest.mark.parametrize("said", [SAID, SAID_HOME])
def test_the_request_text_is_unchanged_where_it_is_recorded(client, traced, caplog, mount, said):
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = _Model()
    routed = []
    real_classify = routing.classify

    async def classify(text, history):
        routed.append(text)
        return await real_classify(text, history)

    with patch("agents.llm.stream", new=model.stream), \
         patch("tools.httpx.AsyncClient", new=FakeToolService()), \
         patch.object(client.orch.routing, "classify", new=classify):
        send(client, mount, said)

    # The model got the time message just before the request, which is the request.
    msgs = model.calls[0]["messages"]
    assert msgs[-1] == {"role": "user", "content": said}
    assert msgs[-2]["role"] == "system" and msgs[-2]["content"].startswith("[The local time is ")
    assert "local time" not in msgs[0]["content"]

    assert routed == [said]
    spans = traced.get_finished_spans()
    root = next(s for s in spans if s.name.startswith("pipeline."))
    assert root.attributes["kronk.input"] == said
    agent_spans = [s for s in spans if s.name.startswith("agent.")]
    assert [s.name for s in agent_spans] == ["agent.home" if said == SAID_HOME else "agent.coordinator"]
    assert all(s.attributes["kronk.input"] == said for s in agent_spans)
    gens = [s for s in spans if s.attributes.get("kronk.kind") == "generation"]
    assert gens
    sent = json.loads(gens[0].attributes["kronk.input"])
    assert sent == msgs

    req = [json.loads(r.getMessage()) for r in caplog.records
           if r.name == "kronk.events" and '"event": "request"' in r.getMessage()]
    assert req and req[0]["text_preview"] == said[:80]

    if mount == "message":
        stored = client.sessions.window(client.orch.WEBUI_SESSION)
        assert [m["content"] for m in stored if m["role"] == "user"] == [said]
        assert "local time" not in json.dumps(stored)
