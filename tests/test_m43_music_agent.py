"""Work item M43: one music path, a music agent plans every play
(docs/sprint/M43-criteria.md, rulings at its end).

Covers, offline (no socket: a stubbed model and tool_service):
  - the music agent: one tool, every round tool_choice "required", nothing
    the model writes ever spoken (ruling 2);
  - the candidate round: play_music's candidates go back to the model, the
    model picks by number, a pick is mapped through the run's Turn and an
    unoffered one cannot be named; a second undecided search, a refused
    pick, a repeated call and an exhausted budget end on code-written
    sentences (rulings 2, 3, 5, 6), parallel calls included;
  - /music's opt-in candidate mode and pick field, and that /music/voice,
    direct dispatch and the M11 shadow see the behaviour before M43
    (ruling 4);
  - an absent prompt file: default plus warning, /settings shows the code
    default and the shipped file, absent-and-absent saves (scope 7,
    ruling 7), and scripts/config_check.py passes with the warning;
  - the music agent's own prompt, menu and values, which
    tests/test_m21_pins.py leaves out of its pinned set (ruling 8).
music_stages.py's bp_trigger and planned/other split (ruling 9) are in
tests/test_m42_music_measurement.py, beside the rest of that script's tests.
"""
import asyncio
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import agents
import config_loader
import llm
import prompt_defaults
import tools
import tool_service.main as ts
from tests.test_error_surfacing import FakeHA, music_env  # noqa: F401  (fixture)
from tests.test_music_resolve import _album, search_env  # noqa: F401  (fixture)

REPO = Path(__file__).resolve().parent.parent
MUSIC = agents.AGENTS["music"]

SPIRIT = {"name": "Spirit on the Water", "artist": "Bob Dylan", "media_type": "track",
          "uri": "ytmusic://track/S1", "providers": ["ytmusic"], "score": 0.71}
SPIRITS = {"name": "12 Door of Holy Spirits", "artist": None, "media_type": "track",
           "uri": "filesystem_local://track/D12", "providers": ["filesystem_local"], "score": 0.62}
THUNDER = {"name": "Thunder on the Mountain", "artist": "Bob Dylan", "media_type": "track",
           "uri": "ytmusic://track/T1", "providers": ["ytmusic"], "score": 0.6}
UNDECIDED = (200, {"status": "undecided", "player": "Kitchen", "candidates": [SPIRIT, SPIRITS, THUNDER]})
PLAYED = (200, {"dry_run": True, "detail": "Dry run: would play the track Spirit on the Water by Bob Dylan "
                                            "on Kitchen. Nothing was sent to the speaker."})
COULDNT = ("I couldn't tell which one you meant. The closest were Spirit on the Water by Bob Dylan "
           "and 12 Door of Holy Spirits.")


# ── stubs ────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


class ToolService:
    """tools.httpx.AsyncClient stand-in: /music answers from a list, in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.posts = []

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, **kw):
        self.posts.append((url.rsplit("/", 1)[-1], json))
        return _Resp(*self.answers.pop(0))


def _call(name, args, cid="c1"):
    return {"id": cid, "function": {"name": name, "arguments": args}}


class Model:
    """agents.llm.stream stand-in: one scripted round per call (a list of
    tool calls, or text), recording each call's messages and kwargs."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.calls = []

    def __call__(self, messages, model, tools_arg=None, **kw):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "tools": tools_arg, "kw": kw})
        r = self.rounds.pop(0) if self.rounds else "no more rounds scripted"

        text, calls = (r, None) if isinstance(r, str) else (r.get("tokens", ""), r["calls"]) \
            if isinstance(r, dict) else ("", r)

        async def gen():
            for w in (text.split(" ") if text else []):
                yield {"token": w + " "}
            if calls:
                yield {"tool_calls": calls}
            yield {"timings": {"prompt_n": 10, "cache_n": 0, "predicted_n": 5}}
        return gen()


def _run(agent, model, service, delegated=False, allow_escalation=False):
    async def go():
        with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=service), \
             patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
            if delegated:
                return await agents.run_delegated(agent, "play the song spirit on the water by bob dylan", [])
            return [ev async for ev in agents.run_stream(agent, "play the song spirit on the water by bob dylan",
                                                         [], allow_escalation=allow_escalation)]
    return asyncio.run(go())


def _spoken(events):
    return "".join(e["text"] for e in events if e["type"] == "token")


def _events(caplog, name):
    return [json.loads(r.getMessage()) for r in caplog.records
            if r.name == "kronk.events" and json.loads(r.getMessage()).get("event") == name]


# ── the agent ────────────────────────────────────────────────────────────────

def test_music_agent_shape():
    assert MUSIC.tool_names == ["play_music"] and MUSIC.terminal_tools == frozenset({"play_music"})
    assert MUSIC.tools_required is True and MUSIC.no_answer == "I didn't catch what to play."
    assert MUSIC.model == agents.AGENTS["home"].model                 # COORDINATOR_MODEL
    assert MUSIC.max_rounds == 2 == config_loader.current().tuning.agent_loop.max_rounds.for_agent("music")
    home = agents.AGENTS["home"]
    assert "play_music" not in home.tool_names and "play_music" not in home.terminal_tools
    assert "playing music" not in home.description.replace("Playing music is ask_music", "")
    assert all(not a.tools_required and not a.no_answer for n, a in agents.AGENTS.items() if n != "music")
    assert "ask_music" in agents.COORDINATOR.tool_names


def test_music_prompt_is_the_shipped_file_and_short():
    shipped = config_loader.load(REPO / "config")
    assert shipped.prompts["music"] == prompt_defaults.PROMPTS["music"]
    assert (REPO / "config" / "prompts" / "music.md").read_text() == prompt_defaults.file_text("music")
    assert len(prompt_defaults.PROMPTS["music"].split()) < 250
    assert "play_music" not in config_loader.load(REPO / "config").prompts["home"]


def test_music_menu_is_play_music_and_escalate_when_pinned():
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre"})])
    _run(MUSIC, model, ToolService(PLAYED), allow_escalation=True)
    assert [t["function"]["name"] for t in model.calls[0]["tools"]] == ["play_music", "escalate"]
    props = model.calls[0]["tools"][0]["function"]["parameters"]["properties"]
    assert set(props) >= {"query", "artist", "media_type", "kind", "shuffle", "player", "pick"}
    assert props["pick"]["type"] == "integer" and "never the artist" in props["query"]["description"]


def test_every_music_round_is_required_and_other_agents_send_auto():
    model = Model([_call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan"})],
                  [_call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan", "pick": 1})])
    _run(MUSIC, model, ToolService(UNDECIDED, PLAYED))
    assert [c["kw"] for c in model.calls] == [{"tool_choice": "required"}] * 2
    other = Model("It is sunny.")
    _run(agents.AGENTS["home"], other, ToolService())
    assert "tool_choice" not in other.calls[0]["kw"]


def test_llm_sends_tool_choice_through(monkeypatch):
    seen = []

    async def body(messages, model, tools=None, **kw):
        seen.append(kw)
        yield {"token": "x"}
    monkeypatch.setattr(llm, "_stream_body", body)
    monkeypatch.setenv("MODEL_LOCK", "pipeline")

    async def go(**kw):
        return [c async for c in llm.stream([], "m", [{"type": "function"}], **kw)]
    asyncio.run(go())
    asyncio.run(go(tool_choice="required"))
    assert seen == [{}, {"tool_choice": "required"}]


def test_stream_body_payload_carries_the_choice(monkeypatch):
    sent = []

    class Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, method, url, json=None):
            sent.append(json)

            class R:
                status_code = 200

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False

                async def aiter_lines(self):
                    yield "data: [DONE]"
            return R()
    monkeypatch.setattr(llm.httpx, "AsyncClient", Client)

    async def go(choice):
        return [c async for c in llm._stream_body([], "m", [{"type": "function"}], tool_choice=choice)]
    asyncio.run(go("required"))
    asyncio.run(go("auto"))
    assert [p["tool_choice"] for p in sent] == ["required", "auto"]


# ── no model text is ever spoken (ruling 2) ──────────────────────────────────

def test_a_round_with_no_tool_call_says_the_fixed_sentence(caplog, monkeypatch):
    monkeypatch.setattr(agents.telemetry, "RECORD_TEXT", True)
    caplog.set_level(logging.INFO, logger="kronk.events")
    ev = _run(MUSIC, Model("Playing Spirit on the Water now!"), ToolService())
    assert _spoken(ev) == "I didn't catch what to play."
    assert not any(e["type"] == "retract" for e in ev)
    [e] = _events(caplog, "music_no_tool_call")
    assert e["cause"] == "no_tool_call" and e["text"].startswith("Playing Spirit") and e["after_candidates"] is False
    assert [e for e in ev if e["type"] == "done"][0]["terminal"] == "no_answer"


def test_tool_round_text_is_never_streamed():
    model = Model({"tokens": "Sure, let me find that.", "calls": [_call("play_music", {"query": "Spirit on the Water"})]})
    ev = _run(MUSIC, model, ToolService(PLAYED))
    assert [e["type"] for e in ev if e["type"] in ("token", "retract")] == ["token"]
    assert _spoken(ev).startswith("Dry run: would play the track Spirit on the Water")


def test_delegated_no_answer_is_relayed_verbatim():
    text, terminal, failed = _run(MUSIC, Model("I'll play it."), ToolService(), delegated=True)
    assert (text, terminal, failed) == ("I didn't catch what to play.", True, False)


# ── candidates (scope 3, rulings 3, 5, 6) ────────────────────────────────────

def test_candidates_go_back_to_the_model_and_a_pick_plays():
    model = Model([_call("play_music", {"query": "Spirit on the Water by Bob Dylan", "artist": "Bob Dylan",
                                        "media_type": "track", "player": "Kitchen"})],
                  [_call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan", "pick": 1,
                                        "player": "Kitchen"}, cid="c2")])
    svc = ToolService(UNDECIDED, PLAYED)
    ev = _run(MUSIC, model, svc)
    first, second = svc.posts
    assert first[1]["query"] == "Spirit on the Water" and first[1]["artist"] == "Bob Dylan"   # " by" stripped
    assert first[1]["candidates"] == 5 and "pick" not in first[1]
    tool_msg = model.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"].startswith("[Music candidates:")
    assert "1. track Spirit on the Water by Bob Dylan (ytmusic)" in tool_msg["content"]
    assert "ytmusic://" not in tool_msg["content"]                  # picked by number, never by URI
    assert second[1]["pick"] == {k: SPIRIT[k] for k in ("uri", "media_type", "name", "artist", "providers")}
    assert "candidates" not in second[1]
    assert _spoken(ev).startswith("Dry run: would play the track Spirit on the Water by Bob Dylan")


@pytest.mark.parametrize("pick", [0, 4, 9, -1, 1.5, True, "2"])
def test_a_pick_that_was_not_offered_is_refused_and_terminal(pick):
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("play_music", {"query": "Spirit on the Water", "pick": pick}, cid="c2")])
    svc = ToolService(UNDECIDED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev) == COULDNT and len(svc.posts) == 1          # nothing more sent to tool_service


def test_a_pick_with_no_list_in_the_turn_is_refused():
    svc = ToolService()
    ev = _run(MUSIC, Model([_call("play_music", {"query": "jazz", "pick": 1})]), svc)
    assert _spoken(ev) == "I couldn't tell which one you meant." and svc.posts == []


def test_a_second_undecided_search_ends_the_turn():
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("play_music", {"query": "Spirit of the Water", "artist": "Dylan"}, cid="c2")])
    ev = _run(MUSIC, model, ToolService(UNDECIDED, UNDECIDED))
    assert _spoken(ev) == COULDNT and len(model.calls) == 2


def test_a_repeated_call_after_candidates_ends_on_the_closest(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    same = {"query": "Spirit on the Water"}
    ev = _run(MUSIC, Model([_call("play_music", same)], [_call("play_music", same, cid="c2")]),
              ToolService(UNDECIDED))
    assert _spoken(ev) == COULDNT
    [e] = _events(caplog, "music_no_tool_call")
    assert e["cause"] == "duplicate_call" and e["after_candidates"] is True


def test_no_tool_call_after_candidates_ends_on_the_closest():
    ev = _run(MUSIC, Model([_call("play_music", {"query": "Spirit on the Water"})], "Now playing it!"),
              ToolService(UNDECIDED))
    assert _spoken(ev) == COULDNT


def test_an_exhausted_budget_ends_on_the_sentence_with_no_forced_synthesis(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("control_music", {"action": "pause"}, cid="c2")])     # not offered: rejected
    ev = _run(MUSIC, model, ToolService(UNDECIDED))
    assert _spoken(ev) == COULDNT and len(model.calls) == 2           # no third, tool-less call
    assert [e["cause"] for e in _events(caplog, "music_no_tool_call")] == ["budget_exhausted"]


def test_parallel_calls_search_then_pick_in_one_round_plays_the_pick():
    model = Model([_call("play_music", {"query": "Spirit on the Water"}),
                   _call("play_music", {"query": "Spirit on the Water", "pick": 2}, cid="c2")])
    svc = ToolService(UNDECIDED, PLAYED)
    ev = _run(MUSIC, model, svc)
    assert svc.posts[1][1]["pick"]["uri"] == SPIRITS["uri"] and _spoken(ev).startswith("Dry run")
    assert len(model.calls) == 1


def test_parallel_calls_two_undecided_searches_end_the_turn():
    model = Model([_call("play_music", {"query": "Spirit on the Water"}),
                   _call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan"}, cid="c2")])
    ev = _run(MUSIC, model, ToolService(UNDECIDED, UNDECIDED))
    assert _spoken(ev) == COULDNT and len(model.calls) == 1


def test_a_strong_match_plays_in_one_round_as_before():
    model = Model([_call("play_music", {"query": "Modern Times", "artist": "Bob Dylan", "media_type": "album"})])
    ev = _run(MUSIC, model, ToolService(PLAYED))
    assert _spoken(ev).startswith("Dry run") and len(model.calls) == 1


@pytest.mark.parametrize("query,artist,want", [
    ("Spirit on the Water by Bob Dylan", "Bob Dylan", "Spirit on the Water"),
    ("Spirit on the Water by bob dylan.", "Bob Dylan", "Spirit on the Water"),
    ("Stand by Me by Ben E. King", "Ben E. King", "Stand by Me"),
    ("Stand by Me", "Ben E. King", "Stand by Me"),
    ("Dancing in the Dark", None, "Dancing in the Dark"),
    ("Songs by Muse", "Radiohead", "Songs by Muse"),
    ("by Bob Dylan", "Bob Dylan", "by Bob Dylan"),
])
def test_query_loses_a_trailing_by_artist_only_when_it_is_the_artist(query, artist, want):
    assert tools.strip_artist(query, artist) == want


def test_undecided_sentence_shapes():
    assert tools.undecided_sentence([SPIRIT]) == ("I couldn't tell which one you meant. "
                                                  "The closest was Spirit on the Water by Bob Dylan.")
    assert tools.undecided_sentence([]) == "I couldn't tell which one you meant."
    assert agents._terminal_speech(f"[Music undecided: {COULDNT}]", "friendly", tool="play_music") == COULDNT


def test_outside_an_agent_run_play_music_is_as_before():
    """Direct dispatch (music_another) and any call without a Turn: no
    candidates asked for, a pick argument ignored."""
    svc = ToolService(PLAYED)
    with patch("tools.httpx.AsyncClient", new=svc):
        asyncio.run(tools.execute("play_music", {"query": "another", "kind": "another"}))
    assert svc.posts[0][1] == {"query": "another", "kind": "another"}
    svc = ToolService(UNDECIDED)
    with patch("tools.httpx.AsyncClient", new=svc):
        out = asyncio.run(tools.execute("play_music", {"query": "x", "pick": 1}))
    assert "pick" not in svc.posts[0][1] and "candidates" not in svc.posts[0][1]
    assert out.continue_turn is False


def test_another_in_an_agent_run_asks_for_no_candidates():
    svc = ToolService(PLAYED)
    _run(MUSIC, Model([_call("play_music", {"query": "another", "kind": "another"})]), svc)
    assert "candidates" not in svc.posts[0][1]


def test_continue_turn_defaults_off_for_every_other_result():
    assert tools.ToolResult("x").continue_turn is False and tools.failure("x").continue_turn is False


# ── /music (ruling 4) ────────────────────────────────────────────────────────

DYLAN = {"tracks": [
    {"name": "Spirit on the Water", "uri": "ytmusic://track/S1", "media_type": "track",
     "artists": [{"name": "Bob Dylan"}], "provider_mappings": [{"provider_domain": "ytmusic"}]},
    {"name": "Spirit in the Sky", "uri": "ytmusic://track/S2", "media_type": "track",
     "artists": [{"name": "Norman Greenbaum"}], "provider_mappings": [{"provider_domain": "ytmusic"}]}]}


def test_music_candidates_below_play_min_score(search_env):
    search_env.search = {"Spirits in the Water": DYLAN}       # both score 0.74: under 0.75, over 0.5
    r = TestClient(ts.app).post("/music", json={"query": "Spirits in the Water", "media_type": "track",
                                                "candidates": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "undecided" and search_env.calls == []          # nothing played
    floor = ts.music_resolve.policy().hint_min_score
    assert body["candidates"] and len(body["candidates"]) <= 5
    assert all(c["score"] >= floor for c in body["candidates"])
    assert body["candidates"][0]["uri"] == "ytmusic://track/S1"
    assert set(body["candidates"][0]) == {"name", "artist", "media_type", "uri", "providers", "score"}


def test_music_without_candidates_answers_as_before(search_env):
    search_env.search = {"Spirits in the Water": DYLAN}
    r = TestClient(ts.app).post("/music", json={"query": "Spirits in the Water", "media_type": "track"})
    assert r.status_code == 502 and r.json()["detail"].startswith("I couldn't find a track called")


def test_music_candidates_below_the_hint_floor_is_not_found(search_env):
    search_env.search = {"zzqx": {"albums": [_album("Totally Different", ["Nobody"], "ytmusic://album/Z")]}}
    r = TestClient(ts.app).post("/music", json={"query": "zzqx", "media_type": "album", "candidates": 5})
    assert r.status_code in (502, 200)
    if r.status_code == 200:                       # a literal play when the resolver found nothing at all
        assert r.json().get("status") != "undecided"


def test_music_pick_plays_the_uri_with_no_search(search_env):
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        r = TestClient(ts.app).post("/music", json={
            "query": "Spirit on the Water", "pick": {"uri": "ytmusic://track/S1", "media_type": "track",
                                                     "name": "Spirit on the Water", "artist": "Bob Dylan"}})
    assert r.status_code == 200, r.text
    assert search_env.searches == []
    assert search_env.calls[0][2] == {"media_id": "ytmusic://track/S1", "media_type": "track", "enqueue": "replace"}
    assert r.json()["resolved"] == {"name": "Spirit on the Water", "artist": "Bob Dylan", "media_type": "track"}


def test_music_pick_dry_run_names_the_pick(search_env, monkeypatch):
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", True)
    r = TestClient(ts.app).post("/music", json={
        "query": "x", "pick": {"uri": "ytmusic://track/S1", "media_type": "track",
                               "name": "Spirit on the Water", "artist": "Bob Dylan"}})
    assert r.json()["detail"].startswith("Dry run: would play the track Spirit on the Water by Bob Dylan")
    assert search_env.calls == []


def test_music_pick_needs_a_known_type(search_env):
    r = TestClient(ts.app).post("/music", json={"query": "x", "pick": {"uri": "u", "media_type": "audiobook"}})
    assert r.status_code == 400


def test_the_shadow_skips_a_pick(search_env, monkeypatch):
    monkeypatch.setattr(ts.music_shadow, "ENABLED", True)
    scheduled = []
    monkeypatch.setattr(ts.music_shadow, "schedule", lambda *a, **kw: scheduled.append(a))
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        TestClient(ts.app).post("/music", json={"query": "x", "pick": {"uri": "ytmusic://track/S1",
                                                                         "media_type": "track"}})
    assert scheduled == []
    search_env.search = {"Spirits in the Water": DYLAN}
    TestClient(ts.app).post("/music", json={"query": "Spirits in the Water", "media_type": "track", "candidates": 5})
    assert len(scheduled) == 1                      # the first, undecided call is recorded once


def test_the_request_line_names_the_artist(search_env, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        TestClient(ts.app).post("/music", json={"query": "Modern Times", "artist": "Bob Dylan"})
    assert any("music request query=" in r.getMessage() and "artist=" in r.getMessage() for r in caplog.records)


def test_voice_route_never_asks_for_candidates():
    assert ts.MusicRequest(query="x").candidates == 0 and ts.MusicRequest(query="x").pick is None


# ── an absent prompt file (scope 7, ruling 7) ────────────────────────────────

from tests.test_m21s2_save import live, session  # noqa: E402,F401  (fixtures)

@pytest.fixture
def live_copy(tmp_path):
    d = tmp_path / "live"
    shutil.copytree(REPO / "config", d)
    (d / "prompts" / "music.md").unlink()
    t = d / "tuning.yaml"
    t.write_text(t.read_text().replace("    # The music agent: one play_music call, and one more when the search\n"
                                       "    # answered with numbered candidates (M43).\n    music: 2\n", ""))
    assert "\n    music:" not in t.read_text()
    return d


def test_config_check_passes_a_live_directory_without_the_music_prompt(live_copy):
    out = subprocess.run([sys.executable, str(REPO / "scripts" / "config_check.py"), "--code", str(REPO),
                          "--dir", str(live_copy)], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "prompts/music.md" in out.stdout and "built-in default" in out.stdout


def test_settings_show_the_absent_prompt_as_the_code_default(live_copy, monkeypatch):
    import settings_view
    cfg = config_loader.load(live_copy)
    monkeypatch.setattr(config_loader, "current", lambda: cfg)
    entries = {e["name"]: e for e in settings_view.file_entries(live_copy, {}, git_ok=False)}
    music, home = entries["prompts/music.md"], entries["prompts/home.md"]
    assert music["prompt_source"] == "code default" and music["absent"] is True and music["error"] is None
    assert music["prompt_in_effect"] == prompt_defaults.PROMPTS["music"]
    assert home["prompt_source"] == "file" and "absent" not in home


def test_the_editor_for_an_absent_prompt_opens_on_the_shipped_file(live_copy, monkeypatch):
    import settings_api
    monkeypatch.setattr(settings_api, "base_dir", lambda: live_copy)
    body = asyncio.run(settings_api.settings_file("prompts/music.md"))
    assert body["exists"] is False and body["text"] == (REPO / "config" / "prompts" / "music.md").read_text()
    assert config_loader.parse_prompt(body["text"], "prompts/music.md") == prompt_defaults.PROMPTS["music"]


@pytest.mark.parametrize("base", [None, "empty"])
def test_an_absent_prompt_saves_and_creates_the_file(live, session, base):
    """Ruling 7 through the real save path: the editor opens an absent
    prompt on the shipped file with the empty blob as its base (or a page
    that sent none), and the save creates the file and commits it."""
    from tests.test_m21s2_save import call, opened, save
    import settings_git
    from tests.m21s2_helpers import git
    git(live, "rm", "-q", "prompts/music.md")
    git(live, "commit", "-q", "-m", "drop music.md")
    config_loader.start()
    assert config_loader.current().defaulted_prompts == {"music"}
    f = opened("prompts/music.md")
    assert f["exists"] is False and f["blob"] == settings_git.blob_sha(b"")
    text = f["text"].replace("never reply in words.", "never reply in words. Be quick.")
    r = save(session, "prompts/music.md", text, f["blob"] if base == "empty" else None)
    assert r.status_code == 200, r.text
    assert (live / "prompts" / "music.md").read_text() == text
    assert config_loader.current().defaulted_prompts == set()
    assert "Be quick." in config_loader.current().prompts["music"]
    assert git(live, "status", "--porcelain").strip() == ""


def test_a_save_based_on_an_absent_file_that_now_exists_is_a_conflict(live, session):
    from tests.test_m21s2_save import save
    import settings_git
    r = save(session, "prompts/music.md", prompt_defaults.file_text("music"), settings_git.blob_sha(b""))
    assert r.status_code == 409
