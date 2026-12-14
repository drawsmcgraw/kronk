"""Work item M58-step2: the AI-artist guard (tool_service/ai_guard.py).

Criteria: docs/sprint/M58-step2-criteria.md. The recorded pairs below are
HA's state and the player_queues/get result in the shapes read live in
M58-review.md B1 (the kitchen puck's Pandora station with its liked
library:// tracks, the 0ab117 album with its autoplay fill, the Sonos with
no active_queue) and in the build's own read (M58-step2-build.md).

Nothing here sends a thumbs down: MA and HA are mocked, the store is a
scratch file, and no test opens a socket."""
import ast
import asyncio
import io
import json
import sqlite3
import types
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import tool_service.main as ts
from tool_service import ai_artists as store
from tool_service import ai_guard as g
from tool_service import config_loader as ts_config

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent

KITCHEN = "media_player.home_assistant_voice_0ac919_pe_01"
PUCK_0AB117 = "media_player.home_assistant_voice_0ab117"
SONOS = "media_player.sonos_move_derp_2"
SHIELD = "media_player.upper_shield"
TV = "media_player.sony_bravia"
LISTED = [KITCHEN, PUCK_0AB117, "media_player.satellite1_d8d1bc", SONOS]

YTM = "ytmusic--kGmHoQDn"
BLOCKED_NAME = "Velvet Sundown"          # a made-up blocked artist for the fixtures
BLOCKED = store.key_of(BLOCKED_NAME)


# ── recorded pairs ──────────────────────────────────────────────────────────

def ha(entity=KITCHEN, title="Dust on the Wind", artist=BLOCKED_NAME, content="pandora://track/TR:1",
       state="playing", queue="up20f83b0ac919", device_key=None, source="Music Assistant Queue"):
    """The guard's template row for one player (ai_guard.states_template)."""
    return {"entity_id": entity, "state": state, "friendly_name": entity.split(".")[1],
            "media_title": title, "media_artist": artist, "media_content_id": content, "source": source,
            "active_queue": queue, "device_key": device_key if device_key is not None else (queue or "")}


def track(uri="pandora://track/TR:1", artists=(BLOCKED_NAME,), mappings=("pandora",), name="Dust on the Wind",
          album_uri=None, artist_uris=None):
    return {"uri": uri, "name": name, "media_type": "track", "favorite": uri.startswith("library://"),
            "artists": [{"name": a, "uri": (artist_uris or {}).get(a, f"x://artist/{a}")} for a in artists],
            "album": {"uri": album_uri} if album_uri else None,
            "provider_mappings": [{"provider_domain": p, "provider_instance": p, "item_id": "x"}
                                  for p in mappings]}


def queue(item, sources, is_dynamic, origin=None, qid="up20f83b0ac919", item_id="qi-1"):
    return {"queue_id": qid, "is_dynamic": is_dynamic, "sources": sources,
            "current_item": {"queue_item_id": item_id, "queue_id": qid, "media_item": item,
                             "origin": {"container": origin} if origin else None, "name": item.get("name")}}


GROOVE = {"uri": "library://radio/302", "media_type": "radio", "name": "Groove Armada Radio",
          "item_id": "302", "provider": "library"}
SEA_MONSTER = {"uri": f"{YTM}://album/MPREb_PcKBTRaIZOv", "media_type": "album", "name": "SEA MONSTER",
               "item_id": "MPREb_PcKBTRaIZOv", "provider": YTM}

# The kitchen puck on a Pandora station: a station track, origin none.
PANDORA_STATION = queue(track(), [GROOVE], True)
# A liked Pandora track: library:// uri mapping only to pandora (B1, the four on the kitchen station).
PANDORA_LIKED = queue(track(uri="library://track/5420"), [GROOVE], True)
# radio_playlist (MA's "endless mix", radio_mode's replacement): a ytmusic track, origin none.
SEED_ARTIST = f"{YTM}://artist/UCseed"
RADIO_PLAYLIST_SRC = {"uri": f"radio_playlist://playlist/{SEED_ARTIST}", "media_type": "playlist",
                      "name": "Bonobo Endless Mix", "is_dynamic": True}
RADIO_PLAYLIST = queue(track(uri=f"{YTM}://track/abc", mappings=("ytmusic",)), [RADIO_PLAYLIST_SRC], True,
                       qid="up20f83b0ab117")
# 0ab117: the album SEA MONSTER, then the autoplay fill (origin none, not dynamic).
ALBUM_TRACK = queue(track(uri=f"{YTM}://track/a1", mappings=("ytmusic",)), [SEA_MONSTER], False,
                    origin=SEA_MONSTER, qid="up20f83b0ab117")
AUTOPLAY_FILL = queue(track(uri=f"{YTM}://track/f1", mappings=("ytmusic",)), [SEA_MONSTER], False,
                      qid="up20f83b0ab117")
# Autoplay, similar-artist mode: origin is the similar artist, not a source.
AUTOPLAY_SIMILAR = queue(track(uri=f"{YTM}://track/s1", mappings=("ytmusic",)), [SEA_MONSTER], False,
                         origin={"uri": f"{YTM}://artist/UCsim", "media_type": "artist", "name": "Similar"},
                         qid="up20f83b0ab117")
# A single track played on its own, and the autoplay after it: both origin none, sources [].
SINGLE = queue(track(uri=f"{YTM}://track/one", mappings=("ytmusic",)), [], False, qid="up20f83b0ab117")
SINGLE_AUTOPLAY = queue(track(uri=f"{YTM}://track/two", mappings=("ytmusic",)), [], False,
                        qid="up20f83b0ab117", item_id="qi-2")
# A playlist someone played: its tracks carry the playlist as origin.
PLAYLIST = {"uri": f"{YTM}://playlist/PL1", "media_type": "playlist", "name": "Mix"}
PLAYLIST_TRACK = queue(track(uri=f"{YTM}://track/p1", mappings=("ytmusic",)), [PLAYLIST], False,
                       origin=PLAYLIST, qid="up20f83b0ab117")
# The Sonos: plays with source "Music Assistant" and no active_queue; its queue id is its MA player id.
SONOS_HA = ha(SONOS, content="mass:RINCON_F0F6C157FD4801400", queue=None,
              device_key="RINCON_F0F6C157FD4801400", source="Music Assistant")
SONOS_AUTOPLAY = queue(track(uri=f"{YTM}://track/s9", mappings=("ytmusic",)),
                       [{"uri": f"{YTM}://album/MPREb_X8", "media_type": "album", "name": "1995"}], False,
                       qid="RINCON_F0F6C157FD4801400")


def decide(state, q, *, on=True, recent=g.Recent(), blocked=(BLOCKED,), players=LISTED):
    return g.guard_decision(state, q, set(blocked), on, recent, players=frozenset(players))


# ── criterion 1: the cases, by recorded pairs ───────────────────────────────

def test_a_pandora_station_track_by_a_blocked_artist_is_thumbed_down_and_skipped():
    a = decide(ha(), PANDORA_STATION)
    assert (a.act, a.case) == (g.THUMB_SKIP, g.STATION)
    assert a.uri == "pandora://track/TR:1" and a.queue_item_id == "qi-1" and a.artist == BLOCKED_NAME
    assert "Pandora station" in a.why and "Groove Armada Radio" in a.why


def test_a_liked_pandora_track_on_a_station_is_thumbed_down_by_its_library_uri():
    a = decide(ha(content="library://track/5420"), PANDORA_LIKED)
    assert (a.act, a.case) == (g.THUMB_SKIP, g.STATION)
    assert a.uri == "library://track/5420"


def test_a_radio_playlist_track_is_skipped_only():
    a = decide(ha(PUCK_0AB117, content=f"{YTM}://track/abc", queue="up20f83b0ab117"), RADIO_PLAYLIST)
    assert (a.act, a.case) == (g.SKIP, g.STATION)


def test_an_autoplay_track_after_an_album_is_skipped_only():
    a = decide(ha(PUCK_0AB117, queue="up20f83b0ab117"), AUTOPLAY_FILL)
    assert (a.act, a.case) == (g.SKIP, g.AUTOPLAY)
    assert "SEA MONSTER" in a.why
    a = decide(ha(PUCK_0AB117, queue="up20f83b0ab117"), AUTOPLAY_SIMILAR)
    assert (a.act, a.case) == (g.SKIP, g.AUTOPLAY)


@pytest.mark.parametrize("q", [ALBUM_TRACK, PLAYLIST_TRACK], ids=["album", "playlist"])
def test_a_directly_queued_album_or_playlist_by_the_same_artist_is_left_alone(q):
    a = decide(ha(PUCK_0AB117, queue="up20f83b0ab117"), q)
    assert (a.act, a.case) == (g.NOTHING, g.ASKED)
    assert a.touches and "asked for" in a.why


@pytest.mark.parametrize("q", [SINGLE, SINGLE_AUTOPLAY], ids=["single track", "its autoplay"])
def test_a_single_track_and_its_autoplay_are_left_alone(q):
    a = decide(ha(PUCK_0AB117, queue="up20f83b0ab117"), q)
    assert (a.act, a.case, a.would) == (g.NOTHING, g.CANNOT_TELL, g.NOTHING)
    assert "cannot tell" in a.why


def test_a_station_named_for_the_blocked_artist_is_left_alone():
    named = dict(GROOVE, name=f"{BLOCKED_NAME} Radio")
    a = decide(ha(), queue(track(), [named], True))
    assert (a.act, a.case) == (g.NOTHING, g.STATION)
    assert "named for" in a.why


def test_a_station_named_for_a_acts_on_blocked_b():
    a_name, b_name = "Groove Armada", "Fake Band B"
    q = queue(track(artists=(b_name,)), [GROOVE], True)
    a = decide(ha(artist=b_name), q, blocked=(store.key_of(a_name), store.key_of(b_name)))
    assert (a.act, a.case) == (g.THUMB_SKIP, g.STATION)
    assert a.artist == b_name and a.blocked == (store.key_of(b_name),)
    # A's own track on A's station: left alone, though A is blocked too.
    a2 = decide(ha(artist=a_name), queue(track(artists=(a_name,)), [GROOVE], True),
                blocked=(store.key_of(a_name), store.key_of(b_name)))
    assert a2.act == g.NOTHING and "named for" in a2.why


def test_a_radio_playlist_seeded_on_the_blocked_artist_is_left_alone():
    src = dict(RADIO_PLAYLIST_SRC, name="Something Endless Mix")       # the name does not say; the seed does
    q = queue(track(uri=f"{YTM}://track/abc", mappings=("ytmusic",), artist_uris={BLOCKED_NAME: SEED_ARTIST}),
              [src], True)
    assert decide(ha(PUCK_0AB117), q).act == g.NOTHING
    # by name: "<artist> Endless Mix"
    src = dict(RADIO_PLAYLIST_SRC, name=f"{BLOCKED_NAME} Endless Mix")
    q = queue(track(uri=f"{YTM}://track/abc", mappings=("ytmusic",)), [src], True)
    assert decide(ha(PUCK_0AB117), q).act == g.NOTHING
    # seeded on the track itself
    src = dict(RADIO_PLAYLIST_SRC, uri=f"radio_playlist://playlist/{YTM}://track/abc", name="Song Endless Mix")
    q = queue(track(uri=f"{YTM}://track/abc", mappings=("ytmusic",)), [src], True)
    assert decide(ha(PUCK_0AB117), q).act == g.NOTHING


@pytest.mark.parametrize("entity", [SHIELD, TV])
def test_a_player_not_on_the_list_is_left_alone(entity):
    a = decide(ha(entity), PANDORA_STATION)
    assert (a.act, a.case) == (g.NOTHING, g.NOT_LISTED)


def test_an_empty_list_acts_on_nothing():
    assert decide(ha(), PANDORA_STATION, players=[]).act == g.NOTHING


def test_guard_off_does_nothing_and_says_what_it_would_have_done():
    a = decide(ha(), PANDORA_STATION, on=False)
    assert (a.act, a.would) == (g.NOTHING, g.THUMB_SKIP) and "the guard is off" in a.why


def test_the_same_track_is_acted_on_once():
    seen = g.Recent(seen=frozenset({g.track_key("qi-1", "pandora://track/TR:1")}))
    a = decide(ha(), PANDORA_STATION, recent=seen)
    assert a.act == g.NOTHING and "already" in a.why
    # another queue item with the same uri is another play
    assert decide(ha(), queue(track(), [GROOVE], True, item_id="qi-9"), recent=seen).act == g.THUMB_SKIP


def test_the_cap_holds_for_the_hour_and_the_day():
    a = decide(ha(), PANDORA_STATION, recent=g.Recent(hour=6, day=6))
    assert (a.act, a.would) == (g.NOTHING, g.THUMB_SKIP) and "6 actions in the last hour" in a.why
    a = decide(ha(), PANDORA_STATION, recent=g.Recent(hour=0, day=30))
    assert a.act == g.NOTHING and "30 actions in the last 24 hours" in a.why
    assert decide(ha(), PANDORA_STATION, recent=g.Recent(hour=5, day=29)).act == g.THUMB_SKIP


def test_the_artist_matches_by_media_item_entries_or_has_whole_string_never_a_split():
    # MA lists two artists; the second is blocked.
    q = queue(track(artists=("Someone", BLOCKED_NAME)), [GROOVE], True)
    assert decide(ha(artist=f"Someone, {BLOCKED_NAME}"), q).act == g.THUMB_SKIP
    # MA lists none; HA's whole string is the blocked name.
    q = queue(track(artists=()), [GROOVE], True)
    assert decide(ha(artist=BLOCKED_NAME), q).act == g.THUMB_SKIP
    # MA lists none; HA's string only contains it: never split.
    assert decide(ha(artist=f"Someone, {BLOCKED_NAME}"), q).case == g.NOT_BLOCKED
    # folded: case, accents, punctuation, a leading "the"
    q = queue(track(artists=("The VELVET  Sundown!",)), [GROOVE], True)
    assert decide(ha(artist="x"), q).act == g.THUMB_SKIP


def test_an_unblocked_artist_is_not_a_decision():
    a = decide(ha(artist="Zero 7"), queue(track(artists=("Zero 7",)), [GROOVE], True))
    assert a.case == g.NOT_BLOCKED and not a.touches


def test_the_sonos_with_no_active_queue_is_read_by_its_player_id():
    a = decide(SONOS_HA, SONOS_AUTOPLAY)
    assert (a.act, a.case) == (g.SKIP, g.AUTOPLAY)


def test_has_api_states_shape_is_accepted_too():
    st = {"entity_id": KITCHEN, "state": "playing",
          "attributes": {"media_title": "x", "media_artist": BLOCKED_NAME, "active_queue": "up20f83b0ac919"}}
    assert decide(st, PANDORA_STATION).act == g.THUMB_SKIP


# ── the store, the log and the span ─────────────────────────────────────────

@pytest.fixture
def db(tmp_path, monkeypatch):
    p = tmp_path / "ai_artists.db"
    monkeypatch.setattr(store, "AI_ARTISTS_DB", p)
    con = store.db(p)
    con.execute("INSERT INTO decisions (key, name, decision, at) VALUES (?, ?, 'blocked', 1)",
                (BLOCKED, BLOCKED_NAME))
    con.commit()
    con.close()
    return p


def on(path, value=True):
    con = store.db(path)
    store.set_guard_on(con, value, 1.0)
    con.close()


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def guard(executor, path, clock=None, players=LISTED, **kw):
    return g.Guard(executor, store=path, players=lambda: players, clock=clock or Clock(), **kw)


@pytest.fixture
def spans():
    from tool_service import telemetry as tel
    exp = InMemorySpanExporter()
    was = tel.ENABLED
    tel.enable_for_tests(exp)
    yield exp
    tel.ENABLED = was


def test_every_decision_on_a_blocked_artist_is_logged_in_the_store_and_on_a_span(db, spans):
    on(db)
    gd = guard(g.LogOnly("test"), db)
    pairs = [(ha(), PANDORA_STATION), (ha(PUCK_0AB117), ALBUM_TRACK), (ha(SHIELD), PANDORA_STATION),
             (ha(PUCK_0AB117), SINGLE), (ha(artist="Zero 7"), queue(track(artists=("Zero 7",)), [GROOVE], True))]
    outs = [asyncio.run(gd.handle(s, q)) for s, q in pairs]
    assert [o["outcome"] for o in outs] == ["would_have", "why_not", "why_not", "why_not", "ignored"]
    con = store.db(db)
    rows = store.guard_log_rows(con)
    con.close()
    assert len(rows) == 4                                        # the unblocked artist is not logged
    first = rows[-1]
    assert (first["case"], first["action"], first["outcome"]) == ("station", "thumb_skip", "would_have")
    assert first["artist"] == BLOCKED_NAME and first["title"] == "Dust on the Wind"
    assert {r["case"] for r in rows} == {"station", "asked", "not_listed", "cannot_tell"}
    assert all(r["why"] for r in rows)
    got = [s for s in spans.get_finished_spans() if s.name == "ai_guard.decision"]
    assert len(got) == 4
    assert {s.attributes["ai_guard.outcome"] for s in got} == {"would_have", "why_not"}
    assert all(s.attributes["ai_guard.live"] is False for s in got)


def test_the_same_track_twice_through_the_store_is_acted_on_once(db):
    on(db)
    gd = guard(g.LogOnly("test"), db)
    first = asyncio.run(gd.handle(ha(), PANDORA_STATION))
    again = asyncio.run(gd.handle(ha(), PANDORA_STATION))
    assert first["outcome"] == "would_have"
    assert again["outcome"] == "why_not" and "already" in again["why"]


def test_the_cap_through_the_store_counts_every_attempt_and_reads_on_the_page(db):
    on(db)
    clock = Clock()
    gd = guard(g.LogOnly("test"), db, clock=clock)
    outs = []
    for i in range(8):
        clock.t += 60
        outs.append(asyncio.run(gd.handle(ha(), queue(track(), [GROOVE], True, item_id=f"qi-{i}"))))
    assert [o["outcome"] for o in outs] == ["would_have"] * 6 + ["why_not"] * 2
    assert "cap is reached" in outs[-1]["why"]
    con = store.db(db)
    page = g.page_state(con, g.LogOnly("test"), LISTED, False, clock.t)
    assert page["cap"] == {"hour": 6, "day": 6, "hour_max": 6, "day_max": 30, "reached": "hour"}
    # an hour on, the hour is free again; the day still counts
    clock.t += 3600
    assert g.page_state(con, g.LogOnly("t"), LISTED, False, clock.t)["cap"]["hour"] == 0
    assert g.page_state(con, g.LogOnly("t"), LISTED, False, clock.t)["cap"]["day"] == 6
    con.close()


def test_a_failed_attempt_counts_against_the_cap_and_is_logged_not_retried(db):
    on(db)
    calls = []

    async def send(entity, state, uri, thumb=True):
        calls.append(uri)
        raise ts.MAError("Track TR:1 is not in any retained Pandora fragment")

    gd = guard(g.Live(send), db)
    out = asyncio.run(gd.handle(ha(), PANDORA_STATION))
    assert out["outcome"] == "failed" and "retained Pandora fragment" in out["why"]
    again = asyncio.run(gd.handle(ha(), PANDORA_STATION))
    assert again["outcome"] == "why_not" and calls == ["pandora://track/TR:1"]
    con = store.db(db)
    assert store.guard_counts(con, Clock()())[0] == 1
    con.close()


def test_a_skip_that_does_not_take_is_logged_as_such(db):
    on(db)

    async def send(entity, state, uri, thumb=True):
        return {"dry_run": False, "skipped": False, "next": None, "skip_error": "the title did not change within 8s"}

    out = asyncio.run(guard(g.Live(send), db).handle(ha(PUCK_0AB117), AUTOPLAY_FILL))
    assert out["outcome"] == "skip_failed" and "did not change" in out["why"]


# ── criterion 2 and "Testing never sends": the executor ──────────────────────

@pytest.fixture
def sends(monkeypatch):
    """ma_command and ha_call_service patched to count; HA's state reads
    answered with a new title after the skip, with no socket."""
    e = types.SimpleNamespace(ma=[], ha=[])

    async def fake_ma(command, _timeout=20, **args):
        e.ma.append((command, args))

    async def fake_ha(domain, service, service_data=None, target=None):
        e.ha.append((domain, service, target))

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            return types.SimpleNamespace(json=lambda: {"state": "playing", "attributes": {"media_title": "Next"}})

    async def no_sleep(_):
        return None

    monkeypatch.setattr(ts, "ma_command", fake_ma)
    monkeypatch.setattr(ts, "ha_call_service", fake_ha)
    monkeypatch.setattr(ts.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(ts.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(ts, "_taste_feedback", lambda *a: e.ma.append(("taste", a)))
    monkeypatch.setattr(ts, "_GUARD_EXECUTOR", None)
    return e


@pytest.mark.parametrize("instance", ["dev", None, "Production", "production "], ids=["dev", "unset", "case", "space"])
def test_any_instance_but_production_never_sends_even_with_dry_run_off(db, sends, monkeypatch, instance):
    if instance is None:
        monkeypatch.delenv("SETTINGS_INSTANCE", raising=False)
    else:
        monkeypatch.setenv("SETTINGS_INSTANCE", instance)
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", False)
    ex = ts.guard_executor()
    assert isinstance(ex, g.LogOnly) and not ex.live
    on(db)
    for s, q in [(ha(), PANDORA_STATION), (ha(PUCK_0AB117), AUTOPLAY_FILL), (ha(PUCK_0AB117), RADIO_PLAYLIST)]:
        out = asyncio.run(guard(ex, db).handle(s, q))
        assert out["act"] in (g.THUMB_SKIP, g.SKIP) and out["outcome"] == "would_have"
    assert sends.ma == [] and sends.ha == []


def test_the_log_only_executor_holds_nothing_that_can_send():
    ex = g.choose_executor("dev", False, lambda: ts.thumb_down_and_skip)
    assert vars(ex) == {"reason": "instance 'dev'"}
    for name in ("ma_command", "ha_call_service", "thumb_down_and_skip", "_send"):
        assert not hasattr(ex, name)


def test_the_live_factory_is_never_called_off_production():
    def boom():
        raise AssertionError("factory called")
    for inst, dry in [("dev", False), (None, False), ("production", True), ("", False)]:
        assert isinstance(g.choose_executor(inst, dry, boom), g.LogOnly)


def test_production_with_dry_run_on_logs_only(db, sends, monkeypatch):
    monkeypatch.setenv("SETTINGS_INSTANCE", "production")
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", True)
    ex = ts.guard_executor()
    assert isinstance(ex, g.LogOnly) and "MUSIC_DRY_RUN" in ex.reason
    on(db)
    assert asyncio.run(guard(ex, db).handle(ha(), PANDORA_STATION))["outcome"] == "would_have"
    assert sends.ma == [] and sends.ha == []


def test_production_with_dry_run_off_sends_through_thumb_down_and_skip_only(db, sends, monkeypatch):
    """The positive control: the patched calls the zero-call tests count
    are the ones a live guard makes."""
    monkeypatch.setenv("SETTINGS_INSTANCE", "production")
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", False)
    ex = ts.guard_executor()
    assert isinstance(ex, g.Live)
    on(db)
    out = asyncio.run(guard(ex, db).handle(ha(), PANDORA_LIKED))
    assert out["outcome"] == "did"
    assert sends.ma == [("taste", (BLOCKED_NAME, -ts.FEEDBACK_THUMB, "thumb_down")),
                        ("music/favorites/set_item", {"item": "library://track/5420", "favorite": False})]
    assert sends.ha == [("media_player", "media_next_track", {"entity_id": [KITCHEN]})]
    # skip only: no MA call, no taste feedback
    sends.ma.clear(); sends.ha.clear()
    out = asyncio.run(guard(ex, db).handle(ha(PUCK_0AB117), AUTOPLAY_FILL))
    assert out["outcome"] == "did" and sends.ma == []
    assert sends.ha == [("media_player", "media_next_track", {"entity_id": [PUCK_0AB117]})]


def test_the_executor_is_chosen_once(sends, monkeypatch):
    monkeypatch.setenv("SETTINGS_INSTANCE", "dev")
    first = ts.guard_executor()
    monkeypatch.setenv("SETTINGS_INSTANCE", "production")
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", False)
    assert ts.guard_executor() is first


@pytest.mark.parametrize("thumb", [True, False])
def test_thumb_down_and_skip_returns_first_under_dry_run(sends, monkeypatch, thumb):
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", True)
    out = asyncio.run(ts.thumb_down_and_skip(KITCHEN, {"attributes": {"media_title": "x"}}, "pandora://track/TR:1",
                                             thumb=thumb))
    assert out["dry_run"] is True and sends.ma == [] and sends.ha == []


def test_compose_sets_the_instance_on_both_tool_services_and_production_only_once():
    text = (REPO / "docker-compose.yml").read_text()
    import yaml
    svc = yaml.safe_load(text)["services"]
    assert "SETTINGS_INSTANCE=production" in svc["tool_service"]["environment"]
    assert "SETTINGS_INSTANCE=dev" in svc["tool_service-dev"]["environment"]
    for name, s in svc.items():
        env = s.get("environment") or []
        if name not in ("tool_service", "orchestrator") and isinstance(env, list):
            assert "SETTINGS_INSTANCE=production" not in env, name


# ── criterion 3: off by default; only the toggle writes the switch ───────────

def test_a_fresh_store_reads_off(tmp_path):
    p = tmp_path / "fresh.db"
    assert store.guard_on_readonly(p) is False and not p.exists()   # reading creates nothing
    con = store.db(p)
    assert store.guard_on(con) is False
    con.close()
    assert store.guard_on_readonly(p) is False


M58_SCHEMA = """
CREATE TABLE verdicts (key TEXT PRIMARY KEY, name TEXT NOT NULL, verdict TEXT NOT NULL,
    reasons TEXT NOT NULL DEFAULT '[]', sources TEXT NOT NULL DEFAULT '[]', facts TEXT NOT NULL DEFAULT '{}',
    signal TEXT NOT NULL DEFAULT '[]', reviewed_at REAL NOT NULL, review_after REAL NOT NULL);
CREATE TABLE decisions (key TEXT PRIMARY KEY, name TEXT NOT NULL, decision TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE queue (key TEXT PRIMARY KEY, name TEXT NOT NULL, first_seen REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, last_outcome TEXT);
CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL, finished_at REAL,
    status TEXT NOT NULL, history_start REAL, history_end REAL, stats TEXT NOT NULL DEFAULT '{}');
INSERT INTO decisions VALUES ('velvet sundown', 'Velvet Sundown', 'blocked', 1);
"""


def test_a_store_from_m58s_schema_reads_off_before_and_after_the_new_tables(tmp_path):
    p = tmp_path / "m58.db"
    con = sqlite3.connect(p)
    con.executescript(M58_SCHEMA)
    con.close()
    assert store.guard_on_readonly(p) is False
    con = store.db(p)                                           # CREATE TABLE IF NOT EXISTS adds the guard's
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"guard_switch", "guard_actions", "guard_log"} <= tables
    assert store.guard_on(con) is False
    assert con.execute("SELECT COUNT(*) FROM guard_switch").fetchone()[0] == 0
    assert store.blocked_keys(p) == {"velvet sundown"}           # M58's rows untouched
    con.close()


def _sources():
    for d in ("tool_service", "orchestrator", "scripts"):
        for f in sorted((REPO / d).glob("*.py")):
            yield f, f.read_text()


def test_only_the_toggle_route_writes_the_switch():
    writers = []
    for f, text in _sources():
        tree = ast.parse(text)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and "guard_switch" in node.value \
                        and any(w in node.value.upper() for w in ("INSERT", "UPDATE", "DELETE", "REPLACE")):
                    writers.append((f.name, fn.name))
    assert writers == [("ai_artists.py", "set_guard_on")]
    callers = []
    for f, text in _sources():
        for fn in ast.walk(ast.parse(text)):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name != "set_guard_on":
                if any(isinstance(n, ast.Attribute) and n.attr == "set_guard_on" or
                       isinstance(n, ast.Name) and n.id == "set_guard_on" for n in ast.walk(fn)):
                    callers.append((f.name, fn.name))
    assert callers == [("main.py", "ai_artists_guard")]
    route = [r for r in ts.app.routes if getattr(r, "endpoint", None) is ts.ai_artists_guard]
    assert [(r.path, sorted(r.methods)) for r in route] == [("/ai_artists/guard", ["POST"])]


def test_startup_turns_nothing_on(db, monkeypatch, sends):
    started = []
    monkeypatch.setattr(ts, "guard_start", lambda: started.append(1))
    ts.guard_startup()
    assert started == [] and store.guard_on_readonly(db) is False


# ── criterion 4: the toggle ─────────────────────────────────────────────────

def test_the_tool_service_toggle_writes_the_switch_and_starts_and_stops_the_loop(db, monkeypatch, sends):
    calls = []
    monkeypatch.setattr(ts, "guard_start", lambda: calls.append("start"))
    monkeypatch.setattr(ts, "guard_stop", lambda: calls.append("stop"))
    c = TestClient(ts.app)
    r = c.post("/ai_artists/guard", json={"on": True})
    assert r.status_code == 200, r.text
    assert r.json()["on"] is True and store.guard_on_readonly(db) is True
    r = c.post("/ai_artists/guard", json={"on": False})
    assert r.json()["on"] is False and store.guard_on_readonly(db) is False
    assert calls == ["start", "stop"]
    assert c.post("/ai_artists/guard", json={"on": "yes please"}).status_code == 422


def test_the_page_data_carries_the_guard(db, monkeypatch, sends):
    monkeypatch.setenv("SETTINGS_INSTANCE", "dev")
    d = TestClient(ts.app).get("/ai_artists").json()["guard"]
    assert d["on"] is False and d["players"] == [] and d["mode"] == {"live": False, "why": "instance 'dev'"}
    assert d["cap"]["reached"] is None and d["log"] == []


def _orch(monkeypatch):
    import ai_artist_review
    import main as orch_main
    monkeypatch.setattr(ai_artist_review, "TRANSPORT", httpx.ASGITransport(app=ts.app))
    return orch_main


def _orch_post(app, path, body, headers=None, cookies=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.0.2.10", 5555)),
                                     base_url="http://kronk.test", cookies=cookies or {}) as c:
            return await c.post(path, json=body, headers=headers or {})
    return asyncio.run(go())


def test_the_orchestrator_toggle_is_open_without_a_passphrase(db, monkeypatch):
    monkeypatch.setattr(ts, "_GUARD_EXECUTOR", g.LogOnly("test"))
    monkeypatch.setattr(ts, "guard_start", lambda: None)
    monkeypatch.delenv("SETTINGS_PASSPHRASE_HASH", raising=False)
    orch = _orch(monkeypatch)
    r = _orch_post(orch.app, "/api/ai_artists/guard", {"on": True})
    assert r.status_code == 200, r.text
    assert store.guard_on_readonly(db) is True


def test_the_orchestrator_toggle_needs_the_settings_session_when_a_passphrase_is_set(db, monkeypatch):
    import settings_auth
    monkeypatch.setattr(ts, "_GUARD_EXECUTOR", g.LogOnly("test"))
    monkeypatch.setattr(ts, "guard_start", lambda: None)
    monkeypatch.setenv("SETTINGS_PASSPHRASE_HASH", settings_auth.hash_passphrase("throwaway-guard-pass"))
    monkeypatch.setenv("SETTINGS_INSTANCE", "dev")
    monkeypatch.setenv("SETTINGS_AUDIT_LOG", str(db.parent / "audit.jsonl"))
    settings_auth.reset()
    orch = _orch(monkeypatch)
    origin = {"origin": "http://kronk.test"}
    r = _orch_post(orch.app, "/api/ai_artists/guard", {"on": True}, headers=origin)
    assert r.status_code == 403 and "locked" in r.json()["detail"]
    assert store.guard_on_readonly(db) is False
    u = _orch_post(orch.app, "/api/settings/unlock", {"passphrase": "throwaway-guard-pass"}, headers=origin)
    assert u.status_code == 200, u.text
    cookies = {settings_auth.cookie_name(): u.cookies[settings_auth.cookie_name()]}
    r = _orch_post(orch.app, "/api/ai_artists/guard", {"on": True}, headers=origin, cookies=cookies)
    assert r.status_code == 403                                  # no X-Settings-Token
    r = _orch_post(orch.app, "/api/ai_artists/guard", {"on": True},
                   headers={**origin, "x-settings-token": u.json()["token"]}, cookies=cookies)
    assert r.status_code == 200, r.text
    assert store.guard_on_readonly(db) is True
    # the page learns the token from its data read, which leaves the idle clock alone
    sess = next(iter(settings_auth._sessions.values()))
    sess.last -= 100
    before = sess.last

    async def get(cookies):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=orch.app, client=("192.0.2.10", 5555)),
                                     base_url="http://kronk.test", cookies=cookies) as c:
            return await c.get("/api/ai_artists")
    d = asyncio.run(get(cookies)).json()["guard_auth"]
    assert d == {"passphrase": True, "unlocked": True, "token": u.json()["token"]}
    assert sess.last == before
    assert asyncio.run(get({})).json()["guard_auth"] == {"passphrase": True, "unlocked": False, "token": None}
    settings_auth.reset()


def test_the_page_has_the_guard_section():
    page = (REPO / "orchestrator" / "static" / "ai_artists.html").read_text()
    for s in ("<h2>Guard</h2>", "no speakers listed", "api/ai_artists/guard", "X-Settings-Token",
              "would have", "cap reached", 'name="viewport"'):
        assert s in page, s


# ── criterion 5: off observes nothing; the loop's reads ──────────────────────

def test_guard_off_starts_no_poll(db, monkeypatch, sends):
    reads = []

    async def read_states(entities):
        reads.append("template")
        return []

    async def read_queue(qid):
        reads.append("queue")
        return {}

    monkeypatch.setattr(ts, "_guard_read_states", read_states)
    monkeypatch.setattr(ts, "_guard_read_queue", read_queue)
    monkeypatch.setattr(ts, "_GUARD_TASK", None)

    async def go():
        ts.guard_startup()
        for _ in range(5):
            await asyncio.sleep(0)
        return ts.guard_running()

    assert asyncio.run(go()) is False and reads == []


def test_toggled_off_the_loop_stops_reading(db, monkeypatch):
    reads = []

    async def read_states(entities):
        reads.append("template")
        return []

    monkeypatch.setattr(ts, "_guard_read_states", read_states)
    monkeypatch.setattr(ts, "_GUARD_TASK", None)
    monkeypatch.setattr(ts, "_GUARD_EXECUTOR", g.LogOnly("test"))
    monkeypatch.setattr(ts_config.current().music.guard, "players", [KITCHEN])
    real_sleep = asyncio.sleep

    async def go():
        ts.guard_start()
        await real_sleep(0.01)
        assert ts.guard_running() and reads and set(reads) == {"template"}
        ts.guard_stop()
        await real_sleep(0.01)
        n = len(reads)
        await real_sleep(0.01)
        return n, len(reads), ts.guard_running()

    with patch.object(g, "GUARD_POLL_S", 0.001):
        n, m, running = asyncio.run(go())
    assert n == m and running is False


def test_a_tick_is_one_template_call_and_a_queue_read_only_on_a_new_track(db):
    on(db)
    reads, states = [], {KITCHEN: ha(), SONOS: SONOS_HA}

    async def read_states(entities):
        reads.append(("template", tuple(entities)))
        return [g.ha_shape(states[e]) for e in entities if e in states]

    async def read_queue(qid):
        reads.append(("queue", qid))
        return PANDORA_STATION if qid.startswith("up") else SONOS_AUTOPLAY

    gd = guard(g.LogOnly("test"), db, players=[KITCHEN, SONOS], read_states=read_states, read_queue=read_queue)
    asyncio.run(gd.tick())
    assert reads == [("template", (KITCHEN, SONOS)), ("queue", "up20f83b0ac919"),
                     ("queue", "RINCON_F0F6C157FD4801400")]
    reads.clear()
    asyncio.run(gd.tick())                                       # same titles: no MA read
    assert reads == [("template", (KITCHEN, SONOS))]
    reads.clear()
    states[KITCHEN] = ha(title="Another")
    asyncio.run(gd.tick())
    assert reads == [("template", (KITCHEN, SONOS)), ("queue", "up20f83b0ac919")]
    reads.clear()
    states[KITCHEN] = ha(title="Another", state="paused")
    asyncio.run(gd.tick())
    states[KITCHEN] = ha(title="Another")
    asyncio.run(gd.tick())                                       # seen playing again: read again
    assert reads.count(("queue", "up20f83b0ac919")) == 1


def test_an_empty_list_makes_no_call(db):
    reads = []

    async def read_states(entities):
        reads.append(entities)
        return []

    assert asyncio.run(guard(g.LogOnly("t"), db, players=[], read_states=read_states).tick()) == []
    assert reads == []


def test_a_failed_queue_read_is_read_again_next_tick(db):
    on(db)
    n = []

    async def read_states(entities):
        return [g.ha_shape(ha())]

    async def read_queue(qid):
        n.append(qid)
        if len(n) == 1:
            raise ts.MAError("Music Assistant is unreachable (OSError).")
        return PANDORA_STATION

    gd = guard(g.LogOnly("t"), db, players=[KITCHEN], read_states=read_states, read_queue=read_queue)
    assert asyncio.run(gd.tick()) == []
    assert [o["outcome"] for o in asyncio.run(gd.tick())] == ["would_have"]


def test_the_template_reads_only_listed_entities_and_the_fields_r1_names():
    t = g.states_template([KITCHEN, "media_player.x'); evil", SONOS])
    assert json.dumps([KITCHEN, SONOS]) in t and "evil" not in t
    for f in ("media_title", "media_artist", "media_content_id", "source", "active_queue", "device_key",
              "'music_assistant'"):
        assert f in t
    rows = g.parse_states(json.dumps([ha(), SONOS_HA]))
    assert rows[1]["attributes"]["device_key"] == "RINCON_F0F6C157FD4801400"
    assert rows[1]["attributes"]["active_queue"] is None


# ── the feed command (criteria R7) ──────────────────────────────────────────

def test_feed_refuses_on_production_writing_nothing(tmp_path, monkeypatch):
    p = tmp_path / "never.db"
    monkeypatch.setattr(store, "AI_ARTISTS_DB", p)
    monkeypatch.setenv("SETTINGS_INSTANCE", "production")
    monkeypatch.setenv("MUSIC_DRY_RUN", "0")
    pair = tmp_path / "pair.json"
    pair.write_text(json.dumps({"ha_state": ha(), "queue": PANDORA_STATION}))
    out = io.StringIO()
    assert g.feed(["feed", str(pair)], out=out) == 2
    assert "refused" in out.getvalue() and not p.exists()


def test_feed_on_dev_logs_would_have(db, monkeypatch, sends):
    monkeypatch.setenv("SETTINGS_INSTANCE", "dev")
    monkeypatch.setenv("MUSIC_DRY_RUN", "0")
    monkeypatch.setattr(ts_config.current().music.guard, "players", [KITCHEN])
    on(db)
    out = io.StringIO()
    stdin = io.StringIO(json.dumps({"ha_state": ha(), "queue": PANDORA_STATION}))
    assert g.feed(["feed", "-"], stdin=stdin, out=out) == 0
    res = json.loads(out.getvalue())
    assert res["outcome"] == "would_have" and res["act"] == g.THUMB_SKIP and res["mode"]["live"] is False
    con = store.db(db)
    assert store.guard_log_rows(con)[0]["outcome"] == "would_have"
    con.close()
    assert sends.ma == [] and sends.ha == []


def test_no_http_route_feeds_a_pair():
    paths = {getattr(r, "path", "") for r in ts.app.routes}
    assert not [p for p in paths if "feed" in p or "guard" in p and p != "/ai_artists/guard"]


# ── R2: guard.players in music.yaml ─────────────────────────────────────────

def test_guard_players_defaults_empty_and_validates():
    assert ts_config.Music().guard.players == []
    ts_config.Music.model_validate({"guard": {"players": LISTED}})
    for bad in (["upper_shield"], [KITCHEN, KITCHEN], ["media_player.UPPER"], "media_player.x"):
        with pytest.raises(Exception):
            ts_config.Music.model_validate({"guard": {"players": bad}})
    with pytest.raises(Exception):
        ts_config.Music.model_validate({"guard": {"players": [], "on": True}})   # no switch in config


def test_tool_services_validate_route_accepts_the_key():
    """The orchestrator's /settings save checks music.yaml against
    tool_service's /config/validate (settings_save.py)."""
    shipped = (REPO / "config" / "music.yaml").read_text()
    text = shipped + f"\nguard:\n  players:\n    - {KITCHEN}\n    - {SONOS}\n"
    r = TestClient(ts.app).post("/config/validate", json={"name": "music.yaml", "text": text})
    assert r.status_code == 200, r.text
    assert r.json().get("ok") is True, r.json()


def test_the_image_copies_the_guard():
    assert "ai_guard.py" in (REPO / "tool_service" / "Dockerfile").read_text()


# ── rate_music is unchanged and goes through the one gate ───────────────────

def test_rate_music_thumbs_down_goes_through_thumb_down_and_skip():
    src = ast.parse((REPO / "tool_service" / "main.py").read_text())
    rate = next(n for n in ast.walk(src) if isinstance(n, ast.AsyncFunctionDef) and n.name == "rate_music")
    calls = {n.func.id for n in ast.walk(rate) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "thumb_down_and_skip" in calls
    assert "ha_call_service" not in calls
    sent = [n for n in ast.walk(rate) if isinstance(n, ast.Constant) and n.value == "music/favorites/set_item"]
    assert sent == []                                            # only thumb_down_and_skip sends the dislike
