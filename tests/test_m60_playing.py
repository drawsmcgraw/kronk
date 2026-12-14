"""Work item M60: every coordinator and home-agent request carries one live
line of what each speaker is playing, and a station track is described as a
track on that station (docs/sprint/M60-criteria.md).

Covers, offline (no socket: stubbed HA, Music Assistant, model and
tool_service):
  - criterion 1, the line: GET /music/playing for a fixed set of player
    states (a Pandora station from an MA queue, a paused album, an idle
    player, an unavailable one, a Shield playing `source: disney+`), none
    playing, a failed read; which agents' runs carry it in the time message
    (coordinator and home, home pinned directly included; not music,
    research, coding, devops, assistant or Talkie); one read for a request
    that runs the coordinator and then home; the span attributes;
  - criterion 2, the description: the station sentence, a failed and a
    hanging station read (today's sentence, in time), an album source, a
    track played alone, a library album and a /radio/ station unchanged;
    GET /music/playing and POST /music/now_playing agree.
The incident: docs/incidents/INVESTIGATION_2026-12-13_now_playing_wrong.md.
"""
import asyncio
import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import agents
import telemetry
import tool_service.main as ts

pytestmark = [pytest.mark.usefixtures("no_network"), pytest.mark.playing_read]

KITCHEN = "media_player.home_assistant_voice_0ac919_pe_01"
OFFICE = "media_player.satellite1_d8d1bc"
BASEMENT = "media_player.home_assistant_voice_0ab117"
SONOS = "media_player.sonos_move_derp_2"
SHIELD = "media_player.upper_shield_2"
MAQ = "Music Assistant Queue"      # HA's `source` for a player on Music Assistant's queue


def _tp(entity, name, area, state):
    return {"entity_id": entity, "name": name, "area": area, "state": state, "type": "player",
            "device_key": ""}


# The template's view (state per player), then each player's full HA state.
TEMPLATE = [
    _tp(KITCHEN, "Home Assistant Voice 0ac919", "Kitchen", "playing"),
    _tp(OFFICE, "Satellite1 d8d1bc", "Office", "paused"),
    _tp(BASEMENT, "Home Assistant Voice 0ab117", "Basement Theater", "idle"),
    _tp(SONOS, "Sonos Move Derp", None, "unavailable"),
    _tp(SHIELD, "Upper Shield", "Living Room", "playing"),
]
STATES = {
    KITCHEN: {"state": "playing", "attributes": {
        "media_title": "Les professionnels", "media_artist": "Air",
        "media_album_name": "Premiers Symptômes", "media_content_id": "pandora://track/TR:30525021",
        "source": MAQ, "app_id": "music_assistant", "active_queue": "up20f83b0ac919"}},
    OFFICE: {"state": "paused", "attributes": {
        "media_title": "Dusk to Dawn", "media_artist": "Emancipator",
        "media_album_name": "Soon It Will Be Cold Enough",
        "media_content_id": "ytmusic--kGmHoQDn://track/abc123",
        "source": MAQ, "app_id": "music_assistant", "active_queue": "up14c19fd8d1bc"}},
    BASEMENT: {"state": "idle", "attributes": {"source": MAQ, "active_queue": "up20f83b0ab117"}},
    SONOS: {"state": "unavailable", "attributes": {}},
    # A TV app on the Shield's Music Assistant entity (M60 review B1).
    SHIELD: {"state": "playing", "attributes": {
        "media_title": "Bluey", "source": "disney+", "app_id": "disney+"}},
}


def _radio(name, uri="library://radio/302"):
    return {"name": name, "uri": uri, "media_type": "radio", "provider": "library"}


QUEUES = {
    "up20f83b0ac919": {"queue_id": "up20f83b0ac919", "state": "playing", "radio_source": [],
                       "sources": [_radio("Groove Armada Radio")]},
    "up14c19fd8d1bc": {"queue_id": "up14c19fd8d1bc", "state": "paused",
                       "sources": [{"name": "Soon It Will Be Cold Enough", "media_type": "album",
                                    "uri": "ytmusic--kGmHoQDn://album/x"}]},
}

KITCHEN_SENTENCE = ("Playing: Les professionnels by Air, on Groove Armada Radio, "
                    "on the Kitchen speaker, from Pandora.")
KITCHEN_TODAY = ("Playing: Les professionnels by Air, from the album Premiers Symptômes "
                 "on the Kitchen speaker, from Pandora.")
OFFICE_SENTENCE = ("Paused: Dusk to Dawn by Emancipator, from the album Soon It Will Be Cold Enough "
                   "on the Office speaker, from YouTube Music.")
LINE = KITCHEN_SENTENCE + " " + OFFICE_SENTENCE


class _Resp:
    def __init__(self, body, status_code=200):
        self._body, self.status_code, self.text = body, status_code, json.dumps(body)

    def json(self):
        return self._body


class FakeHA:
    """httpx stand-in for tool_service's HA reads; records the entities read."""
    template = TEMPLATE
    states = STATES
    reads: list = []

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        assert url.endswith("/api/template")
        return _Resp({"players": FakeHA.template, "origin_key": "", "areas": ["Kitchen", "Office"]})

    async def get(self, url, headers=None):
        entity = url.rsplit("/", 1)[1]
        FakeHA.reads.append(entity)
        return _Resp(FakeHA.states[entity])


class FakeMA:
    """ts.ma_read stand-in: answers player_queues/get from QUEUES, or fails
    or hangs when told; records the commands."""

    def __init__(self, queues=QUEUES, fail=None, hang=False):
        self.queues, self.fail, self.hang, self.calls = queues, fail, hang, []

    async def __call__(self, command, _timeout=20, **args):
        assert command in ts.MA_READ_COMMANDS
        self.calls.append((command, args))
        if self.hang:
            await asyncio.sleep(10)
        if self.fail:
            raise self.fail
        return self.queues.get(args.get("queue_id"), {"sources": []})


@pytest.fixture
def ha():
    FakeHA.template, FakeHA.states, FakeHA.reads = TEMPLATE, dict(STATES), []
    with patch.object(ts.httpx, "AsyncClient", FakeHA), patch.object(ts, "HA_TOKEN", "t"), \
         patch.object(ts, "MUSIC_DEFAULT_PLAYER", KITCHEN):
        yield FakeHA


def _playing(ma):
    with patch.object(ts, "ma_read", ma):
        r = TestClient(ts.app).get("/music/playing")
    assert r.status_code == 200, r.text
    return r.json()


# ── criterion 1: the line, from tool_service ────────────────────────────────

def test_the_line_is_exact_and_lists_only_ma_queue_players(ha):
    ma = FakeMA()
    body = _playing(ma)
    assert body["line"] == LINE
    assert [p["entity_id"] for p in body["players"]] == [KITCHEN, OFFICE]
    assert [(p["label"], p["station"]) for p in body["players"]] == [
        ("the Kitchen speaker", "Groove Armada Radio"), ("the Office speaker", None)]
    # Idle and unavailable players are never read; the Shield is read and left out.
    assert sorted(ha.reads) == sorted([KITCHEN, OFFICE, SHIELD])
    # Music Assistant is asked only for the listed players' queues.
    assert sorted(a["queue_id"] for _, a in ma.calls) == ["up14c19fd8d1bc", "up20f83b0ac919"]
    assert "Bluey" not in json.dumps(body) and "Shield" not in body["line"]


def test_nothing_playing_gives_the_sentence_and_no_ma_call(ha):
    ha.template = [dict(p, state="idle") for p in TEMPLATE]
    ma = FakeMA()
    body = _playing(ma)
    assert body == {"players": [], "line": "Nothing is playing on any speaker."}
    assert ma.calls == [] and ha.reads == []


def test_only_the_tv_playing_is_nothing_playing(ha):
    ha.template = [dict(p, state="playing" if p["entity_id"] == SHIELD else "idle") for p in TEMPLATE]
    ma = FakeMA()
    assert _playing(ma)["line"] == "Nothing is playing on any speaker." and ma.calls == []


def test_a_player_with_no_room_is_labelled_by_name(ha):
    ha.template = [_tp(SONOS, "Sonos Move Derp", None, "playing")]
    ha.states = {SONOS: {"state": "playing", "attributes": dict(STATES[OFFICE]["attributes"],
                                                                 active_queue="RINCON_X")}}
    body = _playing(FakeMA())
    assert body["line"].startswith("Playing: Dusk to Dawn by Emancipator, from the album "
                                   "Soon It Will Be Cold Enough on the Sonos Move Derp speaker")


# ── criterion 1: the line, in the runs ──────────────────────────────────────

_FROZEN = datetime(2026, 11, 16, 14, 5, 0, tzinfo=timezone.utc)
TIME = "[The local time is 9:05 AM EST.]"
TIME_WITH_LINE = "[The local time is 9:05 AM EST. " + LINE + "]"
NOTHING = "Nothing is playing on any speaker."


class FakeToolService:
    """httpx stand-in for the orchestrator's reads of tool_service:
    /music/playing answers `answer` (a body, an int status, an exception or
    "hang"); everything else 503s (weather, speaker list)."""

    def __init__(self, answer):
        self.answer, self.playing_gets = answer, 0

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, *a, **kw):
        if not url.endswith("/music/playing"):
            return _Resp({}, 503)
        self.playing_gets += 1
        if self.answer == "hang":
            await asyncio.sleep(10)
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, int):
            return _Resp({"detail": "no"}, self.answer)
        return _Resp(self.answer)

    async def post(self, url, json=None, **kw):
        return _Resp({"detail": "Done."})


class Model:
    """llm.stream stand-in: one scripted round per call (text, or a list of
    tool calls), recording each call's messages."""

    def __init__(self, *rounds):
        self.rounds, self.calls = list(rounds), []

    def __call__(self, messages, model, tools_arg=None, **kw):
        self.calls.append(json.loads(json.dumps(messages)))
        r = self.rounds.pop(0) if self.rounds else "ok"

        async def gen():
            if isinstance(r, str):
                yield {"token": r}
            else:
                yield {"tool_calls": r}
            yield {"timings": {"prompt_n": 10, "cache_n": 0, "predicted_n": 5}}
        return gen()


def _time_messages(model):
    """The time message of every LLM call (the system message before the request)."""
    return [c[-2]["content"] for c in model.calls]


def _patches(model, svc):
    return [patch("agents.llm.stream", new=model), patch("agents.metrics.record"),
            patch("agents.httpx.AsyncClient", new=svc), patch.object(agents, "_utc_now", lambda: _FROZEN),
            patch.dict(os.environ, {"KRONK_TZ": "America/New_York"})]


def _run(agent, model, svc, **kw):
    async def go():
        ps = _patches(model, svc)
        for p in ps:
            p.start()
        try:
            return [ev async for ev in agents.run_stream(agent, "what's playing?", [], **kw)]
        finally:
            for p in reversed(ps):
                p.stop()
    return asyncio.run(go())


BODY = {"players": [{"label": "the Kitchen speaker"}, {"label": "the Office speaker"}], "line": LINE}


@pytest.mark.parametrize("name", ["coordinator", "home"])
def test_coordinator_and_home_carry_the_line_in_the_time_message(name):
    agent = agents.COORDINATOR if name == "coordinator" else agents.AGENTS["home"]
    assert agent.playing_line is True
    model, svc = Model("ok"), FakeToolService(BODY)
    _run(agent, model, svc)
    assert _time_messages(model) == [TIME_WITH_LINE]
    assert model.calls[0][-1] == {"role": "user", "content": "what's playing?"}
    assert LINE not in model.calls[0][0]["content"]          # the system text is unchanged
    assert svc.playing_gets == 1


def test_home_pinned_directly_carries_it():
    model, svc = Model("ok"), FakeToolService(BODY)
    _run(agents.AGENTS["home"], model, svc, allow_escalation=True)
    assert _time_messages(model) == [TIME_WITH_LINE]


# Music carries it since M61-step3, read with its facts (tests/test_m61s3_facts.py).
@pytest.mark.parametrize("name", ["research", "coding", "devops", "assistant", "talkie"])
def test_other_agents_never_read_it(name):
    agent = agents.AGENTS[name]
    assert agent.playing_line is False
    model, svc = Model("ok"), FakeToolService(BODY)
    _run(agent, model, svc)
    assert svc.playing_gets == 0 and LINE not in json.dumps(model.calls)
    assert _time_messages(model) == [TIME]


def test_none_playing_gives_the_nothing_sentence():
    model = Model("ok")
    _run(agents.COORDINATOR, model, FakeToolService({"players": [], "line": NOTHING}))
    assert _time_messages(model) == ["[The local time is 9:05 AM EST. " + NOTHING + "]"]


@pytest.mark.parametrize("answer", [503, ConnectionError("refused"), {"players": []}, "hang"])
def test_a_failed_read_gives_no_line_and_a_warning(answer, caplog):
    caplog.set_level(logging.WARNING, logger="agents")
    model = Model("ok")
    t0 = time.monotonic()
    with patch.object(agents, "PLAYING_TIMEOUT_S", 0.05):
        _run(agents.COORDINATOR, model, FakeToolService(answer))
    assert time.monotonic() - t0 < 2
    assert _time_messages(model) == [TIME]
    assert any("what the speakers play is unavailable" in r.getMessage() for r in caplog.records)


def test_the_read_is_bounded_at_one_second():
    assert agents.PLAYING_TIMEOUT_S == 1.0
    assert ts.MA_STATION_READ_TIMEOUT_S == 0.3


# ── one read per request, through the pipeline ──────────────────────────────

def _call(name, args, cid="c1"):
    return {"id": cid, "function": {"name": name, "arguments": args}}


def _pipeline(route, model, svc):
    import main

    async def classify(text, history):
        return route

    async def go():
        ps = _patches(model, svc) + [patch.object(main.routing, "classify", new=classify),
                                     patch.object(main, "new_request_id", new=lambda: "m60rid")]
        for p in ps:
            p.start()
        try:
            async for _ in main._run_pipeline("what's playing in the kitchen?", [],
                                              said="what's playing in the kitchen?", voice=False,
                                              transport="test", pipeline_name="pipeline.test"):
                pass
        finally:
            for p in reversed(ps):
                p.stop()
    asyncio.run(go())


@pytest.fixture
def spans():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    telemetry.enable_for_tests(exporter)
    try:
        yield exporter
    finally:
        telemetry.ENABLED = False


def test_coordinator_then_home_reads_once_and_both_carry_it(spans):
    # The coordinator asks home; home answers; the coordinator answers.
    model = Model([_call("ask_home", {"query": "What is playing on the Kitchen speaker?"})],
                  "It is Air.", "Air is playing.")
    svc = FakeToolService(BODY)
    _pipeline("direct", model, svc)
    assert svc.playing_gets == 1
    assert len(model.calls) == 3
    assert [c[-2]["content"] for c in model.calls[:2]] == [TIME_WITH_LINE, TIME_WITH_LINE]
    got = {s.name: dict(s.attributes) for s in spans.get_finished_spans() if s.name.startswith("agent.")}
    coord, home = got["agent.coordinator"], got["agent.home"]
    assert (coord["kronk.playing"], coord["kronk.playing_count"]) == ("built", 2)
    assert isinstance(coord["kronk.playing_ms"], int) and "kronk.playing_reused" not in coord
    assert (home["kronk.playing"], home["kronk.playing_count"], home["kronk.playing_reused"]) == ("built", 2, True)
    assert "kronk.playing_ms" not in home


def test_home_pinned_through_the_pipeline_carries_it(spans):
    model, svc = Model("It is Air."), FakeToolService({"players": [], "line": NOTHING})
    _pipeline("home", model, svc)
    assert svc.playing_gets == 1
    assert model.calls[0][-2]["content"] == "[The local time is 9:05 AM EST. " + NOTHING + "]"
    home = next(dict(s.attributes) for s in spans.get_finished_spans() if s.name == "agent.home")
    assert (home["kronk.playing"], home["kronk.playing_count"]) == ("none", 0)


def test_a_failed_read_is_on_the_span(spans):
    model, svc = Model("ok"), FakeToolService(503)
    _pipeline("direct", model, svc)
    coord = next(dict(s.attributes) for s in spans.get_finished_spans() if s.name == "agent.coordinator")
    assert (coord["kronk.playing"], coord["kronk.playing_count"]) == ("failed", 0)


def test_each_request_reads_again():
    svc = FakeToolService(BODY)
    _pipeline("direct", Model("ok"), svc)
    _pipeline("direct", Model("ok"), svc)
    assert svc.playing_gets == 2


# ── criterion 2: the description ────────────────────────────────────────────

def test_the_station_sentence_names_the_station_and_no_album():
    s = STATES[KITCHEN]
    assert ts.describe_playing(s, "the Kitchen speaker", "Groove Armada Radio") == KITCHEN_SENTENCE
    assert ts.describe_playing(s, "the Kitchen speaker") == KITCHEN_TODAY
    paused = dict(s, state="paused")
    assert ts.describe_playing(paused, "the Kitchen speaker", "Groove Armada Radio") == \
        "Paused: Les professionnels by Air, on Groove Armada Radio, on the Kitchen speaker, from Pandora."


def test_a_library_album_and_a_radio_station_keep_todays_sentences():
    album = {"state": "playing", "attributes": {
        "media_title": "Time", "media_artist": "Pink Floyd", "media_album_name": "The Division Bell",
        "media_content_id": "library://track/12"}}
    assert ts.describe_playing(album, "the Kitchen speaker") == \
        "Playing: Time by Pink Floyd, from the album The Division Bell on the Kitchen speaker, from your library."
    radio = {"state": "playing", "attributes": {
        "media_title": "Zankyosanka", "media_artist": "Aimer", "media_album_name": "Anime Pop",
        "media_content_id": "library://radio/15"}}
    today = "Playing: Zankyosanka by Aimer, on the Anime Pop station, on the Kitchen speaker."
    assert ts.describe_playing(radio, "the Kitchen speaker") == today
    assert ts.describe_playing(radio, "the Kitchen speaker", "Anime Pop") == today


@pytest.mark.parametrize("sources,want", [
    ([_radio("Groove Armada Radio")], "Groove Armada Radio"),
    ([{"name": "SEA MONSTER", "media_type": "album"}], None),            # an album source
    ([{"name": "Les professionnels", "media_type": "track"}], None),     # a track played alone
    ([_radio("A"), _radio("B")], None),                                  # not exactly one
    ([], None),
    ([_radio("")], None),
])
def test_the_station_is_one_radio_source_only(sources, want):
    assert ts.queue_station_name({"sources": sources}) == want
    assert ts.queue_station_name(None) is None


def test_the_station_read_is_a_read_command():
    assert "player_queues/get" in ts.MA_READ_COMMANDS
    assert ts.MA_QUEUE_SOURCE == MAQ


def test_a_failed_station_read_gives_todays_sentence(ha, caplog):
    caplog.set_level(logging.WARNING)
    body = _playing(FakeMA(fail=ts.MAError("Music Assistant is unreachable (OSError).")))
    assert body["line"] == KITCHEN_TODAY + " " + OFFICE_SENTENCE
    assert [p["station_read"] for p in body["players"]] == ["failed", "failed"]
    assert any("described without the station" in r.getMessage() for r in caplog.records)


def test_a_hanging_station_read_gives_todays_sentence_in_time(ha, caplog):
    caplog.set_level(logging.WARNING)
    t0 = time.monotonic()
    body = _playing(FakeMA(hang=True))
    took = time.monotonic() - t0
    assert body["line"] == KITCHEN_TODAY + " " + OFFICE_SENTENCE
    assert [p["station_read"] for p in body["players"]] == ["timeout", "timeout"]
    assert took < agents.PLAYING_TIMEOUT_S, f"{took:.2f} s: the line would be dropped"
    assert any("passed 300 ms" in r.getMessage() for r in caplog.records)


def test_a_queue_started_from_an_album_names_no_station(ha):
    ha.template = [_tp(KITCHEN, "Home Assistant Voice 0ac919", "Kitchen", "playing")]
    queues = {"up20f83b0ac919": {"sources": [{"name": "SEA MONSTER", "media_type": "album"}]}}
    assert _playing(FakeMA(queues=queues))["line"] == KITCHEN_TODAY


@pytest.mark.parametrize("ma", [FakeMA(), FakeMA(fail=ts.MAError("down"))])
def test_playing_and_now_playing_give_the_same_sentence(ha, ma):
    playing = _playing(ma)["players"][0]
    with patch.object(ts, "ma_read", ma):
        r = TestClient(ts.app).post("/music/now_playing", json={"player": "kitchen"})
    assert r.status_code == 200
    assert r.json()["player"] == playing["label"] == "the Kitchen speaker"
    assert r.json()["detail"] == playing["detail"]
    assert r.json()["station"] == playing["station"]


def test_now_playing_on_a_tv_app_never_asks_ma(ha):
    ma = FakeMA()
    with patch.object(ts, "ma_read", ma):
        r = TestClient(ts.app).post("/music/now_playing", json={"player": "Upper Shield"})
    assert r.status_code == 200 and r.json()["detail"] == "Playing: Bluey on the Upper Shield speaker."
    assert ma.calls == [] and r.json()["station"] is None


def test_now_playing_span_records_the_station(ha):
    """tool_service's sampler keeps only server-rooted traces and the test
    app is not instrumented, so the span is recorded through a stand-in."""
    recorded = []

    @contextmanager
    def span(name, **attrs):
        rec = dict(attrs, name=name)
        recorded.append(rec)

        class S:
            def set(self, **kw):
                rec.update(kw)
        yield S()

    for ma, named, read in [(FakeMA(), True, "named"), (FakeMA(fail=ts.MAError("down")), False, "failed")]:
        recorded.clear()
        with patch.object(ts, "ma_read", ma), patch.object(ts.telemetry, "span", span):
            TestClient(ts.app).post("/music/now_playing", json={"player": "kitchen"})
        sp = next(r for r in recorded if r["name"] == "music.now_playing")
        assert (sp["music.station_named"], sp["music.station_read"]) == (named, read)
