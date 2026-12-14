"""Work item M56: the music agent sees every speaker in the house and its
room with each request, picks the speaker itself, and Kronk plays only a
speaker or room on that list, sending an unknown name back to the model
once before it says it does not know it (docs/sprint/M56-criteria.md).

Covers, offline (no socket: stubbed HA, model and tool_service):
  - criterion 1, the block: GET /music/players' answer and the text built
    from it (exact, sorted, stable), a group and a player with no room, a
    failed read (no block, no flag), a name equal to a room (warning);
  - criterion 2, the check: with player_listed, rung 1, rung 2 and M22's
    exact no-speaker room on a strict key, everything else refused with
    player_refused and nothing played; without it, today's rungs;
  - criterion 3, the refusal round: back to the model once, a second
    refusal ends the turn, a refusal then candidates fits the round budget,
    and each agent's `player` wording.
The incident: docs/incidents/INVESTIGATION_2026-12-07_sonos_move_played_in_kitchen.md.
"""
import asyncio
import json
import logging
import random
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import agents
import config_loader
import tools
import tool_service.main as ts
from tests.test_m43_music_agent import (MUSIC, PLAYED, UNDECIDED, Model, ToolService, _call, _events,
                                        _run, _spoken)

HOME = agents.AGENTS["home"]
KITCHEN = "media_player.home_assistant_voice_0ac919_pe_01"
OFFICE = "media_player.satellite1_d8d1bc"
BASEMENT = "media_player.home_assistant_voice_0ab117"
SONOS = "media_player.sonos_move_derp_2"
CAMERON = "media_player.camerons_macbook_pro"


def _p(entity, name, area=None, type_="player", state="idle"):
    return ts._norm_player({"entity_id": entity, "name": name, "area": area, "state": state, "type": type_})


# The live list on 2026-12-12 (M56 review), less the Shields and the TV.
PLAYERS = [
    _p(KITCHEN, "Home Assistant Voice 0ac919", "Kitchen"),
    _p(OFFICE, "Satellite1 d8d1bc", "Office"),
    _p(BASEMENT, "Home Assistant Voice 0ab117", "Basement Theater"),
    _p(SONOS, "Sonos Move Derp"),
    _p(CAMERON, "Cameron’s MacBook Pro", type_=None),
]
HA_AREAS = ["Living Room", "Kitchen", "Bedroom", "Office", "Basement Theater"]


# ── criterion 1: the block ───────────────────────────────────────────────────

LISTING = {
    "players": [
        {"name": "Sonos Move Derp", "room": None, "group": False},
        {"name": "Home Assistant Voice 0ac919", "room": "Kitchen", "group": False},
        {"name": "Downstairs", "room": "Basement Theater", "group": True},
        {"name": "Home Assistant Voice 0ab117", "room": "Basement Theater", "group": False},
    ],
    "rooms": ["Kitchen", "Basement Theater"],
    "name_is_room": [],
}
# The header agrees with the prompt: a name on neither list goes as said (fix round 1, F2).
HEADER = ("[Speakers in the house: play_music's player is one name from these two lists, written exactly "
          "as here, with nothing added. A speaker or room the user named that is on neither list goes as "
          "the user said it, and Kronk will say it does not know it]")
BLOCK = (
    HEADER + "\n"
    "Speakers: Downstairs, Home Assistant Voice 0ab117, Home Assistant Voice 0ac919, Sonos Move Derp\n"
    "Rooms with a speaker: Basement Theater, Kitchen\n"
    "Downstairs is a group in the Basement Theater. Home Assistant Voice 0ab117 is in the Basement Theater. "
    "Home Assistant Voice 0ac919 is in the Kitchen. The others are in no room.\n"
    "A room with a group plays on its group."
)


def test_the_block_is_exact_and_sorted():
    assert agents.speaker_block(LISTING) == BLOCK


def test_the_block_is_the_same_bytes_for_the_same_list_in_any_order():
    for seed in range(5):
        shuffled = json.loads(json.dumps(LISTING))
        random.Random(seed).shuffle(shuffled["players"])
        random.Random(seed).shuffle(shuffled["rooms"])
        assert agents.speaker_block(shuffled).encode() == BLOCK.encode()


def test_no_group_no_group_line_and_no_room_line():
    listing = {"players": [{"name": "Sonos Move Derp", "room": None, "group": False}], "rooms": []}
    assert agents.speaker_block(listing) == (
        HEADER + "\n"
        "Speakers: Sonos Move Derp\n"
        "Rooms with a speaker: none")


def test_a_name_stands_alone_in_its_list():
    """First post-bench (M56 build): one line per player with its room in
    brackets was copied whole into player and refused."""
    block = agents.speaker_block(LISTING)
    assert "(" not in block.split("\n", 1)[1] and "\n- " not in block


def test_the_endpoint_answer_names_rooms_and_groups_only():
    players = PLAYERS + [_p("media_player.downstairs", "Downstairs", "Basement Theater", type_="group")]
    got = ts.speaker_list(players)
    assert got == {
        "players": [
            {"name": "Cameron’s MacBook Pro", "room": None, "group": False},
            {"name": "Downstairs", "room": "Basement Theater", "group": True},
            {"name": "Home Assistant Voice 0ab117", "room": "Basement Theater", "group": False},
            {"name": "Home Assistant Voice 0ac919", "room": "Kitchen", "group": False},
            {"name": "Satellite1 d8d1bc", "room": "Office", "group": False},
            {"name": "Sonos Move Derp", "room": None, "group": False},
        ],
        "rooms": ["Basement Theater", "Kitchen", "Office"],
        "name_is_room": [],
        "services": ["Pandora", "Spotify", "YouTube Music"],      # fix round 1
    }
    assert "state" not in json.dumps(got) and "media_player." not in json.dumps(got)


class _HA:
    """httpx stand-in for tool_service's HA template read."""
    payload: dict = {}

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        assert url.endswith("/api/template")
        body = _HA.payload

        class R:
            status_code = 200
            text = __import__("json").dumps(body)
        return R()


def test_get_music_players_reads_the_template_once():
    _HA.payload = {"players": [dict(p, area=p["area"]) for p in PLAYERS], "origin_key": "", "areas": HA_AREAS}
    with patch.object(ts.httpx, "AsyncClient", _HA), patch.object(ts, "HA_TOKEN", "t"):
        resp = TestClient(ts.app).get("/music/players")
    assert resp.status_code == 200
    assert resp.json() == ts.speaker_list(PLAYERS)


def test_a_name_equal_to_a_room_is_reported_and_logged(caplog):
    players = PLAYERS + [_p("media_player.office_sonos", "Office Speaker")]
    listing = ts.speaker_list(players)
    assert listing["name_is_room"] == ["Office Speaker"]          # strict key 'office' = the room's
    caplog.set_level(logging.WARNING, logger="agents")
    agents.speaker_block(listing)
    assert any("'Office Speaker' has the same name as a room" in r.getMessage() for r in caplog.records)


class _ListService(ToolService):
    """ToolService that also answers GET /music/players (or fails it)."""

    def __init__(self, *answers, listing=LISTING, status=200):
        super().__init__(*answers)
        self.listing, self.status, self.gets = listing, status, 0

    async def get(self, url, **kw):
        assert url.endswith("/music/players")
        self.gets += 1
        if isinstance(self.listing, Exception):
            raise self.listing
        from tests.test_m43_music_agent import _Resp
        return _Resp(self.status, self.listing)


def _system(model):
    return model.calls[0]["messages"][0]["content"]


def test_the_music_run_gets_the_block_after_the_facts_and_sends_the_flag(caplog):
    model = Model([_call("play_music", {"query": "Modern Times", "player": "Sonos Move Derp"})])
    svc = _ListService(PLAYED)
    _run(MUSIC, model, svc)
    system = _system(model)
    assert system.endswith("\n\n" + BLOCK) and system.index("ambient facts") < system.index(BLOCK)
    assert svc.gets == 1 and svc.posts[0][1]["player_listed"] is True


@pytest.mark.parametrize("failure", [ConnectionError("refused"), 503])
def test_a_failed_read_yields_no_block_and_no_flag(failure, caplog):
    caplog.set_level(logging.WARNING, logger="agents")
    model = Model([_call("play_music", {"query": "Modern Times", "player": "Sonos Move Derp"})])
    svc = (_ListService(PLAYED, listing=failure) if isinstance(failure, Exception)
           else _ListService(PLAYED, listing={"detail": "no"}, status=failure))
    ev = _run(MUSIC, model, svc)
    assert "[Speakers in the house" not in _system(model)
    assert "player_listed" not in svc.posts[0][1]
    assert _spoken(ev).startswith("Dry run")                             # plays as today
    assert any("speaker list unavailable" in r.getMessage() for r in caplog.records)


def test_home_never_reads_the_list_or_sends_the_flag():
    model = Model([_call("play_music", {"query": "Modern Times", "player": "the sonos"})])
    svc = _ListService(PLAYED)
    _run(HOME, model, svc)
    assert svc.gets == 0 and "player_listed" not in svc.posts[0][1]
    assert "[Speakers in the house" not in _system(model)


def test_a_delegated_music_run_gets_the_block_and_the_flag():
    model = Model([_call("play_music", {"query": "Modern Times", "player": "Kitchen"})])
    svc = _ListService(PLAYED)
    _run(MUSIC, model, svc, delegated=True)
    assert BLOCK in _system(model) and svc.posts[0][1]["player_listed"] is True


# ── criterion 2: the check ───────────────────────────────────────────────────

def _target(player, listed=True, said=None, origin_area=None):
    req = ts.MusicRequest(query="x", player=player, said=said, origin_area=origin_area, player_listed=listed)
    with patch.object(ts, "MUSIC_DEFAULT_PLAYER", KITCHEN):
        targets, _, source = ts.resolve_play_target(req, PLAYERS, None, HA_AREAS)
    return [t["entity_id"] for t in targets], source


@pytest.mark.parametrize("player,want", [
    ("Sonos Move Derp", SONOS),
    ("sonos move derp", SONOS),
    ("Sonos Move Derp.", SONOS),
    ("the Sonos Move Derp speaker", SONOS),
    ("Kitchen", KITCHEN),
    ("the office", OFFICE),
    ("Cameron's MacBook Pro", CAMERON),           # HA's name has a curly apostrophe
    ("Basement Theater.", BASEMENT),
])
def test_listed_names_and_rooms_play_where_they_name(player, want):
    assert _target(player) == ([want], "model")


def test_a_room_with_no_speaker_gets_m22s_sentence_not_a_refusal():
    with pytest.raises(HTTPException) as e:
        _target("Bedroom")
    assert not isinstance(e.value, ts.PlayerRefused)
    assert e.value.detail == ("The Bedroom has no Music Assistant speaker. "
                              "Rooms with a speaker: Basement Theater, Kitchen, Office.")


@pytest.mark.parametrize("player", ["Sonos Move Dirt", "Sonos Move Dirt in the Kitchen", "sonos",
                                    "Bathroom Boombox"])
def test_anything_else_is_refused(player):
    with pytest.raises(ts.PlayerRefused) as e:
        _target(player)
    assert e.value.status_code == 400 and e.value.spoken == player
    assert e.value.detail.startswith(f"I don't know a speaker or room called '{player}'. Speakers: ")


@pytest.mark.parametrize("player,want", [
    ("Sonos Move Dirt in the Kitchen", KITCHEN),       # rung 4, the incident
    ("sonos", SONOS),                                  # rung 3
])
def test_without_the_flag_the_substring_rungs_still_apply(player, want):
    assert _target(player, listed=False) == ([want], "model")


def test_with_the_flag_a_missing_player_keeps_said_origin_default():
    assert _target(None, said="Play the album X. in the Office") == ([OFFICE], "said")
    assert _target(None, origin_area="Basement Theater") == ([BASEMENT], "origin")
    assert _target(None) == ([KITCHEN], "default")


def test_the_strict_key():
    assert ts.strict_key("the Sonos Move Derp speaker.") == "sonos move derp"
    assert ts.strict_key("Cameron's MacBook Pro") == ts.strict_key("Cameron’s MacBook Pro") \
        == "camerons macbook pro"
    assert ts.strict_key("My Kitchen!") == "kitchen"
    assert ts.music_resolve.room_key("Sonos Move Derp.") == "sonos move derp."     # the M11 key is unchanged


def test_music_answers_a_refusal_with_the_marker_and_plays_nothing():
    _HA.payload = {"players": PLAYERS, "origin_key": "", "areas": HA_AREAS}
    called = []

    async def fake_call(*a, **kw):
        called.append(a)

    async def fake_ma(*a, **kw):
        called.append(a)
    with patch.object(ts.httpx, "AsyncClient", _HA), patch.object(ts, "HA_TOKEN", "t"), \
            patch.object(ts, "ha_call_service", new=fake_call), patch.object(ts, "ma_command", new=fake_ma):
        client = TestClient(ts.app)
        refused = client.post("/music", json={"query": "The Day Before", "player": "Sonos Move Dirt",
                                              "player_listed": True})
        bedroom = client.post("/music", json={"query": "The Day Before", "player": "Bedroom",
                                              "player_listed": True})
    assert refused.status_code == 400 and refused.json()["player_refused"] is True
    assert refused.json()["detail"].startswith("I don't know a speaker or room called 'Sonos Move Dirt'.")
    assert bedroom.status_code == 400 and "player_refused" not in bedroom.json()
    assert called == []


# ── criterion 3: the refusal round ───────────────────────────────────────────

REFUSAL = ("I don't know a speaker or room called 'Sonos Move Dirt'. Speakers: Home Assistant Voice 0ab117, "
           "Home Assistant Voice 0ac919, Sonos Move Derp. Rooms with a speaker: Basement Theater, Kitchen.")
REFUSED = (400, {"detail": REFUSAL, "player_refused": True})
SAID_REFUSAL = f"I couldn't play that. {REFUSAL}"


def test_a_first_refusal_goes_back_to_the_model_and_a_valid_second_call_plays(caplog):
    caplog.set_level(logging.INFO, logger="kronk.events")
    model = Model([_call("play_music", {"query": "The Day Before", "player": "Sonos Move Dirt"})],
                  [_call("play_music", {"query": "The Day Before", "player": "Sonos Move Derp"}, cid="c2")])
    svc = _ListService(REFUSED, PLAYED)
    ev = _run(MUSIC, model, svc)
    back = model.calls[1]["messages"][-1]
    assert back["role"] == "tool" and back["content"].startswith(f"[Speaker not on the list: {REFUSAL}]")
    assert tools.PLAYER_REFUSED_RETRY in back["content"]
    assert [p[1]["player"] for p in svc.posts] == ["Sonos Move Dirt", "Sonos Move Derp"]
    assert all(p[1]["player_listed"] for p in svc.posts)
    assert _spoken(ev).startswith("Dry run")
    assert [e["refusals"] for e in _events(caplog, "music_player_refused")] == [1]


def test_a_second_refusal_ends_the_turn_on_the_unknown_speaker_answer():
    model = Model([_call("play_music", {"query": "The Day Before", "player": "Sonos Move Dirt"})],
                  [_call("play_music", {"query": "The Day Before", "player": "Sonos Dirt"}, cid="c2")])
    svc = _ListService(REFUSED, REFUSED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev) == SAID_REFUSAL and len(svc.posts) == 2 and len(model.calls) == 2


def test_the_same_player_again_ends_on_the_refusal():
    call = {"query": "The Day Before", "player": "Bathroom Boombox"}
    model = Model([_call("play_music", call)], [_call("play_music", call, cid="c2")])
    svc = _ListService(REFUSED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev) == SAID_REFUSAL and len(svc.posts) == 1 and len(model.calls) == 2


def test_a_call_that_drops_the_player_after_a_refusal_keeps_todays_path():
    """Scope 3: a missing player keeps said / origin / default. The build's
    first form ended the turn here; on the second post-bench it refused
    'We play Justin Johnson Radio on Pandora.' (player 'Pandora', then none),
    which played right before M56, so it went."""
    model = Model([_call("play_music", {"query": "Justin Johnson Radio", "player": "Pandora"})],
                  [_call("play_music", {"query": "Justin Johnson Radio"}, cid="c2")])
    svc = _ListService(REFUSED, PLAYED)
    ev = _run(MUSIC, model, svc)
    assert len(svc.posts) == 2 and "player" not in svc.posts[1][1] and svc.posts[1][1]["player_listed"] is True
    assert _spoken(ev).startswith("Dry run") and len(model.calls) == 2


def test_a_refusal_then_candidates_fit_the_round_budget():
    # 3 since M56, 4 since M61-step2 (a second search): the refusal, the
    # candidates and the pick still fit with a round to spare.
    assert config_loader.current().tuning.agent_loop.max_rounds.for_agent("music") == 4
    model = Model([_call("play_music", {"query": "Spirit on the Water", "player": "Sonos Move Dirt"})],
                  [_call("play_music", {"query": "Spirit on the Water", "player": "Sonos Move Derp"}, cid="c2")],
                  [_call("play_music", {"query": "Spirit on the Water", "pick": 1}, cid="c3")])
    svc = _ListService(REFUSED, UNDECIDED, PLAYED)
    ev = _run(MUSIC, model, svc)
    assert _spoken(ev).startswith("Dry run") and len(model.calls) == 3
    assert svc.posts[2][1]["pick"]["uri"] == "ytmusic://track/S1"
    assert svc.posts[2][1]["player"] == "Sonos Move Derp" and svc.posts[2][1]["player_listed"] is True


def test_another_400_is_terminal_at_once():
    bedroom = (400, {"detail": "The Bedroom has no Music Assistant speaker. Rooms with a speaker: Kitchen."})
    model = Model([_call("play_music", {"query": "The Day Before", "player": "Bedroom"})])
    ev = _run(MUSIC, model, _ListService(bedroom))
    assert _spoken(ev) == "I couldn't play that. The Bedroom has no Music Assistant speaker. " \
                          "Rooms with a speaker: Kitchen." and len(model.calls) == 1


def test_home_keeps_the_as_said_wording_and_music_has_the_list_wording():
    home = next(t for t in HOME.tool_defs() if t["function"]["name"] == "play_music")
    music = next(t for t in MUSIC.tool_defs() if t["function"]["name"] == "play_music")
    home_player = home["function"]["parameters"]["properties"]["player"]["description"]
    music_player = music["function"]["parameters"]["properties"]["player"]["description"]
    assert "exactly as the user said it" in home_player and "list" not in home_player
    assert music_player == tools.PLAYER_FROM_LIST_DESCRIPTION and "speaker list" in music_player
    catalog = next(t for t in tools.TOOL_DEFINITIONS if t["function"]["name"] == "play_music")
    assert "exactly as the user said it" in catalog["function"]["parameters"]["properties"]["player"]["description"]


def test_the_prompt_reads_the_users_sentence_alone():
    """Fix round 1, F1: the hand-off's clause comes off the sentence before
    the model reads it, so the prompt's line about a trailing clause went
    (the heard room is a fact line in the speaker block)."""
    from prompt_defaults import PROMPTS
    line = next(l for l in PROMPTS["music"].splitlines() if l.startswith("- player:"))
    assert "speaker list" in line and "a name on no list goes as said" in line
    assert "where the request was heard" not in PROMPTS["music"] and "trailing" not in PROMPTS["music"]
