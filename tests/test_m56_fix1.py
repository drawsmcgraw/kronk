"""Work item M56, fix round 1 (docs/sprint/M56-criteria.md, "Test rulings";
docs/sprint/M56-test.md):

  - F1: on the voice shim only, the music blueprint's appended clause
    (" in the <room>" / " on the <own player>", kronk_text) comes off the
    user's sentence and becomes the request's heard room (or own player):
    the origin tool_service's origin rungs play on when the model names no
    speaker, and one fact line after the speaker lists. Chat, a stamped
    request and a text with no such clause are untouched. The cases are
    tests/test_blueprint_handoff.py's rendered texts.
  - F2: the block's header and the music agent's `player` description say
    a name on neither list goes as said.
  - F3: a name pick of a player that is its room's one player is spoken as
    the room.
  - F4: music_no_tool_call's after_candidates only after a candidate round;
    a refusal ending has after_refusal.
Offline: stubbed HA, model and tool_service; no socket.
"""
import asyncio
import logging
from unittest.mock import AsyncMock, patch

import pytest

import agents
import origin
import tools
import tool_service.main as ts
from tests import ha_template_env as hte
from tests.test_blueprint_handoff import DEFAULT, GRIT, SHAPES, SPIRIT, _handoff, _registry
from tests.test_direct_dispatch import client  # noqa: F401  (fixture)
from tests.test_m43_music_agent import MUSIC, PLAYED, UNDECIDED, Model, _call, _events, _spoken
from tests.test_m56_speaker_list import (BASEMENT, BLOCK, HA_AREAS, KITCHEN, LISTING, OFFICE, PLAYERS,
                                         REFUSED, SONOS, _ListService, _system)

ROOMS = ["Basement Theater", "Kitchen", "Office"]
NAMES = [p["name"] for p in PLAYERS]


# ── F1: the clause, from the blueprint's own rendered texts ─────────────────

def _listing(reg):
    raw = hte.environment(reg).from_string(ts._players_template(None)).render()
    players, _, ha_areas = ts.parse_player_payload_areas(raw)
    return players, ha_areas, ts.speaker_list(players)


# shape id -> what the clause says: ("area", room) | ("player", own player name) | None (no clause)
HEARD = {
    "own-player-alone-in-room": ("area", "Kitchen"),
    "own-player-alone-in-room-office": ("area", "Office"),
    "own-player-after-fix-1": ("area", "Basement Theater"),
    "own-player-room-without-player": ("player", "basement voice pe ma"),
    "own-player-plus-another-in-room": ("player", "kitchen voice pe ma"),
    "own-player-room-with-sync-group": ("player", "satellite 1 ma"),
    "own-player-in-another-room": ("player", "basement voice pe ma"),
    "no-own-player-room-with-player": ("area", "Office"),
    "no-own-player-room-with-sync-group": ("area", "Office"),
    "no-own-player-room-without-player": None,
    "named-target": None,
}


def test_every_rendered_shape_is_listed():
    assert set(HEARD) == {s[0] for s in SHAPES}


@pytest.mark.parametrize("shape", SHAPES, ids=[s[0] for s in SHAPES])
def test_the_clause_comes_off_and_is_where_it_was_heard(shape):
    sid, reg, sat, sentence, named, want_text, want_player = shape
    text = _handoff(reg, sat, sentence, named)["kronk_text"]
    assert text == want_text
    players, ha_areas, listing = _listing(reg)
    hit = origin.handoff_clause(text, listing["rooms"], [p["name"] for p in listing["players"]])
    if HEARD[sid] is None:
        assert hit is None                      # no clause: the text is untouched
        return
    said, heard = hit
    assert said == sentence                     # the model reads the user's sentence alone
    kind, value = HEARD[sid]
    assert heard == (origin.Origin(None, value, clause=f" in the {value}") if kind == "area"
                     else origin.Origin(None, None, player=value, clause=f" on the {value}"))
    # The model names no speaker: tool_service's origin rungs play where the
    # blueprint itself would have (its mass_player_entity_id).
    req = ts.MusicRequest(query="x", said=said, origin_area=heard.area, origin_player=heard.player,
                          player_listed=True)
    with patch.object(ts, "MUSIC_DEFAULT_PLAYER", DEFAULT):
        targets, _, source = ts.resolve_play_target(req, players, None, ha_areas)
    assert [t["entity_id"] for t in targets] == [want_player] and source == "origin"


def test_a_title_holding_on_the_keeps_its_words():
    """The Spirit incident's hand-off: only the room comes off."""
    v = _handoff(_registry("basement_theater"), "kitchen_pe", SPIRIT, named="Water by Bob Dylan.",
                 trigger_id="track")
    _, _, listing = _listing(_registry("basement_theater"))
    said, heard = origin.handoff_clause(v["kronk_text"], listing["rooms"],
                                        [p["name"] for p in listing["players"]])
    assert said == SPIRIT and heard.area == "Kitchen"


@pytest.mark.parametrize("text,said,area", [
    ("Play some jazz on the sonos. in the Kitchen", "Play some jazz on the sonos.", "Kitchen"),   # F1, rows 32/40/41
    ("Play journey on the sonos. in the Office", "Play journey on the sonos.", "Office"),         # rows 43/44
    ("play some jazz on the sonos in the Kitchen", "play some jazz on the sonos", "Kitchen"),      # the bench's stand-in
    ("Play the album The Day Before by DJ Day on Sonos Move Dirt. in the Kitchen",
     "Play the album The Day Before by DJ Day on Sonos Move Dirt.", "Kitchen"),                    # the incident
    ("Play some music. in the Basement Theater", "Play some music.", "Basement Theater"),
])
def test_the_live_shapes(text, said, area):
    assert origin.handoff_clause(text, ROOMS, NAMES) == (said, origin.Origin(None, area, clause=f" in the {area}"))


@pytest.mark.parametrize("text", [
    "play some jazz in the kitchen.",           # the user's own words: lower case, a full stop
    "play some jazz in the kitchen",
    "Play some jazz in the Kitchen.",
    "Play the song Spirit on the Water",
    "Play some jazz in the Bedroom",            # an area with no player is not a clause kronk_text writes
    "Play some jazz on the Sonos Move Dirt",    # not a player's name
    " in the Kitchen",                          # nothing before it
    "play some jazz",
])
def test_anything_else_is_not_the_clause(text):
    assert origin.handoff_clause(text, ROOMS, NAMES) is None


def test_the_longest_room_wins():
    said, heard = origin.handoff_clause("Play jazz. in the Back Office", ["Office", "Back Office"], [])
    assert said == "Play jazz." and heard.area == "Back Office"


def test_the_fact_line():
    assert origin.heard_line(origin.Origin(None, "Kitchen", clause=" in the Kitchen")) == "This request was heard in the Kitchen."
    assert origin.heard_line(origin.Origin(None, None, player="Satellite1 d8d1bc", clause=" on the Satellite1 d8d1bc")) == \
        "This request was heard by the Satellite1 d8d1bc."
    assert origin.heard_line(origin.Origin("dev", "Kitchen")) is None        # a stamp: no line (A1 stands)
    assert origin.heard_line(None) is None


# ── F1: the voice shim ───────────────────────────────────────────────────────

def _shim(client, path, text, system=None, listing=LISTING):  # noqa: F811
    import orchestrator.main as orch
    seen = {}

    async def collect(text, model, context=None, req_origin=None, said=None, voice=False):
        seen.update(text=text, said=said, origin=req_origin, voice=voice)
        return "ok"
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": text}]
    read = AsyncMock(return_value=listing)
    with patch.object(orch, "_ollama_collect", new=collect), patch.object(agents, "speaker_listing", new=read):
        resp = client.post(path, json={"model": "kronk", "stream": False, "messages": msgs})
    assert resp.status_code == 200
    return seen, read.await_count


def test_the_voice_shim_takes_the_clause_off_and_sets_the_heard_room(client):  # noqa: F811
    seen, reads = _shim(client, "/voice/api/chat", "Play some jazz on the sonos. in the Kitchen")
    assert seen["text"] == seen["said"] == "Play some jazz on the sonos."
    assert seen["origin"] == origin.Origin(None, "Kitchen", clause=" in the Kitchen") and reads == 1


def test_chat_is_untouched(client):  # noqa: F811
    seen, reads = _shim(client, "/api/chat", "Play some jazz on the sonos. in the Kitchen")
    assert seen["text"] == "Play some jazz on the sonos. in the Kitchen" and seen["origin"] is None
    assert reads == 0


def test_a_stamp_wins_and_the_text_is_untouched(client):  # noqa: F811
    stamp = "[kronk-origin] device=ac6dd1f1c8cf1d229cda0f42224a2013 area=Office"
    seen, reads = _shim(client, "/voice/api/chat", "Play some jazz in the Kitchen", system=stamp)
    assert seen["text"] == "Play some jazz in the Kitchen"
    assert seen["origin"] == origin.Origin("ac6dd1f1c8cf1d229cda0f42224a2013", "Office") and reads == 0


def test_a_failed_list_read_leaves_the_text(client):  # noqa: F811
    seen, reads = _shim(client, "/voice/api/chat", "Play some jazz. in the Kitchen", listing=None)
    assert seen["text"] == "Play some jazz. in the Kitchen" and seen["origin"] is None and reads == 1


def test_a_text_with_no_clause_reads_nothing(client):  # noqa: F811
    seen, reads = _shim(client, "/voice/api/chat", "play some jazz")
    assert seen["text"] == "play some jazz" and seen["origin"] is None and reads == 0


def test_a_hand_off_end_to_end_on_the_voice_mount(client, caplog, monkeypatch):  # noqa: F811
    """Through the real pipeline: routing and the model read the sentence,
    the music agent gets the fact line, /music gets the heard room and the
    sentence as said, and the request event keeps the text as it arrived
    (voice_replay.kronk_evidence finds the request by it)."""
    import telemetry
    monkeypatch.setattr(telemetry, "RECORD_TEXT", True)
    caplog.set_level(logging.INFO, logger="kronk.events")
    text = "Play some jazz on the sonos. in the Kitchen"
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre", "player": "Sonos Move Derp"})])
    svc = _ListService(PLAYED)
    with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=svc), \
            patch.object(agents, "speaker_listing", new=AsyncMock(return_value=LISTING)):
        r = client.post("/voice/api/chat", json={"model": "kronk", "stream": False,
                                                  "messages": [{"role": "user", "content": text}]})
    assert r.status_code == 200
    assert model.calls[0]["messages"][-1] == {"role": "user", "content": "Play some jazz on the sonos."}
    # M61-step3: the heard room moved from the speaker block to the time message.
    assert _system(model).endswith(BLOCK) and "request was heard" not in _system(model)
    assert _time_message(model).endswith("]\nThis request was heard in the Kitchen.")
    sent = svc.posts[0][1]
    assert sent["origin_area"] == "Kitchen" and sent["said"] == "Play some jazz on the sonos."
    assert sent["player"] == "Sonos Move Derp"
    (req,) = _events(caplog, "request")
    assert req["text_preview"] == text
    (o,) = _events(caplog, "origin")
    assert o["area"] == "Kitchen" and o["handoff"] is True and o["device"] is None


# ── F1: the music run and the payload ────────────────────────────────────────

def _run_from(o, model, svc):
    async def go():
        with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=svc), \
             patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
            with origin.scope(o):
                return [ev async for ev in agents.run_stream(MUSIC, "Play some jazz on the sonos.", [])]
    return asyncio.run(go())


def _time_message(model):
    return model.calls[0]["messages"][-2]["content"]


def test_the_heard_room_is_one_line_after_the_time_and_travels_as_the_origin():
    """M61-step3: the line moved from after the speaker lists (the system
    text) to the time message, so another room keeps the system text's bytes."""
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre"})])
    svc = _ListService(PLAYED)
    _run_from(origin.Origin(None, "Kitchen", clause=" in the Kitchen"), model, svc)
    assert _system(model).endswith("\n\n" + BLOCK)
    assert _time_message(model).endswith("]\nThis request was heard in the Kitchen.")
    assert svc.posts[0][1]["origin_area"] == "Kitchen" and "origin_device" not in svc.posts[0][1]


def test_the_own_player_travels_as_origin_player():
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre"})])
    svc = _ListService(PLAYED)
    _run_from(origin.Origin(None, None, player="Home Assistant Voice 0ac919", clause=" on the Home Assistant Voice 0ac919"), model, svc)
    assert _system(model).endswith(BLOCK)
    assert _time_message(model).endswith("]\nThis request was heard by the Home Assistant Voice 0ac919.")
    assert svc.posts[0][1]["origin_player"] == "Home Assistant Voice 0ac919"
    assert "origin_area" not in svc.posts[0][1]


def test_a_stamped_request_gets_no_fact_line():
    model = Model([_call("play_music", {"query": "jazz", "kind": "genre"})])
    _run_from(origin.Origin("dev", "Kitchen"), model, _ListService(PLAYED))
    assert _system(model).endswith("\n\n" + BLOCK)
    assert "heard" not in _time_message(model)


def _target(player=None, **kw):
    req = ts.MusicRequest(query="x", player=player, player_listed=True, **kw)
    with patch.object(ts, "MUSIC_DEFAULT_PLAYER", OFFICE):
        targets, label, source = ts.resolve_play_target(req, PLAYERS, None, HA_AREAS)
    return [t["entity_id"] for t in targets], label, source


def test_a_named_speaker_beats_the_heard_room():
    assert _target("Sonos Move Derp", origin_area="Kitchen", said="Play some jazz on the sonos.")[0] == [SONOS]


def test_origin_player_is_the_own_device_rung():
    assert _target(origin_player="Home Assistant Voice 0ab117") == ([BASEMENT], "the Basement Theater speaker",
                                                                     "origin")
    assert _target(origin_player="Sonos Move Derp") == ([SONOS], "the Sonos Move Derp speaker", "origin")
    assert _target(origin_player="Nobody")[0::2] == ([OFFICE], "default")


# ── F2: the wording agrees with the prompt ───────────────────────────────────

def test_the_block_and_the_player_description_send_an_unlisted_name_as_said():
    header = agents.speaker_block(LISTING).split("\n", 1)[0]
    assert "on neither list goes as the user said it" in header and "plays only on" not in header
    desc = tools.PLAYER_FROM_LIST_DESCRIPTION
    assert "on neither list: exactly as the user said it" in desc and "Omit only when the user named none" in desc


def test_the_services_are_named_as_not_speakers():
    """Fix round 1's own bench: with the hand-off's room off the sentence,
    "Play French Cafe Radio on Pandora." sent player 'Pandora' and was
    refused (5 of 41 rows named a service so). The services come from
    tool_service's table, after the lists."""
    listing = dict(LISTING, services=ts.speaker_list(PLAYERS)["services"])
    block = agents.speaker_block(listing)
    assert block.startswith(BLOCK + "\n")
    assert block.endswith("\nMusic services, not speakers: Pandora, Spotify, YouTube Music. A service the user "
                          "named never goes in player; Kronk reads it from the sentence.")


# ── F3: a name pick of a room's one player is spoken as the room ─────────────

@pytest.mark.parametrize("player,label", [
    ("Home Assistant Voice 0ab117", "the Basement Theater speaker"),
    ("Home Assistant Voice 0ac919", "the Kitchen speaker"),
    ("Satellite1 d8d1bc", "the Office speaker"),
    ("Sonos Move Derp", "the Sonos Move Derp speaker"),          # no room: its name
    ("Basement Theater", "the Basement Theater speaker"),
])
def test_a_name_pick_is_spoken_as_its_room(player, label):
    assert _target(player)[1] == label


def test_a_player_sharing_its_room_keeps_its_name():
    players = PLAYERS + [ts._norm_player({"entity_id": "media_player.kitchen_sonos", "name": "Kitchen Sonos",
                                          "area": "Kitchen", "state": "idle", "type": "player"})]
    req = ts.MusicRequest(query="x", player="Home Assistant Voice 0ac919", player_listed=True)
    _, label, _ = ts.resolve_play_target(req, players, None, HA_AREAS)
    assert label == "the Home Assistant Voice 0ac919 speaker"


def test_without_the_flag_a_name_pick_keeps_its_name():
    req = ts.MusicRequest(query="x", player="Home Assistant Voice 0ab117")
    _, label, _ = ts.resolve_play_target(req, PLAYERS, None, HA_AREAS)
    assert label == "the Home Assistant Voice 0ab117 speaker"


# ── F4: the ending's fields ──────────────────────────────────────────────────

def _run_music(model, svc):
    async def go():
        with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=svc), \
             patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
            return [ev async for ev in agents.run_stream(MUSIC, "play some jazz on the bathroom boombox", [])]
    return asyncio.run(go())


def test_a_refusal_ending_is_not_counted_as_a_candidate_ending(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    call = {"query": "jazz", "player": "Bathroom Boombox"}
    _run_music(Model([_call("play_music", call)], [_call("play_music", call, cid="c2")]), _ListService(REFUSED))
    (e,) = _events(caplog, "music_no_tool_call")
    assert e["cause"] == "duplicate_call" and e["after_candidates"] is False and e["after_refusal"] is True


def test_a_candidate_ending_is_not_counted_as_a_refusal(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    call = {"query": "Spirit on the Water", "player": "Kitchen"}
    ev = _run_music(Model([_call("play_music", call)], [_call("play_music", call, cid="c2")]),
                    _ListService(UNDECIDED))
    (e,) = _events(caplog, "music_no_tool_call")
    assert e["after_candidates"] is True and e["after_refusal"] is False
    assert _spoken(ev).startswith("I couldn't tell which one you meant.")
