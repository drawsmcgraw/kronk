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
  - /music's opt-in candidate mode and pick field, and that direct
    dispatch sees the behaviour before M43 (ruling 4; /music/voice and the
    M11 shadow retired in M61);
  - an absent prompt file: default plus warning, /settings shows the code
    default and the shipped file, absent-and-absent saves (scope 7,
    ruling 7), and scripts/config_check.py passes with the warning;
  - the music agent's own prompt, menu and values, which
    tests/test_m21_pins.py leaves out of its pinned set (ruling 8);
  - fix round 1 (the rulings on test round 1): pick 0 for none of them
    and the candidate floor (F1), a separate artist searched as "X by Y"
    on /music only (F2), home's play_music without the candidate round
    (F3), and a pick inheriting the search's player and shuffle (F4);
  - fix round 2: an artist the query already names is not appended (F7).
Work item M61-step2 changed what these pin: nothing plays on a score, only
an exact match; the candidate floor is gone and up to 8 are offered; a
second search per turn is allowed (the third ends it) and the music budget
is 4; home asks for candidates too, to name them when it hands back.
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
NOT_FOUND = ("I couldn't find a track called Spirit on the Water by Bob Dylan in Music Assistant. "
             "The closest I found was Spirit on the Water by Bob Dylan.")
UNDECIDED = (200, {"status": "undecided", "player": "Kitchen", "candidates": [SPIRIT, SPIRITS, THUNDER],
                   "not_found": NOT_FOUND})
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
                return await agents.run_delegated(agent, "play the song spirit on the water by bob dylan", [],
                                                  allow_escalation=allow_escalation)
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
    # M61-step4: refresh_music_library joins, not terminal.
    assert MUSIC.tool_names == ["play_music", "refresh_music_library"]
    assert MUSIC.terminal_tools == frozenset({"play_music"})
    assert MUSIC.tools_required is True and MUSIC.no_answer == "I didn't catch what to play."
    assert MUSIC.model == agents.AGENTS["home"].model                 # COORDINATOR_MODEL
    # 3 since M56: a refusal round and a candidate round both fit (was 2);
    # 4 since M61-step2: a second search after the first list.
    assert MUSIC.max_rounds == 4 == config_loader.current().tuning.agent_loop.max_rounds.for_agent("music")
    home = agents.AGENTS["home"]
    # Fix round 1, F3: home plays again (terminal), with no candidate round.
    assert "play_music" in home.tool_names and "play_music" in home.terminal_tools
    # M61-step2: playing music is the music agent's in the menu; home keeps
    # the controls and plays exact names only.
    assert "playing music" not in home.description and "controlling music playback" in home.description
    # artist_check (M58) is the other agent that never speaks model text.
    assert all(not a.tools_required and not a.no_answer for n, a in agents.AGENTS.items()
               if n not in ("music", "artist_check"))
    assert "ask_music" in agents.COORDINATOR.tool_names


def test_music_prompt_is_the_shipped_file_and_short():
    shipped = config_loader.load(REPO / "config")
    assert shipped.prompts["music"] == prompt_defaults.PROMPTS["music"]
    assert (REPO / "config" / "prompts" / "music.md").read_text() == prompt_defaults.file_text("music")
    assert len(prompt_defaults.PROMPTS["music"].split()) < 250
    assert "Use play_music when" in config_loader.load(REPO / "config").prompts["home"]     # F3


def test_music_menu_is_play_music_and_escalate_when_pinned():
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre"})])
    _run(MUSIC, model, ToolService(PLAYED), allow_escalation=True)
    # M61-step4: refresh_music_library sits between them.
    assert [t["function"]["name"] for t in model.calls[0]["tools"]] == \
        ["play_music", "refresh_music_library", "escalate"]
    props = model.calls[0]["tools"][0]["function"]["parameters"]["properties"]
    assert set(props) >= {"query", "artist", "media_type", "kind", "shuffle", "player", "pick"}
    assert props["pick"]["type"] == "integer" and "never the artist" in props["query"]["description"]
    assert "0 when none of them" in props["pick"]["description"]                          # F1
    assert "pick 0 for none" in model.calls[0]["tools"][0]["function"]["description"]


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
    text, terminal, failed, handback = _run(MUSIC, Model("I'll play it."), ToolService(), delegated=True)
    assert (text, terminal, failed, handback) == ("I didn't catch what to play.", True, False, None)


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
    assert first[1]["candidates"] == tools.MAX_CANDIDATES == 8 and "pick" not in first[1]
    tool_msg = model.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"].startswith("[Music candidates:")
    assert "1. track Spirit on the Water by Bob Dylan (ytmusic)" in tool_msg["content"]
    assert "ytmusic://" not in tool_msg["content"]                  # picked by number, never by URI
    assert second[1]["pick"] == {k: SPIRIT[k] for k in ("uri", "media_type", "name", "artist", "providers")}
    assert "candidates" not in second[1]
    assert _spoken(ev).startswith("Dry run: would play the track Spirit on the Water by Bob Dylan")


@pytest.mark.parametrize("pick", [4, 9, -1, 1.5, True, "2"])      # 0 is "none of them" (F1)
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


def test_a_second_search_gets_the_last_list_and_a_third_ends_the_turn(caplog):
    """M61-step2, scope 4: two undecided searches a turn; the third ends on
    the code sentence."""
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("play_music", {"query": "Spirit of the Water", "artist": "Dylan"}, cid="c2")],
                  [_call("play_music", {"query": "Spirits on the Water", "artist": "Dylan"}, cid="c3")])
    svc = ToolService(UNDECIDED, UNDECIDED, UNDECIDED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev) == COULDNT and len(model.calls) == 3 and len(svc.posts) == 3
    first = model.calls[1]["messages"][-1]["content"]
    second = model.calls[2]["messages"][-1]["content"]
    assert first.startswith(tools.CANDIDATES_FIRST_TEXT) and "call play_music once more" in first
    assert second.startswith(tools.CANDIDATES_LAST_TEXT) and "once more" not in second
    [e] = _events(caplog, "music_search_refused")
    assert e["searches"] == 3


OTHER_LIST = (200, {"status": "undecided", "player": "Kitchen", "candidates": [THUNDER, SPIRIT],
                    "not_found": NOT_FOUND})


def test_a_pick_maps_through_the_latest_list():
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("play_music", {"query": "Thunder on the Mountain"}, cid="c2")],
                  [_call("play_music", {"query": "Thunder on the Mountain", "pick": 1}, cid="c3")])
    svc = ToolService(UNDECIDED, OTHER_LIST, PLAYED)
    ev = _run(MUSIC, model, svc)
    assert svc.posts[2][1]["pick"]["uri"] == THUNDER["uri"] and _spoken(ev).startswith("Dry run")


def test_a_pick_out_of_the_latest_list_is_refused(caplog):
    """The first list had three; the latest has two: pick 3 is refused."""
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = Model([_call("play_music", {"query": "Spirit on the Water"})],
                  [_call("play_music", {"query": "Thunder on the Mountain"}, cid="c2")],
                  [_call("play_music", {"query": "Thunder on the Mountain", "pick": 3}, cid="c3")])
    svc = ToolService(UNDECIDED, OTHER_LIST)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev).startswith("I couldn't tell which one you meant.") and len(svc.posts) == 2
    assert _events(caplog, "music_pick_refused")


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
                  [_call("control_music", {"action": "pause"}, cid="c2")],     # not offered: rejected
                  [_call("control_music", {"action": "pause"}, cid="c3")],
                  [_call("control_music", {"action": "pause"}, cid="c4")])     # the budget is 4 since M61-step2
    ev = _run(MUSIC, model, ToolService(UNDECIDED))
    assert _spoken(ev) == COULDNT and len(model.calls) == 4           # no fifth, tool-less call
    assert [e["cause"] for e in _events(caplog, "music_no_tool_call")] == ["budget_exhausted"]


def test_parallel_calls_search_then_pick_in_one_round_plays_the_pick():
    model = Model([_call("play_music", {"query": "Spirit on the Water"}),
                   _call("play_music", {"query": "Spirit on the Water", "pick": 2}, cid="c2")])
    svc = ToolService(UNDECIDED, PLAYED)
    ev = _run(MUSIC, model, svc)
    assert svc.posts[1][1]["pick"]["uri"] == SPIRITS["uri"] and _spoken(ev).startswith("Dry run")
    assert len(model.calls) == 1


def test_parallel_calls_three_undecided_searches_end_the_turn():
    model = Model([_call("play_music", {"query": "Spirit on the Water"}),
                   _call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan"}, cid="c2"),
                   _call("play_music", {"query": "Spirits on the Water", "artist": "Bob Dylan"}, cid="c3")])
    ev = _run(MUSIC, model, ToolService(UNDECIDED, UNDECIDED, UNDECIDED))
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


def test_outside_an_agent_run_play_music_offers_no_candidate_round():
    """Direct dispatch (music_another) and any call without a Turn (home):
    a pick argument ignored, never a candidate round. Since M61-step2 the
    candidates are asked for, to name them: the result is a failure with a
    hand-back note, which only a delegated run offered the hand-back uses."""
    svc = ToolService(PLAYED)
    with patch("tools.httpx.AsyncClient", new=svc):
        asyncio.run(tools.execute("play_music", {"query": "another", "kind": "another"}))
    assert svc.posts[0][1] == {"query": "another", "kind": "another"}
    svc = ToolService(UNDECIDED)
    with patch("tools.httpx.AsyncClient", new=svc):
        out = asyncio.run(tools.execute("play_music", {"query": "x", "pick": 1}))
    assert "pick" not in svc.posts[0][1] and svc.posts[0][1]["candidates"] == tools.MAX_CANDIDATES
    assert out.continue_turn is False and out.failed is True
    assert out.text.startswith(f"[Could not play music: {NOT_FOUND}]")
    assert out.handback.startswith('No exact match for the play "x"; ')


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


def test_music_candidates_when_nothing_is_exact(search_env):
    search_env.search = {"Spirits in the Water": DYLAN}       # both score 0.74: played on score before M61-step2
    r = TestClient(ts.app).post("/music", json={"query": "Spirits in the Water", "media_type": "track",
                                                "candidates": 8})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "undecided" and search_env.calls == []          # nothing played
    assert [c["uri"] for c in body["candidates"]] == ["ytmusic://track/S1", "ytmusic://track/S2"]   # no floor
    assert body["candidates"][0]["uri"] == "ytmusic://track/S1"
    assert set(body["candidates"][0]) == {"name", "artist", "media_type", "uri", "providers", "library", "score"}


def test_music_without_candidates_answers_as_before(search_env):
    search_env.search = {"Spirits in the Water": DYLAN}
    r = TestClient(ts.app).post("/music", json={"query": "Spirits in the Water", "media_type": "track"})
    assert r.status_code == 502 and r.json()["detail"].startswith("I couldn't find a track called")


def test_music_candidates_have_no_floor(search_env):
    """M61-step2, scope 1: a candidate far under any old floor is still
    offered; with none found the answer is the not-found, nothing played."""
    search_env.search = {"zzqx": {"albums": [_album("Totally Different", ["Nobody"], "ytmusic://album/Z")]}}
    r = TestClient(ts.app).post("/music", json={"query": "zzqx", "media_type": "album", "candidates": 8})
    assert r.status_code == 200 and r.json()["status"] == "undecided", r.text
    [c] = r.json()["candidates"]
    assert c["uri"] == "ytmusic://album/Z" and c["score"] < 0.45
    search_env.search = {}
    r = TestClient(ts.app).post("/music", json={"query": "zzqx", "media_type": "album", "candidates": 8})
    assert r.status_code == 502 and search_env.calls == []
    assert r.json()["detail"] == "I couldn't find an album called zzqx in Music Assistant."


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
    t.write_text(t.read_text().replace("    # The music agent: a play_music search, a second search after a\n"
                                       "    # numbered candidate list (M61-step2), a pick from the list (M43), and\n"
                                       "    # one more when the player was not on the house's speaker list (M56).\n"
                                       "    music: 4\n", ""))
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


# ── fix round 1 (the rulings on test round 1) ────────────────────────────────

# F1: "none of these" is a pick, and it ends on the search's not-found sentence.

def test_pick_zero_ends_on_the_not_found_sentence(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = Model([_call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan"})],
                  [_call("play_music", {"query": "Spirit on the Water", "pick": 0}, cid="c2")])
    svc = ToolService(UNDECIDED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev) == f"I couldn't play that. {NOT_FOUND}" and len(svc.posts) == 1
    assert [e["offered"] for e in _events(caplog, "music_pick_none")] == [3]
    assert "candidates" in model.calls[1]["messages"][-1]["content"] \
        and "pick 0 if none" in model.calls[1]["messages"][-1]["content"]


def test_pick_zero_with_no_list_in_the_turn_is_refused():
    svc = ToolService()
    ev = _run(MUSIC, Model([_call("play_music", {"query": "jazz", "pick": 0})]), svc)
    assert _spoken(ev) == "I couldn't tell which one you meant." and svc.posts == []


# The ten candidate rounds of M43's first test (docs/sprint/M43-fix1.md): the
# station names and requests as logged, scored by the real resolver. The
# right picks scored 0.74, the wrong ones 0.53 to 0.62 here (0.50 to 0.66 live).
STATIONS = {"radio": [{"name": n, "uri": f"library://radio/{i}", "media_type": "radio", "provider": "library",
                       "provider_mappings": [{"provider_domain": "pandora"}]}
                      for i, n in enumerate(["Groove Armada Radio", "Nujabes Radio", "Orbital Radio",
                                             "Weezer Radio", "Thievery Corporation Radio"])]}


# M61-step2 removed the candidate floor these rows set (F1): the model sees
# every station and picks or picks 0; the exact radio rule plays the one
# exact row with no round.
@pytest.mark.parametrize("asked,exact,first", [
    ("Mushroom Jazz radio", None, None),                      # wrong pick live: Nujabes Radio
    ("zzqx florbent radio station", None, None),              # wrong: Orbital Radio for nonsense
    ("Late evening from Radio", None, None),                  # wrong: Weezer Radio
    ("Orbital Radio Station", "Orbital Radio", "Orbital Radio"),
    ("Clay Thief Recreperation Radio", None, "Thievery Corporation Radio"),
])
def test_every_station_is_offered_and_only_the_exact_one_plays(asked, exact, first):
    mr = ts.music_resolve
    q = mr.normalize(asked)
    ranked = mr.rank(mr.candidates_from_search(STATIONS), q, "radio")
    offered = [c["name"] for c in ts._candidates(ranked, 8)]
    assert sorted(offered) == sorted(c["name"] for c in STATIONS["radio"])
    if first:
        assert offered[0] == first
    winner = mr.exact_match(ranked, q, "radio")
    assert (winner.name if winner else None) == exact


def test_the_retired_floors_are_gone_from_the_resolver_policy():
    fields = type(ts.music_resolve.policy()).model_fields
    assert not {"candidate_min_score", "play_min_score", "coverage_min"} & set(fields)
    assert "hint_min_score" in fields


def test_undecided_carries_the_502_sentence(search_env):
    search_env.search = {"Spirits in the Water": DYLAN}
    body = {"query": "Spirits in the Water", "media_type": "track"}
    plain = TestClient(ts.app).post("/music", json=body)
    asked = TestClient(ts.app).post("/music", json={**body, "candidates": 5})
    assert plain.status_code == 502 and asked.json()["status"] == "undecided"
    assert asked.json()["not_found"] == plain.json()["detail"]


def test_a_weak_match_is_offered_not_refused(search_env):
    """Before M61-step2 this was a 502 under the candidate floor."""
    search_env.search = {"Destiny Waving": {"albums": [_album("Destiny Wave", ["Peaky Triangle"], "ytmusic://album/P")]}}
    r = TestClient(ts.app).post("/music", json={"query": "Destiny Waving", "artist": "Ulrich Schnauss",
                                                "media_type": "album", "candidates": 8})
    assert r.status_code == 200 and search_env.calls == []
    assert [c["uri"] for c in r.json()["candidates"]] == ["ytmusic://album/P"]
    assert r.json()["not_found"] == ("I couldn't find an album called Destiny Waving by Ulrich Schnauss in Music "
                                     "Assistant. The closest I found was Destiny Wave by Peaky Triangle.")


# F2: a separate artist is searched as "X by Y" on /music.

DESTINY = {"Destiny Waving": {"albums": [_album("DESTINY WAVE", [], "ytmusic://album/DW")]},
           "Destiny Waving by Ulrich Schnauss": {"albums": [
               _album("Destiny Waiving", ["Ulrich Schnauss", "Mark Peters"], "ytmusic://album/R")]}}


def test_a_separate_artist_searches_title_by_artist_on_music(search_env):
    """inc-1019: with the artist passed apart only "Destiny Waving" was
    searched and a stranger's "DESTINY WAVE" won (0.86)."""
    search_env.search = dict(DESTINY)
    r = TestClient(ts.app).post("/music", json={"query": "Destiny Waving", "artist": "Ulrich Schnauss",
                                                "media_type": "album", "candidates": 8})
    assert r.status_code == 200, r.text
    # M61-step2: a misspelling is offered, first, not played
    assert r.json()["status"] == "undecided" and r.json()["candidates"][0]["name"] == "Destiny Waiving"
    # stage 2, the artist's works, runs too: nothing in stage 1 was exact
    assert [s[0] for s in search_env.searches] == ["Destiny Waving by Ulrich Schnauss", "Destiny Waving",
                                                   "Ulrich Schnauss"]


@pytest.mark.parametrize("query,artist", [
    ("Destiny Waving", "Ulrich Schnauss"), ("Stand by Me", "Ben E. King"), ("Abbey Road", "The Beatles"),
    ("Abbey Road on YouTube Music", "The Beatles"), ("Spirit on the Water by Bob Dylan", "Bob Dylan"),
])
def test_normalize_combines_as_if_the_artist_was_said(query, artist):
    mr = ts.music_resolve
    said = query if query.endswith(f"by {artist}") else query.replace(" on YouTube Music", "") + f" by {artist}" \
        + (" on YouTube Music" if "YouTube" in query else "")
    assert mr.normalize(query, artist, combine_artist=True) == mr.normalize(said)
    assert mr.normalize("Destiny Waving", "Ulrich Schnauss").text == "Destiny Waving"     # the default, as before


# F7 (fix round 2): an artist the query already names is not appended.

def _artist(name, uri):
    return {"name": name, "uri": uri, "media_type": "artist", "provider": "library",
            "provider_mappings": [{"provider_domain": "filesystem_local"}]}


BARE = {   # e2e2's lines: the album by the band won 0.94 / 1.01 over the artist once combined
    "Pink Floyd": {"artists": [_artist("Pink Floyd", "library://artist/81")],
                   "albums": [_album("Pink Floyd at Pompeii - MCMLXXII", ["Pink Floyd"], "ytmusic://album/PF")]},
    "Portishead": {"artists": [_artist("Portishead", "library://artist/40")],
                   "albums": [_album("Portishead", ["Portishead"], "ytmusic://album/PH")]},
}


@pytest.mark.parametrize("band", ["Pink Floyd", "Portishead"])
def test_a_bare_artist_passed_as_query_and_artist_plays_the_artist(search_env, band):
    """F7: {"query": band, "artist": band}, no media_type, was searched as
    "<band> by <band>" and an album by the band beat the artist."""
    search_env.search = {band: BARE[band], f"{band} by {band}": BARE[band]}
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        r = TestClient(ts.app).post("/music", json={"query": band, "artist": band})
    assert r.status_code == 200, r.text
    assert r.json()["resolved"]["media_type"] == "artist" and r.json()["resolved"]["name"] == band
    assert {s[0] for s in search_env.searches} == {band}                   # one search per type, all bare


JJ_RADIO = {"radio": [{"name": "Justin Johnson Radio", "uri": "library://radio/252", "media_type": "radio",
                       "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]}]}


def test_a_station_named_for_its_artist_scores_as_before_fix_1():
    """F7: "Justin Johnson Radio" + artist "Justin Johnson" fell to 0.74."""
    mr = ts.music_resolve
    cands = mr.candidates_from_search(JJ_RADIO)
    now = mr.rank(cands, mr.normalize("Justin Johnson Radio", "Justin Johnson", combine_artist=True), "radio")
    before = mr.rank(mr.candidates_from_search(JJ_RADIO), mr.normalize("Justin Johnson Radio", "Justin Johnson"),
                     "radio")
    assert now[0].score == before[0].score >= 0.75            # the retired play floor
    assert mr.exact_match(now, mr.normalize("Justin Johnson Radio", "Justin Johnson", combine_artist=True),
                          "radio").uri == "library://radio/252"


def test_a_station_named_for_its_artist_plays(search_env):
    search_env.station_item = None                     # no exact name: search and score
    search_env.search = {"Justin Johnson Radio": JJ_RADIO, "Justin Johnson Radio by Justin Johnson": JJ_RADIO}
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        r = TestClient(ts.app).post("/music", json={"query": "Justin Johnson Radio", "artist": "Justin Johnson",
                                                    "media_type": "radio"})
    assert r.status_code == 200, r.text
    assert search_env.calls[0][2]["media_id"] == "library://radio/252"
    assert [s[0] for s in search_env.searches] == ["Justin Johnson Radio"]


@pytest.mark.parametrize("query,artist,combined", [
    ("Pink Floyd", "Pink Floyd", False), ("Justin Johnson Radio", "Justin Johnson", False),
    ("The Beatles", "Beatles", False), ("Portishead Radio", "portishead", False),
    ("Destiny Waving", "Ulrich Schnauss", True),
    ("Steels", "Eels", True),                          # whole words, not a substring
])
def test_normalize_skips_the_combine_when_the_query_names_the_artist(query, artist, combined):
    q = ts.music_resolve.normalize(query, artist, combine_artist=True)
    if combined:
        assert (q.text, q.name, q.artist) == (f"{query} by {artist}", query, artist)
    else:
        assert (q.text, q.name, q.artist) == (query, query, artist)     # as before fix 1


def test_the_live_pin_holds_for_the_station_named_for_its_artist(tmp_path):
    """The pinned row, sent as home sent it in e2e2 (artist apart, no
    sentence): the same answer and reads as the pin."""
    row = next(r for r in _PIN_ROWS if r["id"] == "eval-we-play-justin-johnson-radio-on-pandora")
    body = {k: v for k, v in _snap.live_args(row, _SNAPSHOT).items() if k != "said"}
    body["artist"] = "Justin Johnson"
    with _snap.offline_env(_SNAPSHOT, tmp_path) as replay:
        r = TestClient(ts.app).post("/music", json=body)
    want = _PINNED[row["id"]]
    assert (r.status_code, r.json(), [[c, a] for c, a in replay.calls]) == \
        (want["status"], want["answer"], want["ma_reads"])


from tests import music_snapshot as _snap  # noqa: E402
from tests.test_music_live_pin import PINNED as _PINNED, SNAP as _SNAPSHOT  # noqa: E402

_PIN_ROWS = [r for r in _snap.corpus_rows() if r["id"] in _PINNED and _snap.live_args(r, _SNAPSHOT)]
_BY_ROWS = [r for r in _PIN_ROWS if r["expect"].get("artist")]


@pytest.mark.parametrize("row", _BY_ROWS, ids=[r["id"] for r in _BY_ROWS])
def test_the_live_pin_holds_with_the_artist_passed_apart(row, tmp_path):
    """Every pinned "X by Y" row, sent as the music agent sends it (query X,
    artist Y): the same answer and the same Music Assistant reads as the
    combined query the pin was written with."""
    body = _snap.live_args(row, _SNAPSHOT)
    body = {**body, "query": row["expect"]["name"], "artist": row["expect"]["artist"]}
    with _snap.offline_env(_SNAPSHOT, tmp_path) as replay:
        r = TestClient(ts.app).post("/music", json=body)
    want = _PINNED[row["id"]]
    assert (r.status_code, r.json(), [[c, a] for c, a in replay.calls]) == \
        (want["status"], want["answer"], want["ma_reads"])


# F3: home's play_music, terminal and verified, with no candidate round.

HOME = agents.AGENTS["home"]


def test_home_menu_has_play_music_without_pick():
    home_def = next(t for t in HOME.tool_defs() if t["function"]["name"] == "play_music")
    music_def = next(t for t in MUSIC.tool_defs() if t["function"]["name"] == "play_music")
    assert "pick" not in home_def["function"]["parameters"]["properties"]
    assert "candidates" not in home_def["function"]["description"]
    assert "pick" in music_def["function"]["parameters"]["properties"]
    # The catalog is untouched: the music agent's copy differs only in
    # player's wording, the speaker list's (M56).
    catalog = tools.TOOL_DEFINITIONS[[t["function"]["name"] for t in tools.TOOL_DEFINITIONS].index("play_music")]
    assert tools.with_speaker_list(catalog) == music_def and catalog != music_def


def test_home_play_music_takes_no_pick_and_its_miss_is_terminal():
    model = Model([_call("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan", "pick": 1})])
    svc = ToolService((502, {"detail": NOT_FOUND}))
    ev = _run(HOME, model, svc)
    assert svc.posts[0][1] == {"query": "Spirit on the Water", "artist": "Bob Dylan",
                               "candidates": tools.MAX_CANDIDATES}
    assert _spoken(ev) == f"I couldn't play that. {NOT_FOUND}" and len(model.calls) == 1


def test_a_play_delegated_to_home_plays():
    text, terminal, failed, _ = _run(HOME, Model([_call("play_music", {"query": "Spirit on the Water"})]),
                                  ToolService(PLAYED), delegated=True)
    assert text.startswith("Dry run: would play the track Spirit on the Water") and terminal and not failed


# F4: a pick inherits the search's player and shuffle.

def test_a_pick_without_a_player_inherits_the_searchs():
    model = Model([_call("play_music", {"query": "Spirit on the Water", "player": "the Kitchen", "shuffle": True})],
                  [_call("play_music", {"query": "Spirit on the Water", "pick": 1}, cid="c2")])
    svc = ToolService(UNDECIDED, PLAYED)
    _run(MUSIC, model, svc)
    assert svc.posts[1][1]["player"] == "the Kitchen" and svc.posts[1][1]["shuffle"] is True


def test_a_pick_with_its_own_player_keeps_it():
    model = Model([_call("play_music", {"query": "Spirit on the Water", "player": "the Kitchen"})],
                  [_call("play_music", {"query": "Spirit on the Water", "pick": 1, "player": "office"}, cid="c2")])
    svc = ToolService(UNDECIDED, PLAYED)
    _run(MUSIC, model, svc)
    assert svc.posts[1][1]["player"] == "office" and "shuffle" not in svc.posts[1][1]
