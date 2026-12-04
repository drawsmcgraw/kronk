"""Work item M47: a play the music blueprint hands to Kronk goes to the room
the blueprint named, even when the model leaves play_music's `player` out
(docs/sprint/M47-criteria.md).

The blueprint can't pass the satellite's device id through
conversation.process, so it writes the target into the words: "<sentence>
in the <room>" or "<sentence> on the <player name>"
(tests/test_blueprint_handoff.py renders them). On 2026-12-04 the model
called play_music with no `player` for "Play the album Sea Monster by Joey
Pecoraro. in the Office" and the album played on the default, the kitchen
puck. tool_service now reads that trailing clause from `said`
(resolve_play_target), only when it names a real player or room.
"""
import asyncio
import logging
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import tool_service.main as ts
from tool_service import telemetry
from tests import ha_template_env as hte
from tests.test_blueprint_handoff import (BASEMENT_MA, DEFAULT, GRIT, KITCHEN_MA, OFFICE_GROUP, OFFICE_MA,
                                          SHAPES, SPIRIT, _handoff, _registry)
from tests.test_error_surfacing import music_env  # noqa: F401  (fixture)

SEA_MONSTER = "Play the album Sea Monster by Joey Pecoraro."     # the incident, as transcribed
INCIDENT_TEXT = f"{SEA_MONSTER} in the Office"                  # what Kronk was handed


def _players(reg):
    raw = hte.environment(reg).from_string(ts._players_template(None)).render()
    players, _, ha_areas = ts.parse_player_payload_areas(raw)
    return players, ha_areas


def _resolve(reg, said, player=None, origin_area=None, origin_key=None):
    players, ha_areas = _players(reg)
    req = ts.MusicRequest(query="x", player=player, said=said, origin_area=origin_area)
    with patch.object(ts, "MUSIC_DEFAULT_PLAYER", DEFAULT):
        targets, _, source = ts.resolve_play_target(req, players, origin_key, ha_areas)
    return [t["entity_id"] for t in targets], source


# ── scope 4: the blueprint's rendered hand-off texts, `player` missing ──────

@pytest.mark.parametrize("shape", SHAPES, ids=[s[0] for s in SHAPES])
def test_rendered_handoff_without_player_plays_where_the_blueprint_said(shape):
    """Every satellite shape: the text with a target clause plays there from
    `said` alone; the bare sentence (rung 5) stays on the default."""
    _, reg, sat, sentence, named, want_text, want_player = shape
    text = _handoff(reg, sat, sentence, named)["kronk_text"]
    assert text == want_text
    got, source = _resolve(reg, text)
    assert got == [want_player]
    assert source == ("said" if text != sentence or named else "default")


def test_the_incident_text_plays_in_the_office():
    reg = _registry("basement_theater")
    assert _handoff(reg, "office_sat1", SEA_MONSTER)["kronk_text"] == INCIDENT_TEXT
    assert _resolve(reg, INCIDENT_TEXT) == ([OFFICE_MA], "said")


def test_a_track_whose_title_holds_on_the_reads_the_last_clause():
    """"Spirit on the Water" holds "on the" too; the hand-off's own clause is
    the right-hand one."""
    reg = _registry("basement_theater")
    text = _handoff(reg, "kitchen_pe", SPIRIT, named="Water by Bob Dylan.", trigger_id="track")["kronk_text"]
    assert text == f"{SPIRIT} in the Kitchen"
    assert _resolve(reg, text) == ([KITCHEN_MA], "said")
    assert _resolve(reg, "Play the song Spirit on the Water by Bob Dylan. in the Office") == ([OFFICE_MA], "said")


def test_on_the_player_name_form():
    reg = _registry(None)
    assert _resolve(reg, f"{GRIT} on the basement voice pe ma") == ([BASEMENT_MA], "said")


def test_on_the_kitchen_speaker_form():
    reg = _registry("basement_theater")
    assert _resolve(reg, f"{GRIT} on the Kitchen speaker") == ([KITCHEN_MA], "said")


def test_a_room_with_a_sync_group_takes_the_group():
    reg = _registry(None, office_group=True)
    assert _resolve(reg, f"{GRIT} in the Office") == ([OFFICE_GROUP], "said")


def test_suffix_directly_after_the_sentence_without_punctuation():
    reg = _registry("basement_theater")
    assert _resolve(reg, "Play the album Sea Monster by Joey Pecoraro in the Office") == ([OFFICE_MA], "said")


# ── what does not change ────────────────────────────────────────────────────

@pytest.mark.parametrize("said", [
    "Play the artist Aerosmith in the office on shuffle",   # a room mid-sentence, no trailing clause
    "Play Kitchen Sink by Twenty One Pilots",               # a room word inside a title
    SPIRIT,                                                 # "on the Water by Bob Dylan." names nothing
    GRIT,                                                   # the bare sentence (rung 5)
    None,                                                   # a caller that sends no sentence
])
def test_no_trailing_target_is_unchanged(said):
    reg = _registry("basement_theater")
    assert _resolve(reg, said) == ([DEFAULT], "default")


def test_a_suffix_naming_no_known_room_falls_through():
    reg = _registry("basement_theater")
    assert _resolve(reg, f"{GRIT} in the Attic") == ([DEFAULT], "default")


def test_a_room_without_a_player_falls_through_not_refused():
    """resolve_players refuses "Basement Theater" when it holds no player; read
    from the sentence, it is not a target and the order goes on."""
    reg = _registry(None)
    with pytest.raises(HTTPException):
        _resolve(reg, GRIT, player="Basement Theater")
    assert _resolve(reg, f"{GRIT} in the Basement Theater") == ([DEFAULT], "default")


def test_a_suffix_that_does_not_resolve_falls_to_origin():
    reg = _registry("basement_theater")
    assert _resolve(reg, f"{GRIT} in the Attic", origin_area="Office") == ([OFFICE_MA], "origin")


def test_the_models_player_beats_the_suffix():
    reg = _registry("basement_theater")
    assert _resolve(reg, INCIDENT_TEXT, player="kitchen") == ([KITCHEN_MA], "model")


def test_the_suffix_beats_origin():
    """A hand-off carries no origin; a typed or stamped request naming a room
    at its end means that room, as the model's `player` would."""
    reg = _registry("basement_theater")
    assert _resolve(reg, INCIDENT_TEXT, origin_area="Kitchen") == ([OFFICE_MA], "said")


def test_origin_without_suffix_is_unchanged():
    reg = _registry("basement_theater")
    assert _resolve(reg, GRIT, origin_area="Office") == ([OFFICE_MA], "origin")
    players, _ = _players(reg)
    own = next(p for p in players if p["entity_id"] == BASEMENT_MA)["device_key"]
    assert _resolve(reg, GRIT, origin_key=own) == ([BASEMENT_MA], "origin")


def test_said_target_reads_only_exact_names():
    players, _ = _players(_registry("basement_theater"))
    assert ts.said_target(INCIDENT_TEXT, players) == "Office"
    assert ts.said_target("Play Walking on the Sun", players) is None
    assert ts.said_target("Play it on the kitchen voice pe ma.", players) == "kitchen voice pe ma"
    assert ts.said_target("Play it in the Off", players) is None          # no substring rung
    assert ts.said_target("Play it in the Office", []) is None


# ── scope 3: telemetry and the warning ──────────────────────────────────────

def test_default_while_the_sentence_names_a_room_warns(caplog):
    reg = _registry(None)
    with caplog.at_level(logging.WARNING, logger=ts.logger.name):
        assert _resolve(reg, f"{GRIT} in the Basement Theater") == ([DEFAULT], "default")
    assert any("names 'Basement Theater'" in r.getMessage() for r in caplog.records)


def test_no_warning_when_the_sentence_names_no_room(caplog):
    with caplog.at_level(logging.WARNING, logger=ts.logger.name):
        _resolve(_registry("basement_theater"), GRIT)
    assert not [r for r in caplog.records if "names" in r.getMessage()]


def _span_run(music_env, req):
    reg = _registry("basement_theater")
    players, ha_areas = _players(reg)

    async def fetch(client, headers, origin_device=None):
        return players, None, ha_areas

    exp = InMemorySpanExporter()
    telemetry.enable_for_tests(exp)
    try:
        from opentelemetry.trace import SpanKind
        with patch.object(ts, "_fetch_players", new=fetch), patch.object(ts, "MUSIC_DRY_RUN", True), \
             patch.object(ts, "MUSIC_DEFAULT_PLAYER", DEFAULT), \
             telemetry._tracer.start_as_current_span("POST /music", kind=SpanKind.SERVER):
            body = asyncio.run(ts.play_music(req))
    finally:
        telemetry.ENABLED = False
    return body, {s.name: s for s in exp.get_finished_spans()}


def test_play_records_where_the_target_came_from(music_env):
    body, spans = _span_run(music_env, ts.MusicRequest(query="Sea Monster", artist="Joey Pecoraro",
                                                       media_type="album", said=INCIDENT_TEXT))
    assert body["targets"] == [OFFICE_MA] and music_env.calls == []
    t = spans["music.target"]
    assert t.attributes["music.target_source"] == "said"
    assert tuple(t.attributes["music.targets"]) == (OFFICE_MA,)
    assert t.attributes["music.target_said"] == "Office"
    assert tuple(spans["music.dry_run"].attributes["music.targets"]) == (OFFICE_MA,)


@pytest.mark.parametrize("player, said, source", [
    ("kitchen", INCIDENT_TEXT, "model"),
    (None, GRIT, "default"),
])
def test_play_span_names_model_and_default(music_env, player, said, source):
    _, spans = _span_run(music_env, ts.MusicRequest(query="Get a Grit", media_type="album",
                                                    player=player, said=said))
    assert spans["music.target"].attributes["music.target_source"] == source
