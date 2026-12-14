"""Work item M61-step2, job 1: the 47 graded plays in the voice corpus and the
bench that grades them (scripts/music_stages.py, accept sets). No sockets."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import music_stages as ms  # noqa: E402

from tool_service import music_resolve  # noqa: E402

CORPUS = REPO / "tests" / "voice_corpus.jsonl"
ROWS = [json.loads(x) for x in CORPUS.read_text().splitlines() if x.strip()]
GRADED = [r for r in ROWS if ms.GRADED_TAG in r["tags"]]


def test_the_47_graded_plays_are_in_the_corpus():
    assert len(GRADED) == 47
    assert [r["ref"]["then"] for r in GRADED].count("R") == 35
    assert sorted(r["ref"]["then"] for r in GRADED if r["ref"]["then"] != "R") == ["N"] + ["W"] * 4 + ["X"] * 7
    with_history = {r["id"][:7] for r in GRADED if r.get("history")}
    assert with_history == {"m61g-07", "m61g-08", "m61g-39", "m61g-40"}
    assert all("needs-context" in r["tags"] for r in GRADED if r.get("history"))


@pytest.mark.parametrize("s", ["The E.VAX & Ratatat", "Hôtel Costes 3 - Etage 3", "What Am I Doing in New Jersey?",
                               "Kruder & Dorfmeister", "  Mr.  Scruff ", "", "Zelda Ocarina of Time: Piano Medley"])
def test_the_bench_folds_as_the_resolver_does(s):
    assert ms.fold(s) == music_resolve.fold(s)


ALBUM = {"name": "Just Like Fire", "artist": "E.VAX and Ratatat", "media_type": "album"}


@pytest.mark.parametrize("played, want", [
    ({"name": "Just Like Fire", "artist": "E.VAX and Ratatat", "media_type": "album"}, "accepted"),
    ({"name": "Just Like Fire", "artist": "Ratatat and E.VAX", "media_type": "album"}, "accepted"),
    ({"name": "Just Like Fire (Deluxe)", "artist": "E.VAX and Ratatat", "media_type": "album"}, "accepted"),
    ({"name": "Just Like Fire", "artist": "E.VAX and Ratatat", "media_type": "track"}, "wrong"),
    ({"name": "Just Like Fire", "artist": "Pink", "media_type": "album"}, "wrong"),
    ({"name": "Just Like Fire", "artist": None, "media_type": "album"}, "wrong"),
    (None, "not_found"),
])
def test_an_item_is_graded_by_name_artist_and_type(played, want):
    assert ms.grade([ALBUM], played) == want


def test_more_credits_on_the_played_item_still_accept():
    item = {"name": "Ulrich Schnauss & Jonas Munk", "artist": "Ulrich Schnauss & Jonas Munk", "media_type": "album"}
    played = {"name": "Ulrich Schnauss & Jonas Munk", "artist": "Ulrich Schnauss and Jonas Munk and Pedigree",
              "media_type": "album"}
    assert ms.grade([item], played) == "accepted"


def test_not_found_in_the_set_accepts_nothing_played():
    assert ms.grade(["not_found"], None) == "accepted"
    assert ms.grade([ALBUM, "not_found"], None) == "accepted"
    assert ms.grade(["not_found"], {"name": "Hipster Holiday Radio", "media_type": "radio"}) == "wrong"


def test_contains_and_artist_only_items():
    nujabes = [{"contains": "nujabes"}, {"name": None, "artist": "Nujabes", "media_type": None}]
    assert ms.grade(nujabes, {"name": "Nujabes Radio", "artist": None, "media_type": "radio"}) == "accepted"
    assert ms.grade(nujabes, {"name": "Nujabes", "artist": None, "media_type": "artist"}) == "accepted"
    assert ms.grade(nujabes, {"name": "Modal Soul", "artist": "Nujabes", "media_type": "album"}) == "accepted"
    assert ms.grade(nujabes, {"name": "Music Detected", "artist": "Deep Forest", "media_type": "track"}) == "wrong"
    acid = [{"contains": "acid jazz"}]
    assert ms.grade(acid, {"name": "Acid Jazz Classics", "artist": None, "media_type": "playlist"}) == "accepted"


def test_the_played_item_comes_from_the_dry_run():
    resolved = {"verdict": "ok", "media_type": "album", "resolved_name": "Pulse", "resolved_artist": "Pink Floyd"}
    assert ms.played_item(resolved, []) == {"name": "Pulse", "artist": "Pink Floyd", "media_type": "album"}
    station = {"verdict": "radio", "media_type": "radio", "station": "Nujabes Radio"}
    assert ms.played_item(station, []) == {"name": "Nujabes Radio", "artist": None, "media_type": "radio"}
    pick = {"verdict": "genre", "media_type": "genre", "pick": {"kind": "playlist", "provider": "ytmusic"}}
    detail = ("Dry run: would play Acid Jazz Classics, for acid jazz, on the Kitchen speaker. "
              "Nothing was sent to the speaker.")
    assert ms.played_item(pick, [detail]) == {"name": "Acid Jazz Classics", "artist": None,
                                              "media_type": "playlist"}
    assert ms.played_item({"verdict": None, "reason": "no music.dry_run span"}, []) is None


def test_endings():
    assert ms.ending([], {"name": "x"}) == "played"
    assert ms.ending([{"name": "tool.play_music"}, {"name": "music.undecided"}], None) == "undecided"
    assert ms.ending([{"name": "tool.play_music"}], None) == "not_found"
    assert ms.ending([], None) == "no_play_call"


def test_the_tag_selects_the_graded_rows_with_their_history():
    rows, skipped = ms.bench_rows(CORPUS, tags=[ms.GRADED_TAG])
    assert len(rows) == 47 and not skipped
    # Other history rows are still skipped, as before.
    rows, skipped = ms.bench_rows(CORPUS)
    assert "inc-1126-play-that-album-pulse" in {s["id"] for s in skipped}
    assert len([r for r in rows if ms.GRADED_TAG in r["tags"]]) == 47


def test_a_history_row_goes_without_a_room():
    row = next(r for r in GRADED if r["id"].startswith("m61g-08"))
    assert ms.bench_text(row, ["Kitchen"]) == "Try that again."
    plain = next(r for r in GRADED if r["id"].startswith("m61g-04"))
    assert ms.bench_text(plain, ["Kitchen"]) == "Play Cracker Radio. in the Kitchen"


def test_the_summary_splits_the_production_outcomes():
    runs = [{"grade": "accepted", "then": "X", "latency_s": 9.0, "candidate_rounds": 1, "ending": "played"},
            {"grade": "not_found", "then": "X", "latency_s": 8.0, "candidate_rounds": 1, "ending": "undecided"},
            {"grade": "accepted", "then": "R", "latency_s": 5.0, "candidate_rounds": 0, "ending": "played"},
            {"grade": None, "then": "R", "latency_s": 90.0}]
    a = ms.accept_summary(runs)
    assert a["then_failures"] == {"rows": 2, "grades": {"accepted": 1, "not_found": 1}}
    assert a["then_right"] == {"rows": 2, "grades": {"accepted": 1, "error": 1}}
    assert a["latency_s_no_candidate_round"]["n"] == 1 and a["latency_s_candidate_round"]["n"] == 2
