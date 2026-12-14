"""Work item M61-step2: code plays only an exact music match
(docs/sprint/M61-step2-criteria.md).

Covers, offline (MA and the model stubbed; no sockets):
  - criterion 2, the exact rule (music_resolve.exact_match): one item after
    the merge across providers plays; two distinct items of one name
    answer candidates; the radio suffix; M43 F7's artist reading; `said`
    adds candidates and never vetoes; a playlist on the named provider;
  - criterion 3, no hidden fuzzy play: _pandora_station keeps only a name
    exact under the radio rule; a name with no candidates is a not-found
    with no play_media (also tests/test_music_live_pin.py, with the 503 for
    MA unreachable and the literal play of a link);
  - criterion 5, home: a delegated home play that is not exact hands back
    by code with a note naming the ask and the closest, and the
    coordinator then calls ask_music; with no hand-back offered, home ends
    on the code not-found sentence.
The rounds (criterion 4) are in tests/test_m43_music_agent.py; a candidate
under 0.45 still offered in test_music_candidates_have_no_floor there.
"""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import agents
import tools
import tool_service.main as ts
from tool_service import music_resolve as mr
from tests.test_error_surfacing import FakeHA, music_env  # noqa: F401  (fixture)
from tests.test_m43_music_agent import NOT_FOUND, PLAYED, UNDECIDED, ToolService
from tests.test_m62_handback import Model, _call, _text
from tests.test_music_resolve import search_env  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("no_network")


def _item(name, media_type, uri, artists=(), provider="ytmusic", library=False):
    return {"name": name, "uri": uri, "media_type": media_type,
            "provider": "library" if library else provider,
            "artists": [{"name": a} for a in artists],
            "provider_mappings": [{"provider_domain": provider}]}


def _cands(*items):
    out = {}
    for i in items:
        key = "radio" if i["media_type"] == "radio" else f"{i['media_type']}s"
        out.setdefault(key, []).append(i)
    return mr.candidates_from_search(out)


def _exact(cands, query, media_type=None, artist=None):
    q = mr.normalize(query, artist, combine_artist=True)
    w = mr.exact_match(mr.rank(cands, q, media_type), q, media_type)
    return w.uri if w else None


# ── criterion 2: the exact rule ─────────────────────────────────────────────

def test_one_item_on_two_providers_is_one_item_and_plays_the_library_copy():
    cands = _cands(_item("Blue Lines", "album", "ytmusic://album/BL", ["Massive Attack"]),
                   _item("Blue Lines", "album", "library://album/7", ["Massive Attack"],
                         provider="filesystem_local", library=True))
    assert _exact(cands, "Blue Lines", "album", "Massive Attack") == "library://album/7"
    assert _exact(cands, "blue lines!", "album") == "library://album/7"         # folding


def test_the_named_provider_picks_the_copy():
    cands = _cands(_item("Blue Lines", "album", "ytmusic://album/BL", ["Massive Attack"]),
                   _item("Blue Lines", "album", "library://album/7", ["Massive Attack"],
                         provider="filesystem_local", library=True))
    assert _exact(cands, "Blue Lines on YouTube Music", "album") == "ytmusic://album/BL"


def test_one_title_by_two_artists_is_two_items_and_no_play():
    cands = _cands(_item("Hurt", "track", "ytmusic://track/JC", ["Johnny Cash"]),
                   _item("Hurt", "track", "ytmusic://track/NIN", ["Nine Inch Nails"]))
    assert _exact(cands, "Hurt", "track") is None
    assert _exact(cands, "Hurt", "track", "Johnny Cash") == "ytmusic://track/JC"
    assert _exact(cands, "Hurt by Nine Inch Nails", "track") == "ytmusic://track/NIN"
    assert _exact(cands, "Hurt", "track", "Trent Reznor") is None              # the artist is checked


def test_one_name_as_album_and_artist_with_no_type_is_two_items():
    cands = _cands(_item("Pulse", "album", "ytmusic://album/P", ["Pink Floyd"]),
                   _item("Pulse", "artist", "ytmusic://artist/P"))
    assert _exact(cands, "Pulse") is None
    assert _exact(cands, "Pulse", "album") == "ytmusic://album/P"
    assert _exact(cands, "Pulse", "artist") == "ytmusic://artist/P"


@pytest.mark.parametrize("query", ["Nujabes", "Nujabes Radio", "nujabes station", "Nujabes radio station"])
def test_radio_compares_without_one_trailing_radio_or_station(query):
    cands = _cands(_item("Nujabes Radio", "radio", "library://radio/3", provider="pandora", library=True),
                   _item("Nujabes Radio Mix", "radio", "library://radio/4", provider="pandora", library=True))
    assert _exact(cands, query, "radio") == "library://radio/3"


def test_the_radio_rule_takes_one_suffix_only():
    assert mr.radio_key("Radio Radio") == "radio"
    assert mr.radio_key("Hotel Costes Radio Station") == "hotel costes"
    assert mr.radio_key("Radio Ga Ga") == "radio ga ga"


def test_f7_the_artist_equal_to_the_query_with_no_type_is_the_artist():
    cands = _cands(_item("Portishead", "artist", "library://artist/40", library=True,
                         provider="filesystem_local"),
                   _item("Portishead", "album", "ytmusic://album/PH", ["Portishead"]))
    assert _exact(cands, "Portishead", None, "Portishead") == "library://artist/40"
    assert _exact(cands, "Portishead") is None                                  # no artist: two items
    assert _exact(cands, "Portishead", "album", "Portishead") == "ytmusic://album/PH"


def test_a_title_with_by_in_it_is_read_whole_too():
    cands = _cands(_item("Stand by Me", "track", "ytmusic://track/SBM", ["Ben E. King"]))
    assert _exact(cands, "Stand by Me", "track") == "ytmusic://track/SBM"


def test_a_playlist_matches_on_its_name_and_the_named_provider():
    cands = _cands(_item("Hotel Costes", "playlist", "library://playlist/49", provider="builtin", library=True))
    assert _exact(cands, "Hotel Costes", "playlist") == "library://playlist/49"
    assert _exact(cands, "Hotel Costes on YouTube Music", "playlist") is None


def test_a_near_miss_is_not_exact():
    cands = _cands(_item("Destiny Waiving", "album", "ytmusic://album/R", ["Ulrich Schnauss", "Mark Peters"]))
    assert _exact(cands, "Destiny Waving", "album", "Ulrich Schnauss") is None
    assert _exact(cands, "Destiny Waiving", "album", "Ulrich Schnauss") == "ytmusic://album/R"


def _resolve(search, query, media_type, said=None):
    async def search_each(text, types, limit):
        return search.get(text, {})

    async def nothing(*a, **k):
        return []
    nq = mr.normalize(query)
    also = [mr.normalize(said)] if said else []
    return asyncio.run(mr.resolve_named(nq, media_type, also, search_each=search_each, library_items=nothing,
                                        library_scored=(), all_types=["artist", "album", "track", "playlist"],
                                        search_limit=10, artist_limit=10))


HOTEL = {"radio": [_item("Hotel Costes Radio", "radio", "library://radio/5", provider="pandora", library=True)]}
FRENCH = {"radio": [_item("French Cafe Radio", "radio", "library://radio/6", provider="pandora", library=True)]}


def test_said_never_vetoes_an_exact_query():
    res = _resolve({"Hotel Costes Radio": HOTEL, "French Cafe": FRENCH}, "Hotel Costes Radio", "radio",
                   said="French Cafe")
    assert res.winner.uri == "library://radio/5"
    assert {c.uri for c in res.ranked} == {"library://radio/5", "library://radio/6"}   # said added one


def test_said_alone_never_makes_a_winner():
    res = _resolve({"Hotel Costas": {}, "Hotel Costes Radio": HOTEL}, "Hotel Costas", "radio",
                   said="Hotel Costes Radio")
    assert res.winner is None and [c.uri for c in res.ranked] == ["library://radio/5"]


# ── criterion 3: no hidden fuzzy play ───────────────────────────────────────

def test_a_pandora_lookup_that_is_not_exact_plays_nothing(search_env):
    """Before, item_by_name's answer played whatever it was: MA's first
    global hit when the library had no such station."""
    search_env.station_item = {"name": "Sounds of Woodstock Radio", "uri": "library://radio/264", "item_id": "264",
                               "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]}
    search_env.search = {}
    r = TestClient(ts.app).post("/music", json={"query": "Woodstock", "media_type": "radio"})
    assert r.status_code == 502 and search_env.calls == []
    assert r.json()["detail"] == "I couldn't find a station called Woodstock in Music Assistant."
    assert ("music/item_by_name", {"name": "Woodstock", "media_type": "radio"}) in search_env.ma_calls


def test_a_pandora_lookup_that_is_exact_under_the_radio_rule_plays(search_env):
    search_env.station_item = {"name": "WOODSTOCK Radio", "uri": "library://radio/262", "item_id": "262",
                               "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]}
    with patch.object(ts.config_loader.current().music.verify, "timeout_s", 5):
        r = TestClient(ts.app).post("/music", json={"query": "Woodstock station", "media_type": "radio"})
    assert r.status_code == 200, r.text
    assert search_env.calls[0][2]["media_id"] == "library://radio/262" and search_env.searches == []


def test_a_name_with_no_candidates_sends_no_play_media(search_env):
    search_env.search = {}
    r = TestClient(ts.app).post("/music", json={"query": "Zorblax Fnordwave", "kind": "named", "candidates": 8})
    assert r.status_code == 502 and search_env.calls == []
    assert r.json()["detail"] == "I couldn't find anything called Zorblax Fnordwave in Music Assistant."


# ── criterion 5: home plays exact only and hands the rest back ──────────────

PLAY = "Play Spirit on the Water by Bob Dylan in the kitchen"


def _drive(model, service, handback=True):
    async def go():
        with patch("agents.llm.stream", new=model.stream), patch("tools.httpx.AsyncClient", new=service), \
             patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
            return [ev async for ev in agents.run_stream(agents.COORDINATOR, PLAY, [], handback=handback)]
    return asyncio.run(go())


HOME_PLAY = {"query": "Spirit on the Water", "artist": "Bob Dylan", "media_type": "track", "player": "kitchen"}


def test_a_delegated_home_play_that_is_not_exact_hands_back_by_code_and_music_plays():
    model = Model(coordinator=[_call("ask_home", {"query": PLAY}),
                               _call("ask_music", {"query": PLAY}, cid="c2"), "(never reached)"],
                  home=[_call("play_music", HOME_PLAY), "Now playing it! (home's model text)"],
                  music=[_call("play_music", HOME_PLAY)])
    svc = ToolService(UNDECIDED, PLAYED)
    events = _drive(model, svc)
    assert len(model.offered("home")) == 1                    # no home model round after the tool
    first = model.tool_results()[0]
    assert first.startswith("[HANDED BACK by the home specialist, not an answer: \"No exact match for the play "
                            "\"Spirit on the Water\" by Bob Dylan (track) on kitchen;")
    assert "Closest: track Spirit on the Water by Bob Dylan (ytmusic); track 12 Door of Holy Spirits" in first
    assert first.endswith("ask_home is not available again in this request.]")
    assert model.offered("music"), "the coordinator did not call ask_music"
    assert svc.posts[0][1]["candidates"] == tools.MAX_CANDIDATES          # home asked, to name them
    assert _text(events).startswith("Dry run: would play the track Spirit on the Water by Bob Dylan")
    assert "home's model text" not in _text(events)


def test_home_with_no_handback_offered_ends_on_the_not_found():
    """The request's one hand-back used, or the coordinator may not hand
    back: home's play ends on the code not-found, terminal."""
    model = Model(coordinator=[_call("ask_home", {"query": PLAY}), "(coordinator text)"],
                  home=[_call("play_music", HOME_PLAY), "Now playing it! (home's model text)"])
    events = _drive(model, ToolService(UNDECIDED), handback=False)
    assert len(model.offered("home")) == 1
    assert _text(events) == f"I couldn't play that. {NOT_FOUND}"


def test_home_pinned_ends_on_the_not_found():
    model = Model(home=[_call("play_music", HOME_PLAY), "Now playing it!"])

    async def go():
        with patch("agents.llm.stream", new=model.stream), patch("tools.httpx.AsyncClient", new=ToolService(UNDECIDED)), \
             patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
            return [ev async for ev in agents.run_stream(agents.AGENTS["home"], PLAY, [], allow_escalation=True)]
    events = asyncio.run(go())
    assert _text(events) == f"I couldn't play that. {NOT_FOUND}"
    assert not [e for e in events if e["type"] == "escalated"]


def test_an_exact_home_play_plays():
    model = Model(coordinator=[_call("ask_home", {"query": PLAY}), "(never reached)"],
                  home=[_call("play_music", HOME_PLAY)])
    events = _drive(model, ToolService(PLAYED))
    assert not model.offered("music")
    assert _text(events).startswith("Dry run: would play the track Spirit on the Water by Bob Dylan")


def test_the_note_names_the_ask_and_at_most_five_closest():
    cands = [{"name": f"S{i}", "artist": None, "media_type": "track", "providers": ["ytmusic"]} for i in range(8)]
    note = tools.home_handback_note({"query": "x", "media_type": "track"}, "x", cands)
    assert note.startswith('No exact match for the play "x" (track); ')
    assert "S4 (ytmusic)" in note and "S5" not in note and note.endswith("Nothing is playing.")
    assert tools.home_handback_note({}, "x", []).count("Closest: none.") == 1
