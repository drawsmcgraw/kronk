"""The blueprint's hand-off text to Kronk, rendered from the real blueprint
file and resolved by tool_service (sprint M22, criterion 1;
docs/incidents/INVESTIGATION_2026-11-19_basement_aerosmith.md, fix 2).

conversation.process cannot carry the satellite's device id, so the Kronk
music blueprint writes the target into the words (`kronk_text`, fork
changes 9 and 14). "The two tiers must agree" (tests/test_music_players.py)
covered resolution order but not this text: the basement satellite's room
was written into every hand-off although no Music Assistant player was in
it, and tool_service refused the room.

Each test renders the blueprint's own variables, in file order, through a
stand-in for HA's template engine over a fake registry
(tests/ha_template_env.py), then does what Kronk does with the text: the
model passes the words after "on the" / "in the" as play_music's `player`
(or nothing, for the bare sentence), and tool_service's resolve_players
picks the speakers from the player list its own template renders over the
same registry. The hand-off carries no origin.
"""
import re

import pytest
from fastapi import HTTPException

import tool_service.main as ts
from tests import ha_template_env as hte
from tests.ha_template_env import Device, Entity, Registry

KITCHEN_MA = "media_player.home_assistant_voice_0ac919_pe_01"
BASEMENT_MA = "media_player.home_assistant_voice_0ab117"
OFFICE_MA = "media_player.satellite1_d8d1bc"
DEFAULT = KITCHEN_MA


KITCHEN_OTHER = "media_player.kitchen_sonos"
OFFICE_GROUP = "media_player.office_sync_group"


def _registry(basement_ma_area=None, kitchen_other=False, office_group=False) -> Registry:
    """Kitchen and office pairs as in HA; the basement pair with its MA
    device's area as given (None: the registry before fix 1); a second
    office satellite with no MA player of its own; a garage satellite with
    no MA player in a room with none. `kitchen_other` adds a second MA
    player (not a group) in the Kitchen; `office_group` adds an MA sync
    group in the Office."""
    areas = {"kitchen": "Kitchen", "office": "Office", "basement_theater": "Basement Theater",
             "garage": "Garage"}
    dev, ent = {}, {}

    def satellite(key, name, area, mac, ma=None, ma_name=None, ma_area="same"):
        dev[f"{key}-esp"] = Device(name, area, connections=[("mac", mac)],
                                   identifiers=[("esphome", mac.replace(":", "").upper())])
        ent[f"assist_satellite.{key}"] = Entity(f"{key}-esp", "esphome")
        ent[f"media_player.{key}_esphome"] = Entity(f"{key}-esp", "esphome",
                                                    {"friendly_name": f"{name} media player"})
        if ma:
            dev[f"{key}-ma"] = Device(ma_name, area if ma_area == "same" else ma_area,
                                      identifiers=[("music_assistant", "up" + mac.replace(":", ""))])
            ent[ma] = Entity(f"{key}-ma", "music_assistant",
                             {"friendly_name": ma_name, "mass_player_type": "player"})

    satellite("kitchen_pe", "kitchen voice pe", "kitchen", "20:f8:3b:0a:c9:19", KITCHEN_MA, "kitchen voice pe ma")
    satellite("office_sat1", "satellite 1", "office", "14:c1:9f:d8:d1:bc", OFFICE_MA, "satellite 1 ma")
    satellite("basement_pe", "basement voice pe", "basement_theater", "20:f8:3b:0a:b1:17", BASEMENT_MA,
              "basement voice pe ma", ma_area=basement_ma_area)
    satellite("office_sat2", "office satellite 2", "office", "aa:bb:cc:00:00:02")
    satellite("garage_sat", "garage satellite", "garage", "aa:bb:cc:00:00:03")
    # A Music Assistant player in no area (a TV): listed, never a room.
    dev["tv"] = Device("SHIELD", None, identifiers=[("music_assistant", "up00044b82ea7c")])
    ent["media_player.shield_2"] = Entity("tv", "music_assistant",
                                          {"friendly_name": "SHIELD", "mass_player_type": "player"})
    if kitchen_other:
        dev["kitchen-sonos"] = Device("Kitchen Sonos", "kitchen",
                                      identifiers=[("music_assistant", "RINCON_000E58000001")])
        ent[KITCHEN_OTHER] = Entity("kitchen-sonos", "music_assistant",
                                    {"friendly_name": "Kitchen Sonos", "mass_player_type": "player"})
    if office_group:
        dev["office-group"] = Device("Office Sync", "office",
                                     identifiers=[("music_assistant", "syncgroup_office")])
        ent[OFFICE_GROUP] = Entity("office-group", "music_assistant",
                                   {"friendly_name": "Office Sync", "mass_player_type": "group"})
    return Registry(areas, dev, ent)


def _handoff(reg: Registry, satellite: str, sentence: str, named: str | None = None,
             trigger_id: str = "album", inputs: dict | None = None) -> dict:
    """The blueprint's variables up to kronk_text, for one request. Inputs
    the call leaves out take the blueprint's defaults, as HA does."""
    env = hte.environment(reg)
    slots = {"media_name": "x"}
    if named:
        slots["area_or_player_name"] = named
    trig = hte.Trigger(id=trigger_id, sentence=sentence, slots=slots, device_id=f"{satellite}-esp")
    return hte.run_variables(env, hte.blueprint_variable_blocks(), {"trigger": trig},
                             {"default_player_entity_id_input": DEFAULT, **(inputs or {})},
                             stop_after="kronk_text")


_SUFFIX = re.compile(r"^ (?:on|in) the (?P<target>.+)$")


def _kronk_resolves(reg: Registry, sentence: str, text: str, named: str | None) -> list[str]:
    """What Kronk plays the hand-off text on: the target words the text
    carries (the model's play_music `player`), through resolve_players
    against the player list tool_service's template gives for `reg`."""
    env = hte.environment(reg)
    raw = env.from_string(ts._players_template(None)).render()
    players, _, ha_areas = ts.parse_player_payload_areas(raw)
    assert text.startswith(sentence), text
    if text == sentence:
        spoken = named                   # the bare sentence, or a target the speaker named
    else:
        m = _SUFFIX.match(text[len(sentence):])
        assert m, f"unexpected hand-off suffix: {text!r}"
        spoken = m.group("target")
    targets, _ = ts.resolve_players(spoken, None, players, DEFAULT, ha_areas=ha_areas)
    return [t["entity_id"] for t in targets]


GRIT = "Play the album Get a Grit by Aerosmith."         # tests/voice_corpus.jsonl, inc-1119-…

SHAPES = [
    # id, registry, satellite, sentence, named target, expected hand-off text, expected player
    # Rung 2: the room's MA players are exactly the own player -> the room.
    ("own-player-alone-in-room", _registry("basement_theater"), "kitchen_pe", GRIT, None,
     f"{GRIT} in the Kitchen", KITCHEN_MA),
    ("own-player-alone-in-room-office", _registry("basement_theater"), "office_sat1", GRIT, None,
     f"{GRIT} in the Office", OFFICE_MA),
    ("own-player-after-fix-1", _registry("basement_theater"), "basement_pe", GRIT, None,
     f"{GRIT} in the Basement Theater", BASEMENT_MA),
    # Rung 3: an own player the room does not hold alone -> the player by name.
    ("own-player-room-without-player", _registry(None), "basement_pe", GRIT, None,
     f"{GRIT} on the basement voice pe ma", BASEMENT_MA),
    ("own-player-plus-another-in-room", _registry("basement_theater", kitchen_other=True), "kitchen_pe",
     GRIT, None, f"{GRIT} on the kitchen voice pe ma", KITCHEN_MA),
    ("own-player-room-with-sync-group", _registry("basement_theater", office_group=True), "office_sat1",
     GRIT, None, f"{GRIT} on the satellite 1 ma", OFFICE_MA),
    ("own-player-in-another-room", _registry("kitchen"), "basement_pe", GRIT, None,
     f"{GRIT} on the basement voice pe ma", BASEMENT_MA),
    # Rung 4: no own player, the room holds one -> the room (group-preferred).
    ("no-own-player-room-with-player", _registry(None), "office_sat2", GRIT, None,
     f"{GRIT} in the Office", OFFICE_MA),
    ("no-own-player-room-with-sync-group", _registry(None, office_group=True), "office_sat2", GRIT, None,
     f"{GRIT} in the Office", OFFICE_GROUP),
    # Rung 5: nothing to name -> the bare sentence, Kronk's default.
    ("no-own-player-room-without-player", _registry(None), "garage_sat", GRIT, None,
     GRIT, DEFAULT),
    # Rung 1: the speaker named a target.
    ("named-target", _registry(None), "kitchen_pe", "Play the artist Aerosmith in the office", "office",
     "Play the artist Aerosmith in the office", OFFICE_MA),
]


@pytest.mark.parametrize("shape", SHAPES, ids=[s[0] for s in SHAPES])
def test_handoff_text_reaches_the_right_player(shape):
    _, reg, sat, sentence, named, want_text, want_player = shape
    v = _handoff(reg, sat, sentence, named)
    assert v["kronk_text"] == want_text
    assert _kronk_resolves(reg, sentence, v["kronk_text"], named) == [want_player]


@pytest.mark.parametrize("shape", SHAPES, ids=[s[0] for s in SHAPES])
def test_handoff_target_is_the_blueprints_own_target(shape):
    """The two tiers agree: what Kronk resolves the hand-off to is what the
    blueprint itself targeted (mass_player_entity_id) for the same request."""
    _, reg, sat, sentence, named, _, want_player = shape
    v = _handoff(reg, sat, sentence, named)
    assert v["mass_player_entity_id"] == [want_player]
    assert _kronk_resolves(reg, sentence, v["kronk_text"], named) == v["mass_player_entity_id"]


def test_the_basement_room_is_never_written_while_it_holds_no_player():
    v = _handoff(_registry(None), "basement_pe", GRIT)
    assert v["player_entity_id_by_assist_area"] == []
    assert "Basement Theater" not in v["kronk_text"]


def test_a_room_with_no_player_is_refused_with_the_cause():
    """Fix 3's side: had the old text reached tool_service, it now says why."""
    reg = _registry(None)
    raw = hte.environment(reg).from_string(ts._players_template(None)).render()
    players, _, ha_areas = ts.parse_player_payload_areas(raw)
    with pytest.raises(HTTPException) as ei:
        ts.resolve_players("Basement Theater", None, players, DEFAULT, ha_areas=ha_areas)
    assert ei.value.detail == ("The Basement Theater has no Music Assistant speaker. "
                               "Rooms with a speaker: Kitchen, Office.")


def test_blueprint_version_names_change_16():
    blocks = hte.blueprint_variable_blocks()
    assert blocks[0]["version"] == "20250404-kronk16"


# ── change 16 (work item M43): trigger types Kronk plans ────────────────────

SPIRIT = "Play the song Spirit on the Water by Bob Dylan."   # the incident's transcription
PLANS_OPTIONS = ["album", "track", "artist", "radio", "playlist"]


def test_incident_sentence_from_the_kitchen_hands_off_with_its_room():
    """Rung 1 holds only for a target that resolved. The track sentence fills
    area_or_player_name with "Water by Bob Dylan." (a wildcard after "on
    [the]"), which names no player or room, so the kitchen satellite's room
    is written (INVESTIGATION_2026-11-28_spirit_on_the_water.md)."""
    v = _handoff(_registry("basement_theater"), "kitchen_pe", SPIRIT, named="Water by Bob Dylan.",
                 trigger_id="track")
    assert v["player_entity_id_by_player_name"] == [] and v["player_entity_id_by_area_name"] == []
    assert v["kronk_text"] == f"{SPIRIT} in the Kitchen"
    assert _kronk_resolves(_registry("basement_theater"), SPIRIT, v["kronk_text"], None) == [KITCHEN_MA]


def test_a_named_target_that_resolves_still_goes_bare():
    v = _handoff(_registry(None), "kitchen_pe", "Play the song Spirit on the Water by Bob Dylan in the office",
                 named="office", trigger_id="track")
    assert v["kronk_text"] == "Play the song Spirit on the Water by Bob Dylan in the office"


def test_plans_input_defaults_to_empty_and_offers_no_audiobook():
    """The automation in HA stores no kronk_plans_types: the default is what
    lets it load (HA raises MissingInput for an input with none), and empty
    is the blueprint's behaviour before change 16."""
    spec = hte.blueprint()["blueprint"]["input"]["kronk_plans_types"]
    assert "default" in spec and spec["default"] == []
    assert hte.input_defaults()["kronk_plans_types"] == []
    assert spec["selector"]["select"]["multiple"] is True
    assert spec["selector"]["select"]["options"] == PLANS_OPTIONS
    blocks = hte.blueprint_variable_blocks()
    assert isinstance(blocks[0]["plans"], hte.Input) and blocks[0]["plans"].name == "kronk_plans_types"


def _branches(trigger_id: str, plans: list | None, playlist_miss: bool = False) -> tuple[bool, bool]:
    """(the playlist library lookup runs, the request goes to Kronk before
    any play_media), as the blueprint's two `if` templates decide them."""
    inputs = {} if plans is None else {"kronk_plans_types": plans}
    v = _handoff(_registry("basement_theater"), "kitchen_pe", GRIT, trigger_id=trigger_id, inputs=inputs)
    env = hte.environment(_registry("basement_theater"))
    lookup = hte.render(env, hte.action_condition("Playlist"), v)
    v["playlist_miss"] = playlist_miss
    to_kronk = hte.render(env, hte.action_condition("Loose phrasing"), v)
    return lookup, to_kronk


@pytest.mark.parametrize("trigger_id", PLANS_OPTIONS + ["audiobook"])
def test_default_inputs_keep_every_play_on_the_blueprint(trigger_id):
    assert _branches(trigger_id, None) == (trigger_id == "playlist", False)
    assert _branches(trigger_id, []) == (trigger_id == "playlist", False)


@pytest.mark.parametrize("trigger_id", PLANS_OPTIONS)
def test_a_planned_type_goes_straight_to_kronk(trigger_id):
    assert _branches(trigger_id, [trigger_id]) == (False, True)


@pytest.mark.parametrize("trigger_id", PLANS_OPTIONS + ["audiobook"])
def test_a_type_not_planned_stays_on_the_blueprint(trigger_id):
    others = [t for t in PLANS_OPTIONS if t != trigger_id]
    assert _branches(trigger_id, others) == (trigger_id == "playlist", False)


@pytest.mark.parametrize("trigger_id", ["loose", "catchall"])
def test_loose_and_catchall_hand_off_whatever_the_input(trigger_id):
    assert _branches(trigger_id, [])[1] is True
    assert _branches(trigger_id, PLANS_OPTIONS)[1] is True


def test_unowned_playlist_still_hands_off_when_not_planned():
    assert _branches("playlist", ["track"], playlist_miss=True) == (True, True)


def test_planned_type_hands_off_with_the_same_text():
    """A planned track is handed the text a failed track play was: the same
    conversation.process step and kronk_text (the tracer's handed_to_kronk
    keys on any conversation call)."""
    v = _handoff(_registry("basement_theater"), "kitchen_pe", SPIRIT, named="Water by Bob Dylan.",
                 trigger_id="track", inputs={"kronk_plans_types": ["track", "album"]})
    assert v["plans"] == ["track", "album"]
    assert v["kronk_text"] == f"{SPIRIT} in the Kitchen"
