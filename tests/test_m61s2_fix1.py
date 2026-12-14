"""Work item M61-step2, fix round 1 (docs/sprint/M61-step2-criteria.md,
"Rulings on the test"; docs/sprint/M61-step2-fix1.md).

Covers, offline (MA and the model stubbed; no sockets):
  - F1: the candidate round's tool result carries the facts the model
    decides without: on a voice request, that the words came through
    speech recognition, with the sentence as heard; which candidates the
    household's library holds (tool_service's `library` field and the
    mark on the line); that the list is ranked. The speech fact is not on
    a typed request. Pick 0 is "none could be what the user meant", asked
    after the list.
  - F2: when two or more items carry the asked name, the not-found (pick 0,
    an undecided ending, the 502) names them and never says "couldn't
    find".
  - F4: a call the model marked genre that the genre plan does not read as
    one gets no candidate round: an exact name plays, anything else is the
    not-found.
  - F5: the merge reads an inverted "Last, First" credit as "First Last".
"""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import agents
import origin
import tools
import tool_service.main as ts
from tool_service import music_resolve as mr
from tests.test_error_surfacing import FakeHA, music_env  # noqa: F401  (fixture)
from tests.test_m43_music_agent import PLAYED, Model, ToolService, _call, _spoken
from tests.test_music_resolve import search_env  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("no_network")

MUSIC = agents.AGENTS["music"]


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


def _run_music(model, service, said, voice):
    """The music agent's run with the request's own words and transport set,
    as main._run_pipeline sets them."""
    async def go():
        st, vt = origin.said.set(said), origin.voice.set(voice)
        try:
            with patch("agents.llm.stream", new=model), patch("tools.httpx.AsyncClient", new=service), \
                 patch("agents.metrics.record"), patch("agents.weather_context", new=AsyncMock(return_value=None)):
                return [ev async for ev in agents.run_stream(MUSIC, said, [])]
        finally:
            origin.voice.reset(vt)
            origin.said.reset(st)
    return asyncio.run(go())


PAROV = {"name": "Parov Stelar Radio", "artist": None, "media_type": "radio", "uri": "library://radio/12",
         "providers": ["library", "pandora"], "library": True, "score": 0.74}
CRACKER = {"name": "Cracker Radio", "artist": None, "media_type": "radio", "uri": "library://radio/3",
           "providers": ["library", "pandora"], "library": True, "score": 0.68}
STRANGER = {"name": "Parapet Stellar", "artist": "Somebody", "media_type": "track", "uri": "ytmusic://track/X",
            "providers": ["ytmusic"], "library": False, "score": 0.5}
STATIONS = (200, {"status": "undecided", "player": "Kitchen", "candidates": [PAROV, CRACKER, STRANGER],
                  "not_found": "I couldn't find a station called Parapstellar Radio in Music Assistant. "
                               "The closest I found was Parov Stelar Radio."})
HEARD = "Play Parapstellar Radio in Pandora."


# ── F1: the facts in the candidate result ───────────────────────────────────

def test_a_voice_candidate_round_says_it_was_heard_and_what_was_heard():
    model = Model([_call("play_music", {"query": "Parapstellar Radio", "media_type": "radio"})],
                  [_call("play_music", {"query": "Parov Stelar Radio", "pick": 1}, cid="c2")])
    _run_music(model, ToolService(STATIONS, PLAYED), HEARD, voice=True)
    text = model.calls[1]["messages"][-1]["content"]
    assert text.startswith(tools.CANDIDATES_FIRST_TEXT)
    assert "speech recognition" in text and "mishears names" in text
    assert f'speech recognition heard "{HEARD}"' in text
    assert tools.CANDIDATES_RANKED_FACT in text
    # the ask comes last, after the facts and the list; pick 0 is "none could be"
    assert text.endswith(tools.CANDIDATES_FIRST_ASK)
    assert "pick 0 if none of them could be what the user meant" in text


def test_a_typed_candidate_round_has_no_speech_fact():
    model = Model([_call("play_music", {"query": "Parapstellar Radio", "media_type": "radio"})],
                  [_call("play_music", {"query": "Parov Stelar Radio", "pick": 1}, cid="c2")])
    _run_music(model, ToolService(STATIONS, PLAYED), HEARD, voice=False)
    text = model.calls[1]["messages"][-1]["content"]
    assert "speech recognition" not in text and HEARD not in text
    assert tools.CANDIDATES_RANKED_FACT in text and text.endswith(tools.CANDIDATES_FIRST_ASK)


def test_the_list_marks_what_the_household_library_holds():
    model = Model([_call("play_music", {"query": "Parapstellar Radio", "media_type": "radio"})],
                  [_call("play_music", {"query": "Parov Stelar Radio", "pick": 1}, cid="c2")])
    _run_music(model, ToolService(STATIONS, PLAYED), HEARD, voice=True)
    text = model.calls[1]["messages"][-1]["content"]
    assert tools.CANDIDATES_LIBRARY_FACT in text
    assert "1. radio Parov Stelar Radio (library, pandora); in the household's library" in text
    assert "3. track Parapet Stellar by Somebody (ytmusic)\n" in text + "\n"    # not marked


def test_no_library_fact_when_nothing_is_owned():
    stranger = (200, {"status": "undecided", "player": "Kitchen", "candidates": [STRANGER],
                      "not_found": "I couldn't find that."})
    model = Model([_call("play_music", {"query": "Parapet"})],
                  [_call("play_music", {"query": "Parapet", "pick": 1}, cid="c2")])
    _run_music(model, ToolService(stranger, PLAYED), "Play Parapet.", voice=True)
    text = model.calls[1]["messages"][-1]["content"]
    assert tools.CANDIDATES_LIBRARY_FACT not in text and "household's library" not in text


def test_tool_service_candidates_carry_the_library_flag():
    ranked = _cands(_item("Blue Lines", "album", "library://album/7", ["Massive Attack"],
                          provider="filesystem_local", library=True),
                    _item("Blue Line", "album", "ytmusic://album/B", ["Someone"]))
    offer = ts._candidates(ranked, 8)
    assert [(c["uri"], c["library"]) for c in offer] == [("library://album/7", True), ("ytmusic://album/B", False)]


# ── F2: same-named items are named, never "couldn't find" ───────────────────

DIVISION_BELL = {"albums": [
    _item("The Division Bell", "album", "library://album/31", ["Pink Floyd"], provider="filesystem_local",
          library=True),
    _item("The Division Bell", "album", "ytmusic://album/AM", ["Amiteve"]),
    _item("Division Bell's", "album", "ytmusic://album/DB", ["Somebody"]),
]}
SAME_NAME = "I found The Division Bell by Pink Floyd and by Amiteve, and couldn't tell which you meant."


def test_two_same_named_items_answer_with_the_same_name_sentence(search_env):
    search_env.search = {"The Division Bell": DIVISION_BELL}
    body = {"query": "The Division Bell", "media_type": "album"}
    asked = TestClient(ts.app).post("/music", json={**body, "candidates": 8})
    assert asked.status_code == 200 and search_env.calls == []
    assert asked.json()["status"] == "undecided" and asked.json()["same_name"] is True
    assert asked.json()["not_found"] == SAME_NAME
    plain = TestClient(ts.app).post("/music", json=body)
    assert plain.status_code == 502 and plain.json()["detail"] == SAME_NAME
    assert "couldn't find" not in SAME_NAME


def test_no_same_named_item_keeps_the_not_found(search_env):
    search_env.search = {"Sea Monster by Jellyfish": {"albums": [
        _item("Sea Monster", "album", "ytmusic://album/JP", ["Joey Pecoraro"])]}}
    r = TestClient(ts.app).post("/music", json={"query": "Sea Monster", "artist": "Jellyfish",
                                                "media_type": "album", "candidates": 8})
    assert r.json()["same_name"] is False
    assert r.json()["not_found"].startswith("I couldn't find an album called Sea Monster by Jellyfish")


def test_the_same_name_sentence_shapes():
    def c(name, mt, artist=None):
        return mr.Candidate(uri=f"x://{name}/{artist}", media_type=mt, name=name,
                            artists=[artist] if artist else [])
    assert ts._same_name_sentence([c("Toys In The Attic", "album", "Aerosmith"),
                                   c("Toys in the Attic", "album", "Moonalice"),
                                   c("Toys in the Attic", "album", "Treehouse"),
                                   c("Toys in the Attic", "album", "A"), c("Toys in the Attic", "album", "B")]) == (
        "I found Toys In The Attic by Aerosmith, by Moonalice, by Treehouse and 2 more, "
        "and couldn't tell which you meant.")
    assert ts._same_name_sentence([c("Pulse", "album", "Pink Floyd"), c("Pulse", "artist")]) == (
        "I found the album Pulse by Pink Floyd and the artist Pulse, and couldn't tell which you meant.")


BELLS = [{"name": "The Division Bell", "artist": "Pink Floyd", "media_type": "album", "uri": "library://album/31",
          "providers": ["filesystem_local"], "library": True, "score": 1.04},
         {"name": "The Division Bell", "artist": "Amiteve", "media_type": "album", "uri": "ytmusic://album/AM",
          "providers": ["ytmusic"], "library": False, "score": 1.01}]
BELLS_UNDECIDED = (200, {"status": "undecided", "player": "Kitchen", "candidates": BELLS,
                         "not_found": SAME_NAME, "same_name": True})


def test_pick_zero_on_same_named_items_speaks_the_same_name_sentence():
    model = Model([_call("play_music", {"query": "The Division Bell", "media_type": "album"})],
                  [_call("play_music", {"query": "The Division Bell", "pick": 0}, cid="c2")])
    ev = _run_music(model, ToolService(BELLS_UNDECIDED), "Play the album, The Division Bell.", voice=True)
    assert _spoken(ev) == SAME_NAME


@pytest.mark.parametrize("second", [{"pick": 7}, None])
def test_an_undecided_ending_on_same_named_items_speaks_the_same_name_sentence(second):
    """A refused pick, and a turn that ends with no pick (the closing)."""
    rounds = [[_call("play_music", {"query": "The Division Bell", "media_type": "album"})]]
    if second:
        rounds.append([_call("play_music", {"query": "The Division Bell", **second}, cid="c2")])
    else:
        rounds.append("The Division Bell, I think.")
    ev = _run_music(Model(*rounds), ToolService(BELLS_UNDECIDED), "Play the album, The Division Bell.", voice=True)
    assert _spoken(ev) == SAME_NAME


# ── F4: a genre call that is not a genre gets no candidate round ────────────

ASSET = {"playlists": [_item("Asset", "playlist", "ytmusic://playlist/A")],
         "albums": [_item("Acid Jazz Classics", "album", "ytmusic://album/AJ", ["Various"])]}


def test_a_genre_call_the_genre_plan_does_not_read_is_not_found_not_candidates(search_env):
    """Row 9, "play some Asset Jazz.": the model marked it genre, the genre
    plan answered not a genre, and with eight candidates the model picked
    the playlist "Asset"."""
    search_env.search = {"Asset Jazz": ASSET}
    with patch.object(ts, "_genre_plan", new=AsyncMock(return_value=None)):
        r = TestClient(ts.app).post("/music", json={"query": "Asset Jazz", "kind": "genre", "candidates": 8})
    assert r.status_code == 502 and search_env.calls == []
    assert r.json()["detail"].startswith("I couldn't find anything called Asset Jazz")


def test_a_genre_call_that_names_one_item_exactly_still_plays(search_env):
    search_env.search = {"Asset": ASSET}
    with patch.object(ts, "_genre_plan", new=AsyncMock(return_value=None)):
        TestClient(ts.app).post("/music", json={"query": "Asset", "kind": "genre", "candidates": 8})
    assert search_env.calls[0][2]["media_id"] == "ytmusic://playlist/A"


def test_a_named_call_keeps_the_candidate_round(search_env):
    search_env.search = {"Asset Jazz": ASSET}
    r = TestClient(ts.app).post("/music", json={"query": "Asset Jazz", "kind": "named", "candidates": 8})
    assert r.status_code == 200 and r.json()["status"] == "undecided"


# ── F5: an inverted credit merges ───────────────────────────────────────────

def test_an_inverted_credit_is_the_same_item():
    cands = _cands(_item("Beans and Cornbread", "track", "library://track/1", ["Louis Jordan"],
                         provider="filesystem_local", library=True),
                   _item("Beans and Cornbread", "track", "library://track/2", ["Jordan, Louis"],
                         provider="filesystem_local", library=True))
    assert len(mr.merged(cands)) == 1
    q = mr.normalize("Beans and Cornbread")
    assert mr.exact_match(mr.rank(cands, q, "track"), q, "track").uri == "library://track/1"


def test_an_inverted_credit_matches_the_artist_asked():
    cands = _cands(_item("Beans and Cornbread", "track", "library://track/2", ["Jordan, Louis"],
                         provider="filesystem_local", library=True))
    q = mr.normalize("Beans and Cornbread", "Louis Jordan", combine_artist=True)
    assert mr.exact_match(mr.rank(cands, q, "track"), q, "track").uri == "library://track/2"


@pytest.mark.parametrize("credit,key", [
    ("Jordan, Louis", "louis jordan"),
    ("Louis Jordan", "louis jordan"),
    ("Crosby, Stills & Nash", "crosby stills and nash"),       # a band name with a comma stays
    ("Earth, Wind & Fire", "earth wind and fire"),
    ("Smith, Jones, Brown", "smith jones brown"),              # two commas: a list, not an inversion
])
def test_artist_key(credit, key):
    assert mr.artist_key(credit) == key
