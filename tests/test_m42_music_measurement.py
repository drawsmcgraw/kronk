"""Work item M42: music requests measured per stage.

- The hand-off join (voice_tracer/convert.py select_handoff): one hand-off,
  two concurrent ones (ambiguous), the direct run's device-id join kept.
- "Playing" (the blueprint's wait rule) from recorded state_changed events:
  the target turns playing, another player is ignored, a target that never
  plays gives no figure; both paths' figures and their sources.
- Played against asked (played_verdict): the two real sentences of
  2026-11-28 and a Pandora station.
- LLM timings: llm._stream_body sends no include_usage and hands on the
  finish chunk's `timings`.
- Tool service span attributes: music.entity, same_item, the dry run's
  resolved item.
- scripts/music_stages.py: the Modern Times row against the plan's
  baseline, the summary, the bench's pure parts.

Fixtures: tests/fixtures/m42/ are the production traces of the Modern Times
hand-off (2026-11-28 12:25:41 UTC), text attributes other than the heard
sentence and the hand-off text removed. The state_changed events are built
in HA's own shape from the players' real attributes (read 2026-11-28).
"""
import asyncio
import copy
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from voice_tracer import convert
from voice_tracer import main as vt

REPO = Path(__file__).resolve().parent.parent
FIX = REPO / "tests" / "fixtures" / "m42"
sys.path.insert(0, str(REPO / "scripts"))
import music_stages as ms  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_network")

SPIRIT = "Play the song Spirit on the Water by Bob Dylan."
MODERN = "Play the album Modern Times by Bob Dylan."
KITCHEN = "media_player.home_assistant_voice_0ac919_pe_01"
BASEMENT = "media_player.home_assistant_voice_0ab117"
VOICE_RUN = "01M8H1WKFW7X41GJ0QPT5EX3A5"
BP_RUN = "d3719aca55abbfb0dfd003a793b36c79"
KRONK_TID = "4191b3a4fa0da66bf873556db58c61f0"


def _load(name):
    return json.loads((FIX / f"{name}.json").read_text())


@pytest.fixture
def voice_payload():
    return _load("modern_times_voice")


@pytest.fixture
def bp_payload():
    return _load("modern_times_blueprint")


@pytest.fixture
def kronk_payload():
    return _load("modern_times_kronk")


def _with_entity(kronk_payload, entity=KITCHEN, outcome=None):
    """The recorded trace predates M42: add the attributes the tool service
    now sets on music.play_verified."""
    p = copy.deepcopy(kronk_payload)
    for r in p["trace"]["resourceSpans"]:
        for ss in r["scopeSpans"]:
            for sp in ss["spans"]:
                if sp["name"] == "music.play_verified":
                    sp["attributes"].append({"key": "music.entity", "value": {"stringValue": entity}})
                    if outcome:
                        for a in sp["attributes"]:
                            if a["key"] == "music.outcome":
                                a["value"] = {"stringValue": outcome}
    return p


KEYS = {"voice.run": "run", "voice.stt": "stt", "voice.stt.listen": "stt.listen",
        "voice.stt.transcribe": "stt.transcribe", "voice.intent": "intent", "voice.tts": "tts",
        "blueprint.run": "run"}


def _specs(payload, source, run_id):
    """A recorded trace back into the tracer's SpanSpecs."""
    flat = convert.flat_spans(payload)
    key_of = {s["span_id"]: KEYS.get(s["name"], s["span_id"]) for s in flat}
    specs = [convert.SpanSpec(key=key_of[s["span_id"]], name=s["name"], start_ns=int(s["start_s"] * 1e9),
                              end_ns=int(s["end_s"] * 1e9), attrs=dict(s["attrs"]),
                              parent=key_of.get(s["parent_id"]))
             for s in flat]
    specs.sort(key=lambda s: s.parent is not None)       # root first
    return convert.assign_ids(source, run_id, specs)


def _pipeline_start(kronk_payload):
    return next(s["start_s"] for s in convert.flat_spans(kronk_payload) if s["name"] == "pipeline.shim")


def _candidate(tid, t0, device=None):
    attrs = [{"key": "service.name", "value": {"stringValue": "kronk-orchestrator"}},
             {"key": "kronk.transport", "value": {"stringValue": "voice"}}]
    if device is not None:
        attrs.append({"key": "kronk.origin.device_id", "value": {"stringValue": device}})
    span = {"spanID": "266595bc7e4b45eb", "name": "pipeline.shim",
            "startTimeUnixNano": str(int(t0 * 1e9)), "durationNanos": "6249523200", "attributes": attrs}
    return {"traceID": tid.lstrip("0"), "startTimeUnixNano": str(int(t0 * 1e9) - 800_000),
            "spanSet": {"spans": [span], "matched": 1}, "spanSets": [{"spans": [span], "matched": 1}]}


# ── the hand-off join ────────────────────────────────────────────────────────

def test_handoff_selects_the_voice_span_with_no_device_inside_the_blueprint_run():
    cands = convert.search_candidates({"traces": [
        _candidate("0bc" + "1" * 29, 100.01),                       # the hand-off
        _candidate("0de" + "2" * 29, 100.5, device="e094"),         # a direct run from a puck
        _candidate("0ef" + "3" * 29, 119.7),                        # the next utterance, outside
    ]})
    assert [c[0] for c in cands][0] == "0bc" + "1" * 29              # leading zero restored
    assert convert.select_handoff(cands, 100.0, 107.0) == ["0bc" + "1" * 29]


def test_handoff_window_allows_jitter_not_slack():
    cands = convert.search_candidates({"traces": [_candidate("a" * 32, 99.96), _candidate("b" * 32, 107.04),
                                                  _candidate("c" * 32, 99.9), _candidate("d" * 32, 107.2)]})
    assert convert.select_handoff(cands, 100.0, 107.0) == ["a" * 32, "b" * 32]


def test_tempo_nil_select_reads_as_absent():
    t = _candidate("a" * 32, 100.1)
    t["spanSets"][0]["spans"][0]["attributes"].append(
        {"key": "kronk.origin.device_id", "value": {"stringValue": "nil"}})
    t.pop("spanSet")
    assert convert.select_handoff(convert.search_candidates({"traces": [t]}), 100.0, 101.0) == ["a" * 32]


def _tracer(tmp_path, monkeypatch):
    monkeypatch.setattr(vt, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(vt, "JOIN_DELAYS_S", [0])
    return vt.VoiceTracer(emitter=None)


def _handoff_pending(tracer, voice_payload, bp_payload):
    voice = _specs(voice_payload, "pipeline", VOICE_RUN)
    bp = _specs(bp_payload, "automation", BP_RUN)
    tracer.recent_bp[BP_RUN] = bp
    tracer.pending_voice[VOICE_RUN] = {"specs": voice, "ends_at": 0, "attempt": 0,
                                       "key": f"pipeline:{VOICE_RUN}", "transcript": MODERN}
    return voice, bp


def _tempo(search_traces, trace_payloads, queries):
    def handler(request):
        if request.url.path == "/api/search":
            queries.append(dict(request.url.params))
            return httpx.Response(200, json={"traces": search_traces})
        tid = request.url.path.rsplit("/", 1)[1]
        if tid in trace_payloads:
            return httpx.Response(200, json=trace_payloads[tid])
        return httpx.Response(404)
    return handler


def _resolve(tracer, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await tracer.resolve_joins(c)
    asyncio.run(go())


@pytest.mark.parametrize("pipeline_name", ["kronk", "kronk-dev"])
def test_tracer_joins_a_handoff_to_production_kronk(tmp_path, monkeypatch, voice_payload, bp_payload,
                                                     kronk_payload, pipeline_name):
    """The blueprint hands to HA's kronk_agent, production Kronk, even for a
    run that came through the dev pipeline (M42 rulings, "Join")."""
    tracer = _tracer(tmp_path, monkeypatch)
    voice, _ = _handoff_pending(tracer, voice_payload, bp_payload)
    voice[0].attrs["ha.pipeline_name"] = pipeline_name
    queries = []
    t0 = _pipeline_start(kronk_payload)
    _resolve(tracer, _tempo([_candidate(KRONK_TID, t0)], {KRONK_TID: _with_entity(kronk_payload)}, queries))
    assert VOICE_RUN not in tracer.pending_voice
    (q,) = queries
    assert 'resource.service.name = "kronk-orchestrator"' in q["q"]
    assert 'span.kronk.transport = "voice"' in q["q"] and "select(" in q["q"]
    assert "device_id =" not in q["q"]
    root = voice[0]
    assert root.attrs["kronk.trace_id"] == KRONK_TID and root.attrs["kronk.join_matches"] == 1
    assert "kronk.join_ambiguous" not in root.attrs
    assert root.attrs["kronk.rule"] == "music" and "play_music" in root.attrs["kronk.tools"]


def test_two_concurrent_handoffs_are_kept_and_flagged(tmp_path, monkeypatch, voice_payload, bp_payload,
                                                      kronk_payload):
    tracer = _tracer(tmp_path, monkeypatch)
    voice, _ = _handoff_pending(tracer, voice_payload, bp_payload)
    t0 = _pipeline_start(kronk_payload)
    other = "7" * 32
    _resolve(tracer, _tempo([_candidate(KRONK_TID, t0), _candidate(other, t0 + 1.2)],
                            {KRONK_TID: kronk_payload}, []))
    root = voice[0]
    assert root.attrs["kronk.join_matches"] == 2
    assert root.attrs["kronk.join_ambiguous"] is True
    assert list(root.attrs["kronk.trace_ids"]) == [KRONK_TID, other]


def test_a_direct_run_keeps_its_device_id_join(tmp_path, monkeypatch, kronk_payload):
    run = json.load(open(REPO / "tests" / "fixtures" / "ha_pipeline_run_anime_pop.json"))["result"]
    tracer = _tracer(tmp_path, monkeypatch)
    rid = "01M6YG1W1STYKNT41DF2377DH3"
    voice = convert.assign_ids("pipeline", rid, convert.pipeline_run_spans(run, rid, "kronk"))
    voice[0].attrs["voice.handled_by"] = "kronk"
    tracer.pending_voice[rid] = {"specs": voice, "ends_at": 0, "attempt": 0, "key": f"pipeline:{rid}"}
    _, s, _e = convert.intent_window(voice)
    queries = []

    def handler(request):
        if request.url.path == "/api/search":
            queries.append(request.url.params["q"])
            return httpx.Response(200, json={"traces": [{"traceID": "abc", "startTimeUnixNano": str(int((s + 0.5) * 1e9))}]})
        return httpx.Response(404)
    _resolve(tracer, handler)
    assert len(queries) == 1 and 'span.kronk.origin.device_id = "e0949788663255952ce7778975527882"' in queries[0]
    assert voice[0].attrs["kronk.trace_id"] == "abc".zfill(32)


# ── "playing", from recorded state_changed events ───────────────────────────

def _iso(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat()


def _state(entity, state, title, artist=None, album=None, content=None):
    return {"entity_id": entity, "state": state,
            "attributes": {"media_title": title, "media_artist": artist, "media_album_name": album,
                           "media_content_id": content, "app_id": "music_assistant",
                           "source": "Music Assistant Queue", "mass_player_type": "player"}}


def _changed(t, entity, old, new):
    """An HA state_changed event as the websocket subscription delivers it."""
    return {"event_type": "state_changed", "time_fired": _iso(t), "origin": "LOCAL",
            "data": {"entity_id": entity, "old_state": old, "new_state": new}}


def _events(t0):
    """t0 = the play call. Kitchen was idle on a Pandora track; the album
    starts at +0.84 s with its title filled in at +1.10 s; the basement
    player starts something of its own at +0.30 s."""
    idle = _state(KITCHEN, "idle", "Coming Down", "Lemongrass", "Trust In Love", "pandora://track/TR:57912564")
    blank = _state(KITCHEN, "playing", None, None, None, "library://album/401")
    full = _state(KITCHEN, "playing", "Thunder on the Mountain", "Bob Dylan", "Modern Times", "library://track/9001")
    b_old = _state(BASEMENT, "idle", "Another Brick In The Wall (Part Two)", "Pink Floyd", "Pulse", "library://track/11151")
    b_new = _state(BASEMENT, "playing", "Wish You Were Here", "Pink Floyd", "Pulse", "library://track/11160")
    return [_changed(t0 - 30, KITCHEN, idle, idle),
            _changed(t0 + 0.30, BASEMENT, b_old, b_new),
            _changed(t0 + 0.84, KITCHEN, idle, blank),
            _changed(t0 + 1.10, KITCHEN, blank, full)]


def _pe(events):
    return [e for e in (convert.player_event(x) for x in events) if e]


def test_the_target_turning_playing_is_the_figure_and_names_come_from_the_next_update():
    hit = convert.first_playing(_pe(_events(1000.0)), KITCHEN, 1000.0)
    assert hit["t"] == pytest.approx(1000.84)
    assert (hit["title"], hit["album"], hit["artist"]) == ("Thunder on the Mountain", "Modern Times", "Bob Dylan")


def test_another_player_turning_playing_is_ignored():
    evs = [e for e in _events(1000.0) if e["data"]["entity_id"] == BASEMENT]
    assert convert.first_playing(_pe(evs), KITCHEN, 1000.0) is None
    assert convert.first_playing(_pe(_events(1000.0)), BASEMENT, 1000.0)["t"] == pytest.approx(1000.30)


def test_the_target_never_playing_gives_no_figure():
    idle = _state(KITCHEN, "idle", "Coming Down", content="pandora://track/TR:1")
    buffering = _state(KITCHEN, "buffering", "Coming Down", content="pandora://track/TR:1")
    assert convert.first_playing(_pe([_changed(1000.5, KITCHEN, idle, buffering),
                                      _changed(1002.0, KITCHEN, buffering, idle)]), KITCHEN, 1000.0) is None


def test_with_music_already_on_the_old_tracks_updates_are_not_the_new_play():
    """Review 3: 'new state playing' alone matched the old track's
    attribute updates right after the play call."""
    old = _state(KITCHEN, "playing", "Old Song", content="library://track/1")
    old_vol = copy.deepcopy(old)
    old_vol["attributes"]["volume_level"] = 0.5
    new = _state(KITCHEN, "playing", "New Song", content="library://track/2")
    hit = convert.first_playing(_pe([_changed(1000.2, KITCHEN, old, old_vol), _changed(1001.4, KITCHEN, old_vol, new)]),
                                KITCHEN, 1000.0)
    assert hit["t"] == pytest.approx(1001.4) and hit["title"] == "New Song"


def test_a_title_that_never_arrives_leaves_the_names_empty():
    idle = _state(KITCHEN, "idle", "x", content="a")
    blank = _state(KITCHEN, "playing", None, content="b")
    late = _state(KITCHEN, "playing", "Late", content="b")
    hit = convert.first_playing(_pe([_changed(1000.5, KITCHEN, idle, blank),
                                     _changed(1000.5 + convert.TITLE_FILL_S + 1, KITCHEN, blank, late)]), KITCHEN, 1000.0)
    assert hit["t"] == pytest.approx(1000.5) and hit["title"] is None


def test_tracer_records_player_state_and_verifier_on_a_handoff(tmp_path, monkeypatch, voice_payload, bp_payload,
                                                                kronk_payload):
    tracer = _tracer(tmp_path, monkeypatch)
    voice, _ = _handoff_pending(tracer, voice_payload, bp_payload)
    kp = _with_entity(kronk_payload)
    ks = convert.flat_spans(kp)
    play = next(s for s in ks if s["name"] == "ha.call_service")["start_s"]
    tracer.player_since = play - 600
    for ev in _events(play):
        tracer.note_player_event(ev, now=play + 2)
    _resolve(tracer, _tempo([_candidate(KRONK_TID, _pipeline_start(kronk_payload))], {KRONK_TID: kp}, []))
    a = voice[0].attrs
    listen_end = convert.listen_end_s(convert.flat_spans(voice_payload))
    assert a["music.path"] == "kronk" and a["music.target"] == KITCHEN and a["music.media_type"] == "album"
    assert a["music.speech_to_playing_source"] == "player_state"
    assert a["music.speech_to_playing_ms"] == round((play + 0.84 - listen_end) * 1000)
    assert a["music.player_state_speech_to_playing_ms"] == a["music.speech_to_playing_ms"]
    assert a["music.verifier_source"] == "verifier"
    assert a["music.verifier_speech_to_playing_ms"] == 6597          # the verify's end, up to 1 s later
    assert a["music.verdict"] == "title_or_album"
    assert "voice.transcript" not in a or a["voice.transcript"] == MODERN   # the tracer never adds text


def test_tracer_falls_back_to_the_verifier_when_its_buffer_does_not_cover_the_play(
        tmp_path, monkeypatch, voice_payload, bp_payload, kronk_payload):
    tracer = _tracer(tmp_path, monkeypatch)
    voice, _ = _handoff_pending(tracer, voice_payload, bp_payload)
    kp = _with_entity(kronk_payload)
    play = next(s for s in convert.flat_spans(kp) if s["name"] == "ha.call_service")["start_s"]
    tracer.player_since = play + 60                     # reconnected after the play (a restart, a drop)
    _resolve(tracer, _tempo([_candidate(KRONK_TID, _pipeline_start(kronk_payload))], {KRONK_TID: kp}, []))
    a = voice[0].attrs
    assert a["music.speech_to_playing_source"] == "verifier" and a["music.speech_to_playing_ms"] == 6597
    assert a["music.player_state"] == "not_covered"
    assert "music.player_state_speech_to_playing_ms" not in a
    assert a["music.verdict"] == "no_state"


def test_target_never_playing_gives_no_player_state_figure(voice_payload, kronk_payload):
    ks = convert.flat_spans(_with_entity(kronk_payload))
    play = next(s for s in ks if s["name"] == "ha.call_service")["start_s"]
    others = [e for e in _events(play) if e["data"]["entity_id"] == BASEMENT]
    a = vt.music_figures(convert.flat_spans(voice_payload), None, ks, "blueprint_then_kronk",
                         _pe(others), play - 60, MODERN)
    assert "music.player_state_speech_to_playing_ms" not in a
    assert a["music.player_state"] == "never_playing"
    assert a["music.speech_to_playing_source"] == "verifier"


def test_a_same_item_verify_gives_no_verifier_figure(voice_payload, kronk_payload):
    ks = convert.flat_spans(_with_entity(kronk_payload, outcome="same_item"))
    a = vt.music_figures(convert.flat_spans(voice_payload), None, ks, "blueprint_then_kronk", [], None, MODERN)
    assert "music.speech_to_playing_ms" not in a and "music.verifier_speech_to_playing_ms" not in a
    assert a["music.no_playing"] == "same_item"


def test_a_handoff_with_no_play_verified_names_why(voice_payload, kronk_payload):
    ks = [s for s in convert.flat_spans(kronk_payload) if not s["name"].startswith(("music.play", "ha.call"))]
    a = vt.music_figures(convert.flat_spans(voice_payload), None, ks, "blueprint_then_kronk", [], None, MODERN)
    assert a["music.no_playing"] == "no_play_verified" and "music.speech_to_playing_ms" not in a


def test_blueprint_path_takes_bp_wait_end(voice_payload):
    """Review 4: the blueprint's wait is event-driven, on the same state
    change; its end is the figure, source bp_wait, no buffer needed."""
    vs = convert.flat_spans(voice_payload)
    le = convert.listen_end_s(vs)
    bp = [{"name": "blueprint.run", "span_id": "run", "parent_id": None, "start_s": le + 0.34, "end_s": le + 2.0,
           "attrs": {"bp.target": KITCHEN, "bp.media_type": "album", "bp.outcome": "played"}},
          {"name": "ha.music_assistant.play_media", "span_id": "p", "parent_id": "run", "start_s": le + 0.40,
           "end_s": le + 0.95, "attrs": {}},
          {"name": "bp.wait", "span_id": "w", "parent_id": "run", "start_s": le + 0.95, "end_s": le + 1.62,
           "attrs": {"bp.wait_completed": True}}]
    a = vt.music_figures(vs, bp, None, "blueprint", [], None, MODERN)
    assert a["music.path"] == "blueprint"
    assert (a["music.speech_to_playing_ms"], a["music.speech_to_playing_source"]) == (1620, "bp_wait")
    bp[2]["attrs"]["bp.wait_completed"] = False
    a = vt.music_figures(vs, bp, None, "blueprint", [], None, MODERN)
    assert a["music.no_playing"] == "wait_not_completed"


def test_music_run_rule():
    assert vt.is_music_run("blueprint", []) and vt.is_music_run("blueprint_then_kronk", [])
    assert vt.is_music_run("kronk", ["play_music"])
    assert not vt.is_music_run("kronk", ["control_music"]) and not vt.is_music_run("ha_local", ["play_music"])


def test_the_buffer_keeps_fifteen_minutes(tmp_path, monkeypatch):
    tracer = _tracer(tmp_path, monkeypatch)
    for ev in _events(1000.0):
        tracer.note_player_event(ev, now=1000.0)
    assert len(tracer.player_events) == 4
    tracer.note_player_event(_changed(1000.0 + convert.PLAYER_BUFFER_S + 31, KITCHEN, None, None),
                             now=1000.0 + convert.PLAYER_BUFFER_S + 31)
    assert [e["t"] for e in tracer.player_events][0] > 1000.0 - 30 + 1
    tracer.note_player_event({"data": {"entity_id": "light.kitchen"}, "time_fired": _iso(1)}, now=0)
    assert all(e["entity"].startswith("media_player.") for e in tracer.player_events)


# ── played against asked ─────────────────────────────────────────────────────

def test_spirit_on_the_water_against_door_of_holy_spirits_is_none():
    assert convert.played_verdict(SPIRIT, "track", "12 Door of Holy Spirits.mp3",
                                  "Castlevania: Symphony of the Night", None) == "none"
    assert convert.played_verdict(SPIRIT, "track", "Door of Holy Spirits", None, None) == "none"


def test_modern_times_against_a_track_of_the_album_is_title_or_album():
    assert convert.played_verdict(MODERN, "album", "Thunder on the Mountain", "Modern Times", "Bob Dylan") == "title_or_album"


def test_a_pandora_station_is_radio():
    """What MA's player shows for a Pandora station (read-only HA state,
    2026-11-28): the current track's title, artist and album, content id
    pandora://track/…, source "Music Assistant Queue"; no station name."""
    assert convert.played_verdict("Play Lemongrass radio.", "radio", "Coming Down", "Trust In Love",
                                  "Lemongrass") == "radio"


@pytest.mark.parametrize("heard,mt,title,album,artist,verdict", [
    ("Play some Portishead.", "artist", "Glory Box", "Dummy", "Portishead", "artist_only"),
    ("Play Glory Box by Portishead.", "track", "Roads", "Dummy", "Portishead", "artist_only"),
    ("Play my workout playlist.", "playlist", "Anything", None, None, "playlist"),
    ("Play some jazz.", "genre", "So What", "Kind of Blue", "Miles Davis", "genre"),
    ("", "track", "x", None, None, "no_text"),
    (None, "track", "x", None, None, "no_text"),
    ("Play Roads.", "track", None, None, None, "no_state"),
    ("play señor by bob dylan", "track", "03 - Señor (Tales of Yankee Power).flac", None, None, "none"),
    ("play senor tales of yankee power", "track", "03 - Señor (Tales of Yankee Power).flac", None, None,
     "title_or_album"),
])
def test_verdict_cases(heard, mt, title, album, artist, verdict):
    assert convert.played_verdict(heard, mt, title, album, artist) == verdict


def test_normalizing_strips_case_punctuation_track_number_and_extension():
    assert convert.norm_words("12 Door of Holy Spirits.mp3") == ["door", "of", "holy", "spirits"]
    assert convert.norm_words("07. Rock & Roll!") == ["rock", "and", "roll"]
    assert convert.norm_words("1999") == ["1999"]                # a title that is a number stays


# ── LLM timings (llm._stream_body) ───────────────────────────────────────────

def _sse(*chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


TIMINGS = {"cache_n": 21, "prompt_n": 1, "prompt_ms": 17.648, "predicted_n": 4, "predicted_ms": 60.822,
           "draft_n": 9, "draft_n_accepted": 1}      # the probe's finish chunk, 2026-11-28


def test_stream_sends_no_include_usage_and_hands_on_the_finish_chunks_timings(monkeypatch):
    import llm
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return _sse({"choices": [{"index": 0, "delta": {"content": "Hi there"}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "timings": TIMINGS})
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))

    async def go():
        return [c async for c in llm._stream_body([{"role": "user", "content": "x"}], "gemma-4-e4b")]
    out = asyncio.run(go())
    assert "stream_options" not in sent[0]
    assert {"timings": TIMINGS} in out and {"token": "Hi there"} in out and {"finish_reason": "stop"} in out
    assert not any("usage" in c for c in out)


def test_timings_on_a_tool_call_finish_chunk_are_kept(monkeypatch):
    import llm

    def handler(request):
        return _sse({"choices": [{"index": 0, "delta": {"tool_calls": [
                        {"index": 0, "id": "c1", "function": {"name": "play_music", "arguments": "{\"query\": \"x\"}"}}]},
                      "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}], "timings": TIMINGS})
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))

    async def go():
        return [c async for c in llm._stream_body([{"role": "user", "content": "x"}], "m", [{"type": "function"}])]
    out = asyncio.run(go())
    assert {"timings": TIMINGS} in out
    assert out[-1]["tool_calls"][0]["function"] == {"name": "play_music", "arguments": {"query": "x"}}


# ── tool service span attributes ─────────────────────────────────────────────

@pytest.fixture
def ts_traced():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from tool_service import telemetry as ts_tel
    exp = InMemorySpanExporter()
    was = ts_tel.ENABLED
    ts_tel.enable_for_tests(exp)
    yield exp
    ts_tel.ENABLED = was


def _under_server_span(fn):
    from opentelemetry.trace import SpanKind
    from tool_service import telemetry as ts_tel

    async def go():
        with ts_tel._tracer.start_as_current_span("POST /music", kind=SpanKind.SERVER):
            out = fn()
            return await out if asyncio.iscoroutine(out) else out
    return asyncio.run(go())


def _player(monkeypatch, ts, states):
    seq = iter(states)
    last = {}

    async def get_state(client, headers, entity):
        last["s"] = next(seq, last.get("s"))
        return last["s"]

    async def call(domain, service, service_data=None, target=None):
        return None

    async def no_sleep(_):
        return None
    monkeypatch.setattr(ts, "_get_state", get_state)
    monkeypatch.setattr(ts, "ha_call_service", call)
    monkeypatch.setattr(ts.asyncio, "sleep", no_sleep)


def _verify_span(exp):
    return dict(next(s for s in exp.get_finished_spans() if s.name == "music.play_verified").attributes)


def test_play_verified_names_the_entity_it_verified(ts_traced, monkeypatch):
    import tool_service.main as ts
    _player(monkeypatch, ts, [{"state": "idle", "attributes": {}},
                              {"state": "playing", "attributes": {"media_title": "new", "media_content_id": "n"}}])
    started, failure = _under_server_span(lambda: ts._play_verified(None, {}, [KITCHEN], {"media_id": "x",
                                                                                         "media_type": "album"}))
    assert started[0] == KITCHEN and failure is None
    a = _verify_span(ts_traced)
    assert a["music.outcome"] == "started" and a["music.entity"] == KITCHEN


def test_a_same_item_verify_is_marked(ts_traced, monkeypatch):
    import tool_service.main as ts
    same = {"state": "playing", "attributes": {"media_title": "same", "media_content_id": "s"}}
    _player(monkeypatch, ts, [same, same])
    monkeypatch.setattr(ts, "_verify_timeout_s", lambda: 0)
    started, failure = _under_server_span(lambda: ts._play_verified(None, {}, [KITCHEN], {"media_id": "x"}))
    assert started is not None and failure is None            # the reply is what it was
    a = _verify_span(ts_traced)
    assert a["music.outcome"] == "same_item" and a["music.entity"] == KITCHEN


def test_no_start_names_no_entity(ts_traced, monkeypatch):
    import tool_service.main as ts
    idle = {"state": "idle", "attributes": {}}
    _player(monkeypatch, ts, [idle, idle])
    monkeypatch.setattr(ts, "_verify_timeout_s", lambda: 0)
    started, _ = _under_server_span(lambda: ts._play_verified(None, {}, [KITCHEN], {"media_id": "x"}))
    a = _verify_span(ts_traced)
    assert started is None and a["music.outcome"] == "no_start" and "music.entity" not in a


@pytest.mark.parametrize("record", [False, True], ids=["off", "on"])
def test_dry_run_span_carries_the_resolved_item(ts_traced, monkeypatch, record):
    import tool_service.main as ts
    monkeypatch.setattr(ts.telemetry, "RECORD_TEXT", record)
    resolved = type("C", (), {"name": "Modern Times", "artist": "Bob Dylan", "media_type": "album"})()
    out = _under_server_span(lambda: ts._dry_run_play("Kitchen", [KITCHEN], {"media_id": "library://album/401",
                                                                              "media_type": "album"},
                                                      False, resolved, None))
    assert out["detail"] == "Dry run: would play the album Modern Times by Bob Dylan on Kitchen. " \
                            "Nothing was sent to the speaker."                          # unchanged
    a = dict(next(s for s in ts_traced.get_finished_spans() if s.name == "music.dry_run").attributes)
    assert a["music.resolved_type"] == "album" and a["music.would_media_type"] == "album"
    if record:
        assert (a["music.resolved_name"], a["music.resolved_artist"]) == ("Modern Times", "Bob Dylan")
    else:
        assert "music.resolved_name" not in a and "music.resolved_artist" not in a


def test_dry_run_span_carries_the_station(ts_traced, monkeypatch):
    import tool_service.main as ts
    monkeypatch.setattr(ts.telemetry, "RECORD_TEXT", True)
    _under_server_span(lambda: ts._dry_run_play("Kitchen", [KITCHEN], {"media_id": "pandora://station/1",
                                                                       "media_type": "radio"},
                                                False, None, {"name": "Lemongrass Radio", "created": False}))
    a = dict(next(s for s in ts_traced.get_finished_spans() if s.name == "music.dry_run").attributes)
    assert a["music.station"] == "Lemongrass Radio" and "music.resolved_type" not in a


# ── scripts/music_stages.py ──────────────────────────────────────────────────

def _fetch(voice_payload, bp_payload, kronk_payload):
    by_id = {"5312a363b872e0536537a265c13fe18a": bp_payload, KRONK_TID: kronk_payload}
    return lambda tid: by_id.get(tid)


def _handoff(kronk_payload):
    t0 = _pipeline_start(kronk_payload)

    def find(bp_spans):
        root = next(s for s in bp_spans if s["name"] == "blueprint.run")
        cands = convert.search_candidates({"traces": [_candidate(KRONK_TID, t0)]})
        return convert.select_handoff(cands, root["start_s"], root["end_s"]), root
    return find


def test_report_row_for_modern_times_matches_the_baseline(voice_payload, bp_payload, kronk_payload):
    row = ms.measure_run(voice_payload, "kronk-orchestrator", fetch=_fetch(voice_payload, bp_payload, kronk_payload),
                         handoff=_handoff(kronk_payload))
    assert row["music_run"] and row["path"] == "blueprint_then_kronk"
    assert row["join"] == {"rule": "handoff", "matches": 1, "trace_ids": [KRONK_TID], "holds": True,
                           "check": "containment"}
    st = {s["stage"]: s for s in row["stages"]}
    assert st["llm_home_round_1"]["ms"] == 4533 and st["llm_home_round_1"]["input_tokens"] == 4033
    assert st["llm_home_round_1"]["lock_wait_ms"] == 0
    assert st["music.resolve"]["ms"] == 591 and st["verify"]["ms"] == 1055
    assert st["verify_lag"]["ms"] == 1004                              # verify end minus play_media end
    assert st["ma_searches"]["n"] == 8
    assert st["listen"]["start_ms"] == -st["listen"]["ms"]            # offsets from end of speech
    assert st["ha_intent_before_handoff"]["ms"] == 12 and "blueprint_attempt" not in st
    assert [s["start_ms"] for s in row["stages"]] == sorted(s["start_ms"] for s in row["stages"])
    assert row["speech_to_playing"] == {"ms": 6597, "source": "verifier", "verifier_ms": 6597}
    assert abs(row["kronk_root_end_from_speech_ms"] - row["speech_to_playing"]["ms"]) < 1000   # criterion 3
    assert row["verdict"]["source"] == "proxy_corrected_by" and row["verdict"]["corrected"] is False
    assert row["media_type"] == "album"


def test_report_counts_the_shadows_searches_out(voice_payload, bp_payload, kronk_payload):
    row = ms.measure_run(voice_payload, "kronk-orchestrator", fetch=_fetch(voice_payload, bp_payload, kronk_payload),
                         handoff=_handoff(kronk_payload))
    ks = convert.flat_spans(kronk_payload)
    assert sum(1 for s in ks if s["name"] == "ma.command") == 9         # 8 under music.resolve, 1 under music.decide
    assert {s["stage"]: s for s in row["stages"]}["ma_searches"]["n"] == 8


def test_report_takes_the_tracers_live_figures_when_present(voice_payload, bp_payload, kronk_payload):
    vp = copy.deepcopy(voice_payload)
    for r in vp["trace"]["resourceSpans"]:
        for ss in r["scopeSpans"]:
            for sp in ss["spans"]:
                if sp["name"] == "voice.run":
                    sp["attributes"] += [
                        {"key": "music.speech_to_playing_ms", "value": {"intValue": "5600"}},
                        {"key": "music.speech_to_playing_source", "value": {"stringValue": "player_state"}},
                        {"key": "music.verifier_speech_to_playing_ms", "value": {"intValue": "6597"}},
                        {"key": "music.verdict", "value": {"stringValue": "title_or_album"}}]
    row = ms.measure_run(vp, "kronk-orchestrator", fetch=_fetch(vp, bp_payload, kronk_payload),
                         handoff=_handoff(kronk_payload))
    assert row["speech_to_playing"] == {"ms": 5600, "source": "player_state", "verifier_ms": 6597}
    assert row["verdict"] == {"verdict": "title_or_album", "source": "tracer"}


def test_summary_percentiles_and_counts():
    assert ms.pct([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5 and ms.pct([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 90) == 9
    assert ms.pct([], 50) is None and ms.pct([7], 90) == 7
    runs = [{"music_run": True, "path": "blueprint", "media_type": "track",
             "stages": [{"stage": "verify", "ms": m}], "speech_to_playing": {"ms": m * 2, "source": "bp_wait"},
             "verdict": {"verdict": v, "source": "tracer"}}
            for m, v in ((100, "none"), (200, "title_or_album"), (300, "none"))]
    runs.append({"music_run": True, "path": "blueprint", "media_type": "radio", "stages": [],
                 "speech_to_playing": {"ms": None, "reason": "wait_not_completed"},
                 "verdict": {"verdict": None, "source": "proxy_corrected_by", "corrected": True}})
    s = ms.summarize(runs)["blueprint"]
    assert s["runs"] == 4 and s["stages"]["verify"] == {"n": 3, "p50": 200, "p90": 300}
    assert s["speech_to_playing"]["source=bp_wait"]["n"] == 3
    assert s["no_playing_figure"] == {"wait_not_completed": 1}
    assert s["verdicts"] == {"none": 2, "title_or_album": 1} and s["suspected_wrong_successes_track_album"] == 2
    assert s["verdict_proxy (corrected runs among music runs)"] == {"music_runs": 1, "corrected": 1}


def test_bench_text_is_the_handoff_stand_in():
    places = ["Kitchen", "Office", "Basement Theater", "Basement", "basement voice pe ma"]
    row = {"text": "Play the album Modern Times by Bob Dylan.", "origin": {"area": "Kitchen"}}
    assert ms.bench_text(row, places) == "Play the album Modern Times by Bob Dylan. in the Kitchen"
    row = {"text": "Play Anime Pop Radio, put it on the basement voice pe ma.", "origin": {"area": "Kitchen"}}
    assert ms.bench_text(row, places) == row["text"]                  # names a player: bare
    row = {"text": "Play some jazz.", "origin": {"area": None}}
    assert ms.bench_text(row, places) == "Play some jazz."


def test_bench_no_area_room_sends_arealess_rows_to_a_room():
    """M43 scope 9: --no-area-room gives a row with no area a room; default unset is M42's."""
    places = ["Kitchen", "Office", "Basement Theater", "Basement", "basement voice pe ma"]
    row = {"text": "Play some jazz.", "origin": {"area": None}}
    assert ms.bench_text(row, places) == "Play some jazz."
    assert ms.bench_text(row, places, None) == "Play some jazz."
    assert ms.bench_text(row, places, "Basement Theater") == "Play some jazz. in the Basement Theater"
    assert ms.bench_text({"text": "Play jazz.", "origin": {}}, places, "Basement Theater") == \
        "Play jazz. in the Basement Theater"
    row = {"text": "Play jazz in the kitchen.", "origin": {"area": None}}
    assert ms.bench_text(row, places, "Basement Theater") == row["text"]          # names a room: bare
    row = {"text": "Play the album Modern Times by Bob Dylan.", "origin": {"area": "Office"}}
    assert ms.bench_text(row, places, "Basement Theater") == \
        "Play the album Modern Times by Bob Dylan. in the Office"               # an area wins


def test_bench_summary_reports_rows_by_origin_area():
    runs = [{"origin_area": "Office", "http": 503, "latency_s": 1.0, "verdict": {"reason": "no trace"}},
            {"origin_area": None, "http": 200, "latency_s": 6.0, "verdict": {"verdict": "title_or_album"}},
            {"origin_area": None, "http": 200, "latency_s": 8.0, "verdict": {"verdict": "title_or_album"}}]
    s = ms.bench_summary(runs)["by_origin_area"]
    assert s["Office"]["rows"] == 1 and s["Office"]["http"] == {"503": 1}
    assert s["(no area)"]["rows"] == 2 and s["(no area)"]["verdicts"] == {"title_or_album": 2}
    assert s["(no area)"]["latency_s"] == {"n": 2, "p50": 6.0, "p90": 8.0}


def test_bench_skips_rows_it_cannot_send(tmp_path):
    rows = [{"id": "a", "text": "x", "expect": {"tool": "play_music"}},
            {"id": "b", "text": "x", "expect": {"tool": "play_music"}, "tags": ["needs-context"]},
            {"id": "c", "text": "x", "expect": {"tool": "play_music"}, "tags": ["url"]},
            {"id": "d", "text": "x", "expect": {"tool": "play_music"}, "history": [{"role": "user", "content": "y"}]},
            {"id": "e", "text": "x", "expect": {"tool": "control_music"}}]
    p = tmp_path / "c.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows))
    keep, skipped = ms.bench_rows(p)
    assert [r["id"] for r in keep] == ["a"] and [s["id"] for s in skipped] == ["b", "c", "d"]


def test_bench_corpus_has_the_play_music_rows():
    keep, skipped = ms.bench_rows(REPO / "tests" / "voice_corpus.jsonl")
    assert len(keep) + len(skipped) >= 103 and all(s["reason"] for s in skipped)


def test_bench_gates_read_music_not_tv():
    states = [{"entity_id": "media_player.shield", "state": "playing", "attributes": {"app_id": "2C6A6E3D"}},
              {"entity_id": "media_player.shield_2", "state": "playing",
               "attributes": {"app_id": "youtube", "mass_player_type": "player"}},
              {"entity_id": KITCHEN, "state": "idle", "attributes": {"app_id": "music_assistant"}},
              {"entity_id": "assist_satellite.a", "state": "idle", "attributes": {}},
              {"entity_id": "assist_satellite.b", "state": "unavailable", "attributes": {}}]
    assert ms.ma_playing(states) == [] and ms.busy_satellites(states) == []
    states[2]["state"] = "playing"
    states[3]["state"] = "listening"
    assert ms.ma_playing(states) == [KITCHEN] and ms.busy_satellites(states) == ["assist_satellite.a"]


def _dry(attrs, extra=()):
    return [{"name": "tool.play_music", "attrs": {}, "span_id": "t", "parent_id": None, "start_s": 0, "end_s": 1},
            {"name": "music.dry_run", "attrs": attrs, "span_id": "d", "parent_id": "t", "start_s": 0.5, "end_s": 0.5},
            *extra]


def test_bench_verdict_reads_the_dry_run_span():
    v = ms.bench_verdict(MODERN, _dry({"music.resolved_name": "Modern Times", "music.resolved_artist": "Bob Dylan",
                                       "music.resolved_type": "album"}))
    assert v["verdict"] == "title_or_album" and v["media_type"] == "album"
    v = ms.bench_verdict("Play the song Spirit on the Water by Bob Dylan.",
                         _dry({"music.resolved_name": "Door of Holy Spirits", "music.resolved_type": "track"}))
    assert v["verdict"] == "none"
    assert ms.bench_verdict("Play Lemongrass radio.", _dry({"music.station": "Lemongrass Radio"}))["verdict"] == "radio"
    assert ms.bench_verdict("Play some jazz.", _dry({"music.pick_kind": "artist"}))["verdict"] == "genre"
    assert ms.bench_verdict("x", _dry({"music.would_media_type": "track"}))["verdict"] == "no_state"
    assert ms.bench_verdict("x", [])["reason"] == "no music.dry_run span (no play_music call)"
    refused = [{"name": "tool.play_music", "attrs": {}}, {"name": "POST /music", "attrs": {"http.status_code": 503}}]
    assert ms.bench_verdict("x", refused)["reason"] == "no music.dry_run span (POST /music answered 503)"


# ── M42 fix round 1 (M42-e2e.md B1, S1, S2, S3, N2, N5) ─────────────────────

def test_b1_llama_ms_figures_are_ints_on_the_span():
    """B1: Tempo 3.1.1's quantile_over_time returns no series for a float
    attribute; the two ms figures go on the span as integer ms."""
    import agents
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    import telemetry
    exp = InMemorySpanExporter()
    telemetry.enable_for_tests(exp)
    try:
        root = telemetry.start_pipeline("pipeline.test", "q")
        gen = root.child_generation("llm.gemma-4-e4b", model="gemma-4-e4b")
        agents._end_generation(gen, TIMINGS)
        telemetry.end_pipeline(root)
    finally:
        telemetry.ENABLED = False
    a = next(s for s in exp.get_finished_spans() if s.name.startswith("llm.")).attributes
    assert (a["llama.prompt_ms"], a["llama.predicted_ms"]) == (18, 61)
    assert type(a["llama.prompt_ms"]) is int and type(a["llama.predicted_ms"]) is int
    assert all(type(a[f"llama.{k}"]) is int for k in ("prompt_n", "cache_n", "predicted_n", "draft_n"))


# Attributes written as ints (B1 test above; music.speech_to_playing_ms is round()ed
# in voice_tracer.main.music_figures and checked below).
INT_ATTRS = {"span.llama.prompt_ms", "span.llama.predicted_ms", "span.music.speech_to_playing_ms"}


def test_b1_music_panels_quantile_only_ints_or_duration():
    """B1: every quantile_over_time on the Music dashboard reads duration
    or an int attribute; float attributes only under avg/max/min."""
    import re
    d = json.loads((REPO / "telemetry/grafana/dashboards/music.json").read_text())
    queries = [t["query"] for p in d["panels"] for t in p.get("targets", [])]
    args = [m.group(1).strip() for q in queries for m in re.finditer(r"quantile_over_time\(([^,]+),", q)]
    assert "span.llama.prompt_ms" in args and "span.llama.predicted_ms" in args
    assert [a for a in args if a != "duration" and a not in INT_ATTRS] == []
    stages = json.loads((REPO / "telemetry/grafana/dashboards/stages.json").read_text())
    tps = [t["query"] for p in stages["panels"] for t in p.get("targets", []) if "tokens_per_sec" in t["query"]]
    assert tps and all("avg_over_time(span.kronk.tokens_per_sec)" in q for q in tps)   # float: avg works


def test_b1_speech_to_playing_figure_is_an_int(voice_payload, kronk_payload):
    ks = convert.flat_spans(_with_entity(kronk_payload))
    a = vt.music_figures(convert.flat_spans(voice_payload), None, ks, "blueprint_then_kronk", [], None, MODERN)
    assert type(a["music.speech_to_playing_ms"]) is int


def _slow_call_verify(kronk_payload, call_ms, lag_ms):
    """The Modern Times trace with its play_media call stretched to call_ms
    and the verify ending lag_ms after the call returns."""
    ks = convert.flat_spans(_with_entity(kronk_payload))
    pv = next(s for s in ks if s["name"] == "music.play_verified")
    call = next(s for s in ks if s.get("parent_id") == pv["span_id"] and s["name"] == "ha.call_service")
    call["end_s"] = call["start_s"] + call_ms / 1000
    pv["end_s"] = call["end_s"] + lag_ms / 1000
    return ks


def test_s1_a_slow_play_call_is_not_a_same_item_suspect(kronk_payload):
    """S1: 01M7XBQSXA4V (play_media 17,190 ms, verify ended ~1,004 ms after
    the call) was flagged by span length. The deadline starts at the call's end."""
    m = convert.kronk_music(_slow_call_verify(kronk_payload, 17190, 1004), 8)
    assert m["outcome"] == "started" and "suspect_same_item" not in m
    m = convert.kronk_music(_slow_call_verify(kronk_payload, 50, 8000), 8)
    assert m["suspect_same_item"] is True


def test_s2_verify_lag_is_verify_end_minus_call_end(kronk_payload):
    ks = _slow_call_verify(kronk_payload, 17190, 1004)
    st = {s["stage"]: s for s in ms.kronk_stages(ks, ks[0]["start_s"])}
    assert st["play_call"]["ms"] == 17190 and st["verify_lag"]["ms"] == 1004
    assert st["verify"]["ms"] >= st["play_call"]["ms"] + st["verify_lag"]["ms"]


def _nested_trace():
    """coordinator -> ask_home -> home agent -> play_music, as the hand-off
    traces of 2026-11-28 are shaped (M42-e2e.md S3)."""
    def sp(sid, name, parent, t0, t1, **attrs):
        return {"span_id": sid, "name": name, "parent_id": parent, "start_s": t0, "end_s": t1, "attrs": attrs}
    return [sp("p", "pipeline.voice", None, 0, 10),
            sp("ac", "agent.coordinator", "p", 0.1, 10),
            sp("l1", "llm.gemma-4-e4b", "ac", 0.1, 2.3, **{"kronk.round": 1, "kronk.phase": "plan_1"}),
            sp("ta", "tool.ask_home", "ac", 2.4, 9.5),
            sp("ah", "agent.home", "ta", 2.4, 9.5),
            sp("l2", "llm.gemma-4-e4b", "ah", 2.4, 7.4, **{"kronk.round": 1, "kronk.phase": "plan_1"}),
            sp("tp", "tool.play_music", "ah", 7.5, 9.4)]


def test_s3_llm_rounds_are_labelled_by_agent():
    st = ms.kronk_stages(_nested_trace(), 0)
    llm = {s["stage"]: s["ms"] for s in st if s["stage"].startswith("llm_")}
    assert llm == {"llm_coordinator_round_1": 2200, "llm_home_round_1": 5000}
    runs = [{"music_run": True, "path": "blueprint_then_kronk", "stages": st,
             "speech_to_playing": {"ms": None, "reason": "no_play_verified"}, "verdict": {}}]
    s = ms.summarize(runs)["blueprint_then_kronk"]["stages"]
    assert s["llm_coordinator_round_1"]["n"] == 1 and s["llm_home_round_1"]["n"] == 1
    assert s["llm_round_any"]["n"] == 2
    assert ms.bench_summary([{"stages": st, "verdict": {}}])["stages"]["llm_round_any"]["n"] == 2


def test_n2_a_blueprint_that_was_already_running_says_so():
    """N2: 01M8H2BW / e8d7fa22: blueprint.run 0.1 ms, script_execution
    failed_single, no bp.wait."""
    bp = [{"name": "blueprint.run", "span_id": "run", "parent_id": None, "start_s": 0, "end_s": 0.0001,
           "attrs": {"bp.script_execution": "failed_single", "bp.target": KITCHEN}}]
    assert convert.blueprint_music(bp)["reason"] == "no_wait:already_running"
    bp[0]["attrs"]["bp.script_execution"] = "finished"
    assert convert.blueprint_music(bp)["reason"] == "no_wait"


def test_n2_the_doc_lists_every_no_playing_reason():
    doc = (REPO / "docs/features/music-measurement.md").read_text()
    for reason in ("no_play_verified", "same_item", "not_started:", "wait_not_completed", "no_wait",
                   "no_wait:already_running", "no_blueprint_run", "no_kronk_trace", "no_listen_end"):
        assert f"`{reason}" in doc, reason


def test_n5_s2_summary_prints_wrong_successes_and_the_verify_note():
    runs = [{"music_run": True, "path": "blueprint", "media_type": "track",
             "stages": [{"stage": "verify", "ms": 0}], "speech_to_playing": {"ms": 900, "source": "bp_wait"},
             "verdict": {"verdict": "none", "source": "tracer"}}]
    result = {"meta": {"mode": "report", "since": "a", "until": "b", "git_commit": "x",
                       "voice_runs_by_tier": {}, "music_runs_by_path": {}}, "summary": ms.summarize(runs)}
    md = ms.markdown(result)
    assert "Suspected wrong successes on track and album requests: 1." in md
    assert "verify contains play_call" in md and "verify_lag" in md and "0 ms" in md


# ── M43 (ruling 9): bp_trigger and the planned/other hand-off split ────────────

@pytest.mark.parametrize("trigger,spans,want", [
    ("track", [], "planned"),
    ("album", [{"name": "bp.handoff_kronk"}], "planned"),
    ("album", [{"name": "ha.music_assistant.play_media"}, {"name": "bp.handoff_kronk"}], "other"),
    ("playlist", [{"name": "ha.music_assistant.get_library"}], "other"),
    ("playlist", [], "planned"),
    ("catchall", [], "other"),
    ("loose", [], "other"),
    (None, [], "other"),
])
def test_handoff_kind(trigger, spans, want):
    assert ms.handoff_kind(trigger, spans) == want


def test_summary_splits_the_handoffs():
    runs = [{"music_run": True, "path": "blueprint_then_kronk", "handoff": h, "stages": [{"stage": "x", "ms": m}],
             "speech_to_playing": {"ms": None, "reason": "no_play_verified"}, "verdict": {}}
            for h, m in (("planned", 1), ("planned", 2), ("other", 9))]
    s = ms.summarize(runs)
    assert s["blueprint_then_kronk"]["runs"] == 3
    assert s["blueprint_then_kronk:planned"]["runs"] == 2 and s["blueprint_then_kronk:other"]["runs"] == 1
    assert s["blueprint_then_kronk:other"]["stages"]["x"]["p50"] == 9


def test_report_row_carries_the_blueprint_trigger(voice_payload, bp_payload, kronk_payload):
    row = ms.measure_run(voice_payload, "kronk-orchestrator", fetch=_fetch(voice_payload, bp_payload, kronk_payload),
                         handoff=_handoff(kronk_payload))
    # The Modern Times baseline run went to Kronk through the catch-all (M42).
    assert row["bp_trigger"] == "catchall" and row["handoff"] == "other"


def test_bench_gate_stays_open_while_music_plays(monkeypatch):
    """The bench is a dry run: a playing Music Assistant player does not hold
    it (Drew, 2026-12-04); a busy satellite still does."""
    states = [{"entity_id": KITCHEN, "state": "playing", "attributes": {"app_id": "music_assistant"}},
              {"entity_id": "assist_satellite.a", "state": "idle", "attributes": {}}]
    monkeypatch.setattr(ms.vr, "require_dry_run", lambda target: {"music_dry_run": True})
    monkeypatch.setattr(ms.vr, "http_json", lambda url, token: states)
    monkeypatch.setattr(ms, "prod_pipeline_spans", lambda start, end: [])
    assert ms.gate({}, "t") == []
    states[1]["state"] = "listening"
    assert ms.gate({}, "t") == ["assist satellite busy: ['assist_satellite.a']"]
