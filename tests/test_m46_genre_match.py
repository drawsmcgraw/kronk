"""Work item M46: genre requests play what was asked.

docs/sprint/M46-criteria.md (its rulings override the scope), the review
(docs/sprint/M46-review.md) and
docs/incidents/INVESTIGATION_2026-11-29_chillhop_queue_end.md.

Ranking is asserted on taste.rank's list or with a deterministic rng, never
on choose's weighted random first (ruling 1d). No sockets: the taste DB is
a file under tmp_path, MA's search is a dict.
"""
import asyncio
import json
import random
import sqlite3
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import tool_service.main as ts
from tool_service import music_resolve, taste
from tests.test_error_surfacing import music_env  # noqa: F401  (fixture)
from tests.test_m12_fix1_text import _under_server_span, ts_traced  # noqa: F401  (fixture)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "m46"
CHILL = taste.validate({"genres": {"chill": ["deep house", "downtempo"]}})


# ── the fold and the match (scope 3, ruling 4d) ─────────────────────────────

@pytest.mark.parametrize("a, b", [
    ("lo-fi", "lofi"), ("lofi", "lo fi"), ("lo fi", "Lo-Fi"), ("chillhop", "chill hop"),
    ("Chill-Hop", "chillhop"), ("trip-hop", "triphop"), ("triphop", "trip hop"), ("trip hop", "Trip-Hop"),
])
def test_spellings_fold_together(a, b):
    assert taste.term_matches(a, b) and taste.term_matches(b, a)


def test_pop_never_matches_inside_hiphop():
    assert not taste.term_matches("pop", "hiphop")
    assert not taste.term_matches("pop", "hip-hop")
    assert not taste.term_matches("trip hop", "hop")       # a tag "hop" is not a trip hop artist
    assert taste.term_matches("hip hop", "Hip-Hop")


def test_a_broader_tag_does_not_match_a_narrower_phrase():
    """Fault 2: 'anime pop' matched every artist tagged 'pop' (Sublime,
    2026-11-08). Decided in M46: 'house' does not match 'deep house' either
    (53 house artists here, Fantastic Plastic Machine among them); a
    narrower tag still serves a broader request."""
    assert not taste.term_matches("anime pop", "pop")
    assert not taste.term_matches("deep house", "house")
    assert taste.term_matches("house", "deep house")
    assert taste.term_matches("anime pop", "Anime Pop")
    assert taste.term_matches("anime pop", "Best J-pop/Anime Songs Playlist 2026")   # order is free


def test_the_result_names_of_the_review_pass_the_filter():
    """Ruling 1b: the names MA returned for the folded phrases the code
    searches. Before M46: 1 of 10 and 3 of 10."""
    names = json.loads((FIXTURES / "result_names.json").read_text())
    for phrase in ("lo fi chill hop", "chill hop"):
        failed = [n for n in names[phrase] if not taste.term_matches(phrase, n)]
        assert not failed, (phrase, failed)
    assert all(taste.term_matches("chill hop", n) for n in names["lo fi chill hop"])


# ── phrase expansion (scope 1, ruling 2a) ───────────────────────────────────

@pytest.mark.parametrize("phrase", ["chill hop", "lo fi chill hop", "chill hop beats", "chillhop",
                                    "lofi chill hop"])
def test_a_genre_of_its_own_is_not_rewritten_by_a_word_inside_it(phrase):
    assert taste.genre_terms(phrase, CHILL) == [phrase]


@pytest.mark.parametrize("phrase", ["chill", "deep chill", "deep house chill", "deep chill house"])
def test_the_households_word_still_expands(phrase):
    assert taste.genre_terms(phrase, CHILL) == [phrase, "deep house", "downtempo"]


def test_the_phrase_is_searched_first():
    """Ruling 1a: the caller searches terms[:2]; the phrase is terms[0]."""
    assert taste.genre_terms("chill", CHILL)[:ts.GENRE_SEARCH_TERMS] == ["chill", "deep house"]


def test_a_learned_tag_counts_as_a_longer_genre():
    assert taste.genre_terms("chill out", CHILL) == ["chill out", "deep house", "downtempo"]
    assert taste.genre_terms("chill out", CHILL, vocab={"chill out"}) == ["chill out"]


# ── stations, providers (rulings 2b, 2d, 2f) ────────────────────────────────

def test_household_stations_keep_the_subset_match():
    assert taste.station_matches("japanese city pop", "City Pop Radio")       # pick 11, listened
    assert taste.station_matches("lo fi", "Lo-Fi Chill Radio")                # 2d: intended
    assert taste.station_matches("lofi", "Lo-Fi Chill Radio")
    assert not taste.station_matches("chill hop", "Lo-Fi Chill Radio")


def test_a_results_provider_comes_from_its_mappings():
    assert taste.result_provider({"provider": "ytmusic--kGmHoQDn"}) == "ytmusic"
    assert taste.result_provider({"provider": "library", "provider_mappings": [
        {"provider_domain": "pandora", "provider_instance": "pandora"}]}) == "pandora"
    assert taste.result_provider({"provider": "library"}) == "library"


# ── a named service (scope 5, rulings 2e, 2h) ───────────────────────────────

@pytest.mark.parametrize("qp, said, phrase, want", [
    (None, "Search YouTube Music for some chill hop.", "chill hop", "ytmusic"),
    (None, "Search YouTube music for some lo-fi chill hop and start a radio station based on that.",
     "lo fi chill hop", "ytmusic"),
    (None, "play some jazz on YT Music", "jazz", "ytmusic"),
    (None, "play some jazz from pandora", "jazz", "pandora"),
    (None, "play some chill hop on Spotify", "chill hop", "spotify"),
    (None, "play some jazz from my library", "jazz", "filesystem_local"),
    (None, "play some jazz", "jazz", None),
    (None, None, "jazz", None),
    ("pandora", "Search YouTube Music for some jazz", "jazz", "pandora"),      # the query's own hint wins
    # only the request's segment is read, never the whole transcript (M14)
    (None, "Play some jazz. My kid watches YouTube all day.", "jazz", None),
    (None, "Okay. Play some jazz on YouTube Music. Thanks.", "jazz", "ytmusic"),
])
def test_named_service(qp, said, phrase, want):
    assert taste.named_service(qp, said, phrase) == want


# ── ranking against a seeded taste DB ───────────────────────────────────────

def _db(tmp_path, artists, stations=()):
    """artists: (name, uri, genres, score, station, library)."""
    path = tmp_path / "taste.db"
    con = taste.db(path)
    with con:
        for name, uri, genres, score, station, library in artists:
            con.execute("INSERT INTO artists VALUES (?,?,?,?,?,?,?,?,?)",
                        (music_resolve.fold(name), name, uri, json.dumps(genres), "ma", 0.0, station, library,
                         score))
        for uri, name, plays in stations:
            con.execute("INSERT INTO stations VALUES (?,?,?,?)", (uri, name, "library", plays))
    return con


HOUSE = [
    ("Tosca", "library://artist/1", ["downtempo", "trip hop"], 1.3, 1, 1),           # Tosca Radio exists
    ("Soulfood", "library://artist/2", ["electronica", "downtempo", "chillout"], 1.3, 1, 1),
    ("Sublime", "library://artist/3", ["ska", "pop", "reggae"], 0.3, 0, 1),
    ("Miles Davis", "library://artist/4", ["jazz"], 0.9, 0, 1),
    ("De-Phazz", "library://artist/5", ["acid jazz", "jazz"], 0.92, 0, 1),
    ("Charles Schillings", "library://artist/6", ["electronic", "house"], 0.67, 0, 1),
    ("Larry Heard", "ytmusic--x://artist/7", ["deep house"], 0.5, 0, 0),
]
HOUSE_STATIONS = [("library://radio/1", "Tosca Radio", 0.0), ("library://radio/2", "Soulfood Radio", 0.0),
                  ("library://radio/253", "Anime Pop Radio", 0.0), ("library://radio/265", "City Pop Radio", 0.15),
                  ("library://radio/9", "Deep House Radio", 0.0), ("library://radio/10", "Lo-Fi Chill Radio", 0.0)]


def _ytm(names, prefix="p"):
    return {"playlists": [{"name": n, "uri": f"ytmusic--x://playlist/{prefix}{i}", "provider": "ytmusic--x"}
                          for i, n in enumerate(names)]}


def _plan(con, phrase, results=(), said=None, doc=CHILL, query_provider=None):
    terms = taste.genre_terms(phrase, doc, taste.vocabulary(con, doc)) if phrase else []
    local = taste.local_genre_picks(terms, con, doc)
    remote = taste.provider_genre_picks(terms, list(results), con, doc) if terms else []
    return taste.rank(local + remote, taste.named_service(query_provider, said, phrase))


def test_anime_pop_does_not_pick_a_pop_artist(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "anime pop")
    assert [p.label for p in ranked] == ["Anime Pop Radio"]
    assert ranked[0].provider == "pandora"                      # ruling 2f: household stations are Pandora


def test_chill_hop_with_chill_mapped_picks_no_downtempo_artist(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    names = json.loads((FIXTURES / "result_names.json").read_text())
    for phrase in ("chill hop", "lo fi chill hop"):
        ranked, _ = _plan(con, phrase, [_ytm(names[phrase])])
        assert not [p for p in ranked if p.key.startswith("artist:")], phrase
    ranked, _ = _plan(con, "chill hop", [_ytm(names["chill hop"])])
    assert ranked[0].kind == "playlist" and ranked[0].provider == "ytmusic"
    assert len(ranked) == 10


def test_search_youtube_music_for_some_chill_hop_ranks_a_ytm_playlist_first(tmp_path):
    """With a household station that also carries the phrase, the named
    service still leads, and choose's top three are its own (ruling 1d)."""
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    names = json.loads((FIXTURES / "result_names.json").read_text())
    said = "Search YouTube music for some lo-fi chill hop and start a radio station based on that."
    ranked, lead = _plan(con, "lo fi chill hop", [_ytm(names["lo fi chill hop"])], said=said)
    assert lead == 10 and ranked[0].kind == "playlist" and ranked[0].provider == "ytmusic"
    assert ranked[lead].label == "Lo-Fi Chill Radio"            # the household's, right after
    for seed in range(50):
        first = taste.choose(ranked, rng=random.Random(seed), provider="ytmusic")[0]
        assert first.provider == "ytmusic", seed


def test_choose_keeps_the_named_services_picks_in_its_head(tmp_path):
    seen = {}

    class Head:
        @staticmethod
        def choices(head, weights, k):
            seen["head"] = head
            return [head[-1]]
    picks = [taste.Pick("artist", "library://artist/a", "A", "artist:a", 3.0, "artist", provider="filesystem_local"),
             taste.Pick("playlist", "ytmusic://playlist/1", "P1", "uri:1", 0.25, "playlist", provider="ytmusic",
                        source="search"),
             taste.Pick("playlist", "ytmusic://playlist/2", "P2", "uri:2", 0.2, "playlist", provider="ytmusic",
                        source="search")]
    out = taste.choose(picks, rng=Head, provider="ytmusic")
    assert [p.label for p in seen["head"]] == ["P1", "P2"] and out[0].label == "P2"
    out = taste.choose(picks, rng=Head)              # nothing named: the household's own, when it has any
    assert [p.label for p in seen["head"]] == ["A"] and out[0].label == "A"
    out = taste.choose(picks[1:], rng=Head)                      # nothing of the household's: search results
    assert [p.label for p in seen["head"]] == ["P1", "P2"]


def test_a_search_result_never_plays_first_over_the_households_own(tmp_path):
    """The dev check of M46: "play some anime pop" drew a YouTube Music
    playlist named "anime pop" (0.25) over Anime Pop Radio (1.00)."""
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ytm = _ytm(["anime pop", "Anime Pop", "Anime Pop"])
    terms = taste.genre_terms("anime pop", CHILL)
    picks = taste.local_genre_picks(terms, con, CHILL) + taste.provider_genre_picks(terms, [ytm], con, CHILL)
    for seed in range(50):
        assert taste.choose(picks, rng=random.Random(seed))[0].label == "Anime Pop Radio", seed


def test_play_some_jazz_still_ranks_the_households_artist_first(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "jazz", [_ytm(["Jazz Classics", "Late Night Jazz"])])
    assert ranked[0].kind == "artist" and ranked[0].label == "De-Phazz"
    assert ranked[0].provider == "filesystem_local"
    assert [p.kind for p in ranked[-2:]] == ["playlist", "playlist"]


def test_deep_house_keeps_the_households_deep_house_and_drops_plain_house(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "deep house")
    assert [p.label for p in ranked] == ["Deep House Radio", "Larry Heard"]


def test_deep_house_chill_keeps_the_households_meaning(tmp_path):
    """Ruling 2c: artists matched through the household's own expansion
    keep their place; no service named, so no search result leads."""
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, lead = _plan(con, "deep house chill", [_ytm(["Deep House Chill Mix"])])
    assert lead == 0
    assert ranked[0].label in ("Tosca Radio", "Soulfood Radio") and ranked[-1].kind == "playlist"


def test_japanese_city_pop_reaches_city_pop_radio(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "japanese city pop")
    assert [p.label for p in ranked] == ["City Pop Radio"]           # not Sublime through "pop"


def test_a_station_seeded_artist_plays_its_household_station(tmp_path):
    """Ruling 4b: Tosca (two library tracks, the queue ended) plays Tosca
    Radio. The score and the feedback key stay the artist's."""
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "downtempo")
    tosca = next(p for p in ranked if p.name == "Tosca")
    assert (tosca.kind, tosca.uri, tosca.label, tosca.key) == ("station", "library://radio/1", "Tosca Radio",
                                                               "artist:tosca")
    assert tosca.score == pytest.approx(1.3) and tosca.provider == "pandora"
    assert tosca.play_data() == {"media_id": "library://radio/1", "media_type": "radio", "enqueue": "replace"}


def test_an_artist_with_no_station_plays_as_today(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "jazz")
    md = next(p for p in ranked if p.name == "Miles Davis")
    assert (md.kind, md.media_type, md.uri) == ("artist", "artist", "library://artist/4")


def test_play_some_music_keeps_the_station_seeded_artists(tmp_path):
    """No phrase: the top of the profile, station-seeded artists included
    (they play their stations)."""
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, _ = _plan(con, "")
    assert [p.name for p in ranked[:2]] == ["Tosca", "Soulfood"] and ranked[0].kind == "station"
    assert "Anime Pop Radio" not in [p.label for p in ranked]       # genre stations stay out


def test_a_seed_stays_last_when_pandora_is_named(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    seed = {"radio": [{"name": "Downtempo Radio", "uri": "pandora://radio/seed:GE:1", "item_id": "seed:GE:1",
                       "provider": "pandora"}]}
    ranked, lead = _plan(con, "downtempo", [seed], said="play some downtempo from Pandora")
    assert ranked[-1].source == "seed" and ranked[-1] not in ranked[:lead]
    assert all(p.provider == "pandora" for p in ranked[:lead]) and lead == 2


def test_my_library_puts_library_artists_first(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, lead = _plan(con, "jazz", [_ytm(["Jazz Classics"])], said="play some jazz from my library")
    assert lead == 2 and all(p.kind == "artist" and p.provider == "filesystem_local" for p in ranked[:lead])
    # Unsettled (M46 build report): a station-seeded library artist plays its
    # Pandora station, so it does not lead under "my library".
    ranked, lead = _plan(con, "trip hop", said="play some trip hop from my library")
    assert lead == 0 and ranked[0].label == "Tosca Radio"


def test_a_service_with_nothing_here_is_a_miss(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, lead = _plan(con, "jazz", said="play some jazz on Spotify")
    assert lead == 0 and ranked[0].label == "De-Phazz"


# ── through /music, dry run (scope 7, rulings 1c, 2e, 2j) ───────────────────

@pytest.fixture
def m46_env(music_env, tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    con.close()
    tf = taste.TasteFile(tmp_path / "taste.yaml")
    tf.load()
    tf.path.write_text("genres:\n  chill: [deep house, downtempo]\n")
    names = json.loads((FIXTURES / "result_names.json").read_text())
    music_env.search = {"chill hop": _ytm(names["chill hop"], "ch"),
                        "lo fi chill hop": _ytm(names["lo fi chill hop"], "lf"),
                        "anime pop": {"radio": [{"name": "Anime Pop Radio", "uri": "library://radio/253",
                                                 "item_id": "253", "provider": "library",
                                                 "provider_mappings": [{"provider_domain": "pandora"}]}]}}
    music_env.searched = []

    async def fake_ma(command, _timeout=20, **args):
        music_env.ma_calls.append((command, args))
        if command == "music/search":
            music_env.searched.append(args["search_query"])
            return music_env.search.get(args["search_query"], {})
        return None

    class FirstPick:
        @staticmethod
        def choices(head, weights, k):
            return [head[0]]

    ts._LAST_PICKS.clear()
    with patch.object(taste, "TASTE_DB", tmp_path / "taste.db"), patch.object(taste, "TASTE", tf), \
         patch.object(taste, "RANDOM", FirstPick), patch.object(ts, "ma_command", new=fake_ma), \
         patch.object(ts, "_watch_pick", new=lambda *a: None), \
         patch.object(ts.config_loader.current().music.verify, "timeout_s", 5), \
         patch.object(ts, "MUSIC_DRY_RUN", True):
        yield music_env


def _post(**body):
    return TestClient(ts.app).post("/music", json=body)


def test_dry_run_search_youtube_music_for_some_chill_hop(m46_env):
    r = _post(query="chill hop", kind="genre", said="Search YouTube Music for some chill hop.")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pick"]["kind"] == "playlist" and body["pick"]["provider"] == "ytmusic"
    assert body["pick"]["terms"] == ["chill hop"] and body["pick"]["named"] == "ytmusic"
    assert body["detail"] == ("Dry run: would play Chill hop, for chill hop, on the Kitchen speaker. "
                              "Nothing was sent to the speaker.")
    assert m46_env.searched == ["chill hop", "chill hop"]          # the phrase, playlist + radio
    assert not [c for c in m46_env.calls if c[1] in ("play_media", "shuffle_set")]


def test_dry_run_play_some_anime_pop(m46_env):
    r = _post(query="some anime pop", kind="genre", said="play some anime pop")
    assert r.json()["pick"] == {"label": "Anime Pop Radio", "phrase": "anime pop", "kind": "station",
                                "provider": "pandora", "source": "taste", "terms": ["anime pop"], "named": None}


def test_dry_run_a_named_service_with_nothing_says_so(m46_env):
    r = _post(query="jazz", kind="genre", said="play some jazz on Spotify")
    body = r.json()
    assert body["detail"] == ("Dry run: Nothing on Spotify here; would play De-Phazz, for jazz, on the Kitchen "
                              "speaker. Nothing was sent to the speaker.")
    assert body["pick"]["miss"] == "Spotify"


def test_a_played_miss_is_said(m46_env):
    with patch.object(ts, "MUSIC_DRY_RUN", False):
        r = _post(query="jazz", kind="genre", said="play some jazz on Spotify")
    info = r.json()
    assert info["pick"]["miss"] == "Spotify" and info["pick"]["label"] == "De-Phazz"
    assert ts.voice_sentence(info) == ("Nothing on Spotify here; playing De-Phazz, for jazz, on the Kitchen "
                                       "speaker.")


@pytest.mark.asyncio
async def test_the_orchestrator_says_the_miss():
    import agents
    import tools
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"status": "playing", "player": "the Kitchen speaker",
                              "pick": {"label": "De-Phazz", "phrase": "jazz", "kind": "artist", "miss": "Spotify"}}
    out = await tools._tool_play_music(MagicMock(post=AsyncMock(return_value=resp)), {"query": "jazz"})
    assert agents._terminal_speech(out) == ("Now playing De-Phazz, for jazz, on the Kitchen speaker; "
                                            "nothing on Spotify here.")


def test_the_spans_carry_the_pick(m46_env, ts_traced, monkeypatch):
    """Scope 7: the genre_plan span says the phrase, terms, named service
    and the first pick; the dry_run span carries the pick's provider (1c)."""
    monkeypatch.setattr(ts.telemetry, "RECORD_TEXT", True)
    nq = music_resolve.normalize("chill hop")
    plan = _under_server_span(lambda: ts._genre_plan(nq, True, None, said="Search YouTube Music for some chill hop."))
    first = plan["picks"][0]

    async def dry():
        return ts._dry_run_result("play", "Kitchen", ["media_player.k"], "x",
                                  pick={"kind": first.kind, "provider": first.provider})
    _under_server_span(dry)
    spans = {s.name: dict(s.attributes) for s in ts_traced.get_finished_spans()}
    g = spans["music.genre_plan"]
    assert (g["music.phrase"], g["music.provider_named"], g["music.provider_miss"]) == ("chill hop", "ytmusic", False)
    assert (g["music.first_kind"], g["music.first_provider"], g["music.first_source"]) == \
        ("playlist", "ytmusic", "search")
    assert "chill hop" in g["music.terms"]
    d = spans["music.dry_run"]
    assert (d["music.pick_kind"], d["music.pick_provider"]) == ("playlist", "ytmusic")


def test_the_spans_keep_text_out_with_recording_off(m46_env, ts_traced, monkeypatch):
    monkeypatch.setattr(ts.telemetry, "RECORD_TEXT", False)
    nq = music_resolve.normalize("chill hop")
    _under_server_span(lambda: ts._genre_plan(nq, True, None, said="Search YouTube Music for some chill hop."))
    g = next(dict(s.attributes) for s in ts_traced.get_finished_spans() if s.name == "music.genre_plan")
    assert "music.phrase" not in g and "music.terms" not in g
    assert g["music.provider_named"] == "ytmusic" and g["music.first_kind"] == "playlist"


# ── fix round 1, F1: "radio station" in the phrase, and the miss ────────────
# docs/sprint/M46-criteria.md, "Rulings on the test". The model folded
# "start a radio station based on that" into the query; no YouTube Music
# result name carries "radio station", so the service had no picks and the
# reply said "Nothing on YouTube Music here", which was false.

F1_SAID = "Search YouTube music for some lo-fi chill hop and start a radio station based on that."


@pytest.mark.parametrize("text, phrase", [
    ("lo-fi chill hop radio station", "lo fi chill hop"),
    ("lo fi chill hop radio", "lo fi chill hop"),
    ("some jazz radio", "jazz"),
    ("jazz stations", "jazz"),
    ("some deep house chill music radio", "deep house chill"),
    ("jazz playlist radio", "jazz"),
    # never to an empty phrase, and never to a station word alone
    ("radio", "radio"), ("station", "station"), ("radio station", "radio station"),
    ("some music radio", "music radio"),
    ("music", ""),
])
def test_genre_phrase_strips_a_trailing_radio_station(text, phrase):
    assert taste.genre_phrase(text) == phrase


def test_lo_fi_chill_hop_radio_station_on_youtube_music_ranks_a_ytm_playlist_first(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    names = json.loads((FIXTURES / "result_names.json").read_text())
    phrase = taste.genre_phrase("lo-fi chill hop radio station")
    ranked, lead = _plan(con, phrase, [_ytm(names["lo fi chill hop"])], said=F1_SAID)
    assert lead == 10 and ranked[0].kind == "playlist" and ranked[0].provider == "ytmusic"
    assert taste.term_matches("chill hop", ranked[0].label)


def test_jazz_radio_keeps_the_households_jazz(tmp_path):
    con = _db(tmp_path, HOUSE, HOUSE_STATIONS)
    ranked, lead = _plan(con, taste.genre_phrase("jazz radio"), [_ytm(["Jazz Classics", "Late Night Jazz"])])
    assert lead == 0 and [p.label for p in ranked[:2]] == ["De-Phazz", "Miles Davis"]


def test_provider_results_counts_every_item_of_the_service():
    res = [_ytm(["Coffee Shop Beats", "Rainy Day"]), {"radio": [{"name": "Anime Pop Radio", "uri": "library://radio/253",
           "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]}]}, None]
    assert taste.provider_results(res, "ytmusic") == 2
    assert taste.provider_results(res, "pandora") == 1
    assert taste.provider_results(res, "spotify") == 0


def test_dry_run_the_f1_sentence_plays_youtube_music_without_a_miss(m46_env):
    r = _post(query="lo-fi chill hop radio station", media_type="radio", kind="genre", said=F1_SAID)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pick"]["kind"] == "playlist" and body["pick"]["provider"] == "ytmusic"
    assert body["pick"]["phrase"] == "lo fi chill hop" and "miss" not in body["pick"]
    assert "Nothing on" not in body["detail"]


def test_dry_run_jazz_radio_plays_the_households_jazz(m46_env):
    r = _post(query="jazz radio", kind="genre")
    body = r.json()
    assert (body["pick"]["label"], body["pick"]["phrase"]) == ("De-Phazz", "jazz")


def test_a_service_with_zero_results_is_a_miss(m46_env):
    """YouTube Music named, and its searches came back empty: the miss."""
    r = _post(query="jazz", kind="genre", said="play some jazz on YouTube Music")
    body = r.json()
    assert body["pick"]["miss"] == "YouTube Music"
    assert body["detail"].startswith("Dry run: Nothing on YouTube Music here; would play De-Phazz")


def test_a_service_with_results_that_match_nothing_is_not_a_miss(m46_env):
    """YouTube Music answered, with names that carry no term: not "nothing
    on YouTube Music". The reply names what played, without the miss."""
    m46_env.search["jazz"] = _ytm(["Coffee Shop Beats", "Rainy Day Study"], "j")
    r = _post(query="jazz", kind="genre", said="play some jazz on YouTube Music")
    body = r.json()
    assert body["pick"]["label"] == "De-Phazz" and "miss" not in body["pick"]
    assert body["detail"] == ("Dry run: would play De-Phazz, for jazz, on the Kitchen speaker. "
                              "Nothing was sent to the speaker.")
    with patch.object(ts, "MUSIC_DRY_RUN", False):
        info = _post(query="jazz", kind="genre", said="play some jazz on YouTube Music").json()
    assert "miss" not in info["pick"]
    assert ts.voice_sentence(info) == "De-Phazz, for jazz, on the Kitchen speaker."


def test_the_span_miss_is_the_replys_miss(m46_env, ts_traced, monkeypatch):
    monkeypatch.setattr(ts.telemetry, "RECORD_TEXT", False)
    said = "play some jazz on YouTube Music"
    _under_server_span(lambda: ts._genre_plan(music_resolve.normalize("jazz"), True, None, said=said))
    m46_env.search["jazz"] = _ytm(["Coffee Shop Beats"], "j")
    _under_server_span(lambda: ts._genre_plan(music_resolve.normalize("jazz"), True, None, said=said))
    g = [dict(s.attributes) for s in ts_traced.get_finished_spans() if s.name == "music.genre_plan"]
    assert [(x["music.provider_miss"], x["music.provider_results"]) for x in g] == [(True, 0), (False, 1)]


# ── the bench compares expect.pick (ruling 1c) ──────────────────────────────

def test_bench_compares_expect_pick():
    from tests.test_m42_music_measurement import _dry, ms
    spans = _dry({"music.pick_kind": "playlist", "music.pick_provider": "ytmusic"})
    v = ms.bench_verdict("Search YouTube Music for some chill hop.", spans, {"kind": "playlist", "provider": "ytmusic"})
    assert v["verdict"] == "genre" and v["pick"] == {"kind": "playlist", "provider": "ytmusic"} and v["pick_ok"]
    v = ms.bench_verdict("play some anime pop", _dry({"music.pick_kind": "artist", "music.pick_provider": None}),
                         {"kind": "station", "provider": "pandora"})
    assert v["pick_ok"] is False
    assert "pick_ok" not in ms.bench_verdict("play some jazz", spans)
    s = ms.bench_summary([{"verdict": {"verdict": "genre", "pick_ok": True}},
                          {"verdict": {"verdict": "genre", "pick_ok": False}}, {"verdict": {"verdict": "genre"}}])
    assert s["expect_pick"] == {"ok": 1, "wrong": 1}


# ── the replay (ruling 3) ───────────────────────────────────────────────────
# Every distinct phrase of production's picks and the 13 m45-post genre
# rows, through the genre plan (search stubbed from the recorded results,
# choose's random first replaced by the rank order), against a fixture copy
# of the production taste rows they touch. `before` was recorded from the
# code before M46 on the full production data; `after` is what this code
# must give. A change to either list is a ruling for the coordinator.

def replay(fixture: dict, tmp_path: Path) -> dict:
    path = tmp_path / "replay.db"
    con = taste.db(path)
    with con:
        for a in fixture["artists"]:
            con.execute("INSERT INTO artists VALUES (?,?,?,?,?,?,?,?,?)",
                        tuple(a[k] for k in ("key", "name", "uri", "genres", "genre_source", "history", "station",
                                             "library", "score")))
        for s in fixture["stations"]:
            con.execute("INSERT INTO stations VALUES (?,?,?,?)", (s["uri"], s["name"], s["provider"], s["plays"]))
        for k, d in fixture["feedback"].items():
            con.execute("INSERT INTO feedback VALUES (?,?,?,?)", (k, d, "replay", 0.0))
    con.close()
    doc = taste.validate(fixture["taste_doc"])
    vocab = set(taste.BUILTIN_GENRES) | set(doc["genres"]) | set(fixture["vocabulary"])
    searched, missing = [], []

    async def search(text, types, limit):
        key = f"{text}|{types[0]}"
        searched.append(key)
        if key not in fixture["searches"]:
            missing.append(key)
        return fixture["searches"].get(key) or {}

    class RankOrder:
        @staticmethod
        def choices(head, weights, k):
            return [head[0]]

    out = {}
    stub = types.SimpleNamespace(load=lambda create=True: doc)
    with patch.object(taste, "TASTE_DB", path), patch.object(taste, "TASTE", stub), \
         patch.object(taste, "RANDOM", RankOrder), patch.object(taste, "vocabulary", lambda con, d: vocab), \
         patch.object(ts, "_ma_search", new=search):
        for c in fixture["cases"]:
            nq = music_resolve.normalize(c["phrase"] or "music")
            plan = asyncio.run(ts._genre_plan_inner(nq, True, None, readonly=True, said=c["said"]))
            out[c["id"]] = [[p.kind, p.label, p.provider] for p in (plan["picks"][:3] if plan else [])]
    assert not missing, f"no recorded search for {missing}"
    return out


def test_replay_of_production_phrases(tmp_path):
    fixture = json.loads((FIXTURES / "replay.json").read_text())
    got = replay(fixture, tmp_path)
    phrase = {c["id"]: c["phrase"] for c in fixture["cases"]}
    for cid, after in got.items():
        print(f"\n{cid} [{phrase[cid]!r}]")
        print("  before: " + " | ".join(f"{k} {lbl}" for k, lbl, _ in fixture["before"][cid]))
        print("  after:  " + " | ".join(f"{k} {lbl} ({p})" for k, lbl, p in after))
    assert got == fixture["after"]
