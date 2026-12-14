"""Work item M61-step3: the music agent gets the house's music facts
(stations, playlists, recent plays, taste, services), read live on every
run, placed for the prefix cache, failing soft
(docs/sprint/M61-step3-criteria.md).

Offline (no socket: a stubbed tool_service, a stubbed Music Assistant):
  - criterion 2, the prompt: each block where scope 3 puts it; the system
    text byte-equal across runs that differ in time, heard room, playing
    line and recent plays; each block failing alone; everything failing at
    once; the span attributes; no other agent gets the blocks;
  - criterion 3, the route: GET /music/facts' five blocks; one MA read
    failing marks only its block; the 800 ms bound; config/providers never
    asked for values; configured but not loaded reads down; the taste read
    opens the database read-only and creates nothing.
"""
import asyncio
import contextlib
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

import agents
import origin
import telemetry
import tool_service.main as ts
from tool_service import taste
from tests.test_m43_music_agent import MUSIC, PLAYED, Model, _call, _spoken
from tests.test_m56_speaker_list import BLOCK, LISTING

pytestmark = [pytest.mark.facts_read, pytest.mark.playing_read]

HOME = agents.AGENTS["home"]
LINE = "The Kitchen speaker is playing Air by Moon Safari."
LINE_2 = "The Office speaker is paused on Teardrop by Massive Attack."

FACTS = {
    "stations": {"outcome": "built", "count": 4, "items": [
        {"name": "Nujabes Radio", "provider": "Pandora"},
        {"name": "90s, 2000s, Today's Hits Radio", "provider": "Pandora"},
        {"name": "anime pop Radio", "provider": "Pandora"},
        {"name": "Orbital Radio", "provider": "Pandora"}]},
    "playlists": {"outcome": "built", "count": 2, "items": [
        {"name": "Neo soul chill h hop", "provider": "YouTube Music"},
        {"name": "Starred", "provider": "Music Assistant"}]},
    "recent": {"outcome": "built", "count": 2, "items": [
        {"name": "Nujabes Radio", "media_type": "radio", "provider": "library"},
        {"name": "The Division Bell", "media_type": "album", "provider": "library"}]},
    "taste": {"outcome": "built", "count": 4, "love": [], "never": [],
              "genres": {"chill": ["deep house", "downtempo"]},
              "artists": ["Pink Floyd", "Parov Stelar", "Orbital"]},
    "services": {"outcome": "built", "count": 2, "items": [
        {"name": "YouTube Music", "up": False}, {"name": "Pandora", "up": True}]},
    "ms": 12,
}
RECENT_2 = {"outcome": "built", "count": 1, "items": [
    {"name": "Protection", "media_type": "album", "provider": "library"}]}

STATIONS = ("[Radio stations in the house's Music Assistant library, by service]\n"
            "Pandora:\n"
            "90s, 2000s, Today's Hits Radio\n"
            "anime pop Radio\n"
            "Nujabes Radio\n"
            "Orbital Radio")
PLAYLISTS = ("[Playlists in the house's Music Assistant library, by service]\n"
             "Music Assistant:\n"
             "Starred\n"
             "YouTube Music:\n"
             "Neo soul chill h hop")
TASTE = ("[The household's music taste, from its taste file and what Kronk has learned]\n"
         "Loves: none\n"
         "Never picked by Kronk: none\n"
         "Genre word chill: deep house; downtempo\n"
         "Artists Kronk has learned the household likes, most first: Pink Floyd; Parov Stelar; Orbital")
RECENT = ("[What the household asked to play lately, newest first: type, source: name]\n"
          "radio, library: Nujabes Radio\n"
          "album, library: The Division Bell")
SERVICES = "[Music services in Music Assistant]\nUp: Pandora\nDown: YouTube Music"
BLOCKS_TEXT = {"stations": STATIONS, "playlists": PLAYLISTS, "taste": TASTE,
               "recent": RECENT, "services": SERVICES}

KITCHEN = origin.Origin(None, "Kitchen", clause=" in the Kitchen")
OFFICE = origin.Origin(None, "Office", clause=" in the Office")
MORNING = datetime(2026, 11, 16, 14, 5, 0, tzinfo=timezone.utc)       # 9:05 AM EST
AFTERNOON = datetime(2026, 11, 16, 19, 40, 0, tzinfo=timezone.utc)    # 2:40 PM EST, same day


class _Resp:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class Svc:
    """httpx stand-in for tool_service: /music/players, /music/facts and
    /music/playing answer what they are given (a body, an int status, an
    exception, or "hang"); POST /music answers PLAYED."""

    def __init__(self, facts=FACTS, listing=LISTING, line=LINE):
        self.facts, self.listing, self.line = facts, listing, line
        self.gets: list[str] = []
        self.posts: list = []

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, *a, **kw):
        path = "/" + url.split("/", 3)[-1]
        self.gets.append(path)
        answer = {"/music/players": self.listing, "/music/facts": self.facts,
                  "/music/playing": {"players": [{"label": "x"}], "line": self.line} if self.line else 503
                  }.get(path, 503)
        if answer == "hang":
            await asyncio.sleep(10)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return _Resp({"detail": "no"}, answer)
        return _Resp(json.loads(json.dumps(answer)))

    async def post(self, url, json=None, **kw):
        self.posts.append((url.rsplit("/", 1)[-1], json))
        return _Resp(PLAYED[1], PLAYED[0])


def _run(svc, agent=MUSIC, at=MORNING, where=KITCHEN, model=None):
    model = model or Model([_call("play_music", {"query": "Nujabes Radio", "media_type": "radio"})])

    async def go():
        with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=svc), \
                patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)), \
                patch("agents._utc_now", return_value=at):
            with origin.scope(where), _parent():
                return [ev async for ev in agents.run_stream(agent, "play nujabes radio", [])]
    return model, asyncio.run(go())


def _parent():
    """A current span for the run's agent span to hang under (a pipeline's
    root, outside a pipeline); nothing when tracing is off."""
    if not telemetry.ENABLED:
        return contextlib.nullcontext()
    from opentelemetry import trace
    return trace.get_tracer("test").start_as_current_span("test")


def _system(model):
    return model.calls[0]["messages"][0]["content"]


def _time(model):
    return model.calls[0]["messages"][-2]["content"]


@pytest.fixture
def spans():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    telemetry.enable_for_tests(exporter)
    try:
        yield exporter
    finally:
        telemetry.ENABLED = False


def _music_span(spans):
    (s,) = [dict(s.attributes) for s in spans.get_finished_spans() if s.name == "agent.music"]
    return s


# ── criterion 2: each fact in the prompt ────────────────────────────────────

def test_each_block_sits_where_scope_3_puts_it():
    model, ev = _run(Svc())
    system, when = _system(model), _time(model)
    # System text: the speaker block, then stations, playlists, taste.
    assert system.endswith("\n\n".join([BLOCK, STATIONS, PLAYLISTS, TASTE]))
    assert system.index("ambient facts") < system.index(BLOCK)
    # Time message: the time and what plays, the heard room, recent plays, services.
    assert when == ("[The local time is 9:05 AM EST. " + LINE + "]\n"
                    "This request was heard in the Kitchen.\n" + RECENT + "\n" + SERVICES)
    for moving in (LINE, "request was heard", RECENT, SERVICES):
        assert moving not in system
    for fixed in (STATIONS, PLAYLISTS, TASTE):
        assert fixed not in when
    assert _spoken(ev).startswith("Dry run")


def test_the_system_text_is_the_same_bytes_across_time_room_playing_and_recent_plays():
    """Two runs that differ in the time, the heard room, what plays and the
    recent plays: the system text is byte-equal, the time message is not."""
    first, _ = _run(Svc(), at=MORNING, where=KITCHEN)
    other = dict(FACTS, recent=RECENT_2)
    second, _ = _run(Svc(facts=other, line=LINE_2), at=AFTERNOON, where=OFFICE)
    assert _system(first).encode() == _system(second).encode()
    assert _time(first) != _time(second)
    assert "heard in the Office" in _time(second) and "Protection" in _time(second)
    assert _time(second).startswith("[The local time is 2:40 PM EST. " + LINE_2 + "]")


def test_the_same_library_in_another_order_gives_the_same_bytes():
    shuffled = json.loads(json.dumps(FACTS))
    for b in ("stations", "playlists"):
        shuffled[b]["items"].reverse()
    shuffled["services"]["items"].reverse()
    shuffled["taste"]["genres"] = {"chill": ["deep house", "downtempo"]}
    a, _ = _run(Svc())
    b, _ = _run(Svc(facts=shuffled))
    assert _system(a).encode() == _system(b).encode()
    assert _time(a) == _time(b)


@pytest.mark.parametrize("block", agents.FACTS_BLOCKS)
def test_one_block_failing_leaves_the_others_and_the_run(block, caplog, spans):
    caplog.set_level(logging.WARNING, logger="agents")
    facts = dict(FACTS, **{block: {"outcome": "failed", "count": 0, "cause": "MAError: boom"}})
    svc = Svc(facts=facts)
    model, ev = _run(svc)
    prompt = _system(model) + "\n" + _time(model)
    assert BLOCKS_TEXT[block] not in prompt and BLOCKS_TEXT[block].split("\n")[0] not in prompt
    for other, text in BLOCKS_TEXT.items():
        if other != block:
            assert text in prompt
    warned = [r.getMessage() for r in caplog.records if r.getMessage().startswith("music facts:")]
    assert warned == [f"music facts: {block} left out of the music agent's prompt: MAError: boom"]
    attrs = _music_span(spans)
    assert (attrs[f"music.facts.{block}"], attrs[f"music.facts.{block}_count"]) == ("failed", 0)
    assert _spoken(ev).startswith("Dry run") and svc.posts[0][1]["query"] == "Nujabes Radio"


def test_everything_failing_at_once_still_plays_an_exact_match(caplog, spans):
    caplog.set_level(logging.WARNING, logger="agents")
    svc = Svc(facts=ConnectionError("refused"), listing=503, line=None)
    model, ev = _run(svc)
    system = _system(model)
    assert system.endswith(agents.kronk_facts(MORNING))                  # no block after the facts
    assert _time(model) == "[The local time is 9:05 AM EST.]\nThis request was heard in the Kitchen."
    assert _spoken(ev).startswith("Dry run")
    assert svc.posts[0][1]["query"] == "Nujabes Radio" and "player_listed" not in svc.posts[0][1]
    warned = [r.getMessage() for r in caplog.records if r.getMessage().startswith("music facts:")]
    assert len(warned) == 5 and all("ConnectionError: refused" in w for w in warned)
    attrs = _music_span(spans)
    assert all(attrs[f"music.facts.{b}"] == "failed" for b in agents.FACTS_BLOCKS)
    assert attrs["music.speaker_list"] == "failed" and attrs["kronk.playing"] == "failed"


def test_a_hung_read_is_cut_at_the_bound(monkeypatch):
    monkeypatch.setattr(agents, "MUSIC_READS_TIMEOUT_S", 0.05)
    t0 = time.monotonic()
    model, ev = _run(Svc(facts="hang", listing="hang"))
    assert time.monotonic() - t0 < 2
    assert "[Radio stations" not in _system(model) and "[Speakers in the house" not in _system(model)
    assert _spoken(ev).startswith("Dry run")


def test_the_three_reads_run_together(monkeypatch):
    """Each read takes 0.3 s; together they take about 0.3 s, not 0.9 s."""
    async def slow(result):
        await asyncio.sleep(0.3)
        return result
    monkeypatch.setattr(agents, "speaker_listing", lambda: slow(LISTING))
    monkeypatch.setattr(agents, "read_music_facts",
                        lambda: slow(agents.MusicFacts({b: FACTS[b] for b in agents.FACTS_BLOCKS}, 300)))
    monkeypatch.setattr(agents, "read_playing", lambda: slow(agents.PlayingRead("built", LINE, 1, 300)))
    t0 = time.monotonic()
    speakers, facts, (playing, here) = asyncio.run(agents.music_reads(True))
    assert time.monotonic() - t0 < 0.6
    assert speakers[0] == BLOCK and facts.blocks["stations"]["count"] == 4 and playing.line == LINE and here


def test_an_empty_block_adds_nothing_and_reads_empty(spans):
    facts = dict(FACTS, playlists={"outcome": "empty", "count": 0, "items": []})
    model, _ = _run(Svc(facts=facts))
    assert "[Playlists" not in _system(model)
    assert _music_span(spans)["music.facts.playlists"] == "empty"


def test_the_span_carries_each_outcome_count_and_the_time(spans):
    _run(Svc())
    attrs = _music_span(spans)
    assert {b: (attrs[f"music.facts.{b}"], attrs[f"music.facts.{b}_count"]) for b in agents.FACTS_BLOCKS} == {
        "stations": ("built", 4), "playlists": ("built", 2), "recent": ("built", 2),
        "taste": ("built", 4), "services": ("built", 2)}
    assert isinstance(attrs["music.facts_ms"], int)
    assert attrs["kronk.playing"] == "built" and isinstance(attrs["kronk.playing_ms"], int)


def test_a_music_run_under_the_coordinator_reuses_its_playing_read(spans):
    scope = agents.PlayingScope()
    scope.read = agents.PlayingRead("built", LINE_2, 1, 7)
    token = agents.playing_request.set(scope)
    try:
        svc = Svc()
        model, _ = _run(svc)
    finally:
        agents.playing_request.reset(token)
    assert "/music/playing" not in svc.gets
    assert _time(model).startswith("[The local time is 9:05 AM EST. " + LINE_2 + "]")
    assert _music_span(spans)["kronk.playing_reused"] is True


@pytest.mark.parametrize("name", ["home", "coordinator"])
def test_no_other_agent_gets_the_facts(name):
    agent = HOME if name == "home" else agents.COORDINATOR
    svc = Svc()
    model, _ = _run(svc, agent=agent, model=Model("ok"))
    assert "/music/facts" not in svc.gets
    text = json.dumps(model.calls)
    for header in ("[Radio stations", "[Playlists in", "[The household's music taste", "[What the household",
                   "[Music services in"):
        assert header not in text


def test_the_music_prompt_and_headers_carry_no_instruction():
    """Facts, not instructions (tenet 5): each header says what the block is."""
    for header in (agents.STATIONS_HEADER, agents.PLAYLISTS_HEADER, agents.TASTE_HEADER,
                   agents.RECENT_HEADER, agents.SERVICES_HEADER):
        low = header.lower()
        assert not any(w in low for w in ("play_music", "call ", "use ", "pick", "must", "never pass",
                                          "always", "should"))


# ── criterion 3: the route ──────────────────────────────────────────────────

RADIOS = [{"name": "Nujabes Radio", "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]},
          {"name": "anime pop Radio", "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]},
          {"name": " ", "provider": "library"}]
PLAYLISTS_MA = [{"name": "Starred", "provider": "library", "provider_mappings": [{"provider_domain": "builtin"}]},
                {"name": "Neo soul chill h hop", "provider": "library",
                 "provider_mappings": [{"provider_domain": "ytmusic"}]}]
RECENT_MA = [{"name": "Nujabes Radio", "media_type": "radio", "provider": "library", "uri": "library://radio/1"},
             {"name": "The Division Bell", "media_type": "album", "provider": "library"},
             {"name": "Neo soul chill h hop", "media_type": "playlist", "provider": "ytmusic--kGmHoQDn"}]
CONFIGS = [
    {"type": "music", "domain": "pandora", "instance_id": "pandora", "name": None, "default_name": "Pandora",
     "enabled": True, "values": {}},
    {"type": "music", "domain": "ytmusic", "instance_id": "ytmusic--x", "name": None,
     "default_name": "YouTube Music", "enabled": True, "values": {}},
    {"type": "music", "domain": "spotify", "instance_id": "spotify--y", "name": None,
     "default_name": "Spotify", "enabled": False, "values": {}},
    {"type": "music", "domain": "filesystem_local", "instance_id": "fs--z", "name": None,
     "default_name": "Local files", "enabled": True, "values": {}},
]
LOADED = [{"type": "music", "domain": "pandora", "instance_id": "pandora", "name": "Pandora", "available": True},
          {"type": "music", "domain": "filesystem_local", "instance_id": "fs--z", "name": "Local files",
           "available": False}]


class MA:
    """ts.ma_command stand-in: answers by command, records each call."""

    def __init__(self, **override):
        self.calls: list[tuple[str, dict]] = []
        self.answers = {"music/radios/library_items": RADIOS, "music/playlists/library_items": PLAYLISTS_MA,
                        "music/recently_played_items": RECENT_MA, "config/providers": CONFIGS,
                        "providers": LOADED, **override}

    async def __call__(self, command, _timeout=20, **args):
        self.calls.append((command, args))
        a = self.answers[command]
        if a == "hang":
            await asyncio.sleep(10)
        if isinstance(a, Exception):
            raise a
        return json.loads(json.dumps(a))


@pytest.fixture
def taste_files(tmp_path, monkeypatch):
    yaml = tmp_path / "music_taste.yaml"
    yaml.write_text("love: [Portishead]\nnever: []\ngenres:\n  chill: [deep house, downtempo]\nrules: []\n")
    path = tmp_path / "music_taste.db"
    con = taste.db(path)
    for i, name in enumerate(["Pink Floyd", "Parov Stelar", "Orbital", "Moby"]):
        con.execute("INSERT INTO artists VALUES (?,?,?,?,?,?,?,?,?)",
                    (taste.artist_key(name)[len("artist:"):], name, None, "[]", None, 0, 0, 0, 10.0 - i))
    con.commit()
    con.close()
    monkeypatch.setattr(taste, "TASTE", taste.TasteFile(yaml))
    monkeypatch.setattr(taste, "TASTE_DB", path)
    return yaml, path


def _facts(ma):
    with patch.object(ts, "ma_command", new=ma):
        return asyncio.run(ts.music_facts())


def test_the_route_answers_the_five_blocks(taste_files):
    got = _facts(MA())
    assert set(got) == set(agents.FACTS_BLOCKS) | {"ms"}
    assert got["stations"] == {"outcome": "built", "count": 2, "items": [
        {"name": "anime pop Radio", "provider": "Pandora"}, {"name": "Nujabes Radio", "provider": "Pandora"}]}
    assert got["playlists"] == {"outcome": "built", "count": 2, "items": [
        {"name": "Neo soul chill h hop", "provider": "YouTube Music"},
        {"name": "Starred", "provider": "Music Assistant"}]}
    assert got["recent"] == {"outcome": "built", "count": 3, "items": [        # newest first, as MA answers
        {"name": "Nujabes Radio", "media_type": "radio", "provider": "library"},
        {"name": "The Division Bell", "media_type": "album", "provider": "library"},
        {"name": "Neo soul chill h hop", "media_type": "playlist", "provider": "YouTube Music"}]}
    assert got["taste"] == {"outcome": "built", "count": 6, "love": ["Portishead"], "never": [],
                            "genres": {"chill": ["deep house", "downtempo"]},
                            "artists": ["Pink Floyd", "Parov Stelar", "Orbital", "Moby"]}
    # Spotify is configured but disabled: not listed.
    assert got["services"] == {"outcome": "built", "count": 3, "items": [
        {"name": "Local files", "up": False}, {"name": "Pandora", "up": True},
        {"name": "YouTube Music", "up": False}]}
    assert isinstance(got["ms"], int)


def test_the_recent_read_asks_for_the_households_ten(taste_files):
    ma = MA()
    _facts(ma)
    (args,) = [a for c, a in ma.calls if c == "music/recently_played_items"]
    assert args == {"limit": 10, "user_initiated_only": True}


def test_a_provider_configured_but_not_loaded_reads_down(taste_files):
    got = _facts(MA())
    # ytmusic--x is configured and enabled, absent from `providers`: down.
    assert {"name": "YouTube Music", "up": False} in got["services"]["items"]


@pytest.mark.parametrize("command,block", [
    ("music/radios/library_items", "stations"), ("music/playlists/library_items", "playlists"),
    ("music/recently_played_items", "recent"), ("config/providers", "services"), ("providers", "services")])
def test_one_ma_read_failing_marks_only_its_block(command, block, taste_files, caplog):
    caplog.set_level(logging.WARNING)
    got = _facts(MA(**{command: ts.MAError("Music Assistant is unreachable (OSError).")}))
    assert got[block] == {"outcome": "failed", "count": 0,
                          "cause": "MAError: Music Assistant is unreachable (OSError)."}
    assert all(got[b]["outcome"] == "built" for b in agents.FACTS_BLOCKS if b != block)
    assert any(f"music facts: {block} failed" in r.getMessage() for r in caplog.records)


def test_the_bound_holds(taste_files, monkeypatch):
    monkeypatch.setattr(ts, "MUSIC_FACTS_TIMEOUT_S", 0.05)
    t0 = time.monotonic()
    got = _facts(MA(**{"music/playlists/library_items": "hang"}))
    assert time.monotonic() - t0 < 1
    assert got["playlists"] == {"outcome": "failed", "count": 0, "cause": "no answer within 50 ms"}
    assert got["stations"]["outcome"] == "built" and got["services"]["outcome"] == "built"


def test_the_route_bound_is_800_ms():
    assert ts.MUSIC_FACTS_TIMEOUT_S == 0.8 and agents.MUSIC_READS_TIMEOUT_S == 1.0


def test_config_providers_is_never_asked_for_values(taste_files):
    ma = MA()
    _facts(ma)
    (args,) = [a for c, a in ma.calls if c == "config/providers"]
    assert args.get("include_values") is False


def test_ma_read_refuses_config_providers_with_values():
    sent = []

    async def fake(cmd, _timeout=20, **a):
        sent.append(cmd)
    with patch.object(ts, "ma_command", new=fake):
        with pytest.raises(ts.MAError, match="without values"):
            asyncio.run(ts.ma_read("config/providers", include_values=True))
    assert sent == []


def test_the_three_reads_are_in_the_read_set_by_exact_name():
    for c in ("music/recently_played_items", "providers", "config/providers"):
        assert c in ts.MA_READ_COMMANDS
    assert "config/providers/get" not in ts.MA_READ_COMMANDS and "music/sync" not in ts.MA_READ_COMMANDS


def test_the_taste_read_opens_the_database_read_only(taste_files, monkeypatch):
    def no_write(*a, **kw):
        raise AssertionError("taste.db() opened: the facts read must not create or migrate")
    monkeypatch.setattr(taste, "db", no_write)
    got = _facts(MA())
    assert got["taste"]["outcome"] == "built" and got["taste"]["artists"][0] == "Pink Floyd"


def test_a_missing_taste_database_fails_the_block_and_creates_nothing(tmp_path, monkeypatch):
    yaml, db = tmp_path / "none.yaml", tmp_path / "none.db"
    monkeypatch.setattr(taste, "TASTE", taste.TasteFile(yaml))
    monkeypatch.setattr(taste, "TASTE_DB", db)
    got = _facts(MA())
    assert got["taste"]["outcome"] == "failed" and "OperationalError" in got["taste"]["cause"]
    assert not db.exists() and not yaml.exists()
    assert got["stations"]["outcome"] == "built"


def test_the_route_reads_live_every_call(taste_files):
    ma = MA()
    _facts(ma)
    _facts(ma)
    assert [c for c, _ in ma.calls].count("music/radios/library_items") == 2


def test_the_route_answer_renders_as_the_orchestrator_expects(taste_files):
    """The route's answer, through the orchestrator's renderers."""
    got = _facts(MA())
    facts = agents.MusicFacts({b: got[b] for b in agents.FACTS_BLOCKS}, got["ms"])
    fixed, by_minute = agents.facts_parts(facts)
    assert fixed[0] == ("[Radio stations in the house's Music Assistant library, by service]\n"
                        "Pandora:\nanime pop Radio\nNujabes Radio")
    assert by_minute[1] == "[Music services in Music Assistant]\nUp: Pandora\nDown: Local files, YouTube Music"


def test_sqlite_error_type_is_what_db_readonly_raises(tmp_path):
    with pytest.raises(sqlite3.Error):
        taste.top_artists(path=tmp_path / "none.db")
    assert not (tmp_path / "none.db").exists()
