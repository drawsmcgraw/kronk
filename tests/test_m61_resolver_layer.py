"""Work item M61, step 1: the M11 decision path retired; the corpus's
offline music layer is now the resolver layer (tool_service/corpus_check.py).

The corpus rows themselves run in tests/test_voice_corpus.py
(test_corpus_resolver); the /settings check in tests/test_m21s2_corpus.py.
Here: the verdicts the layer gives for each kind of /music answer (no
corpus row reaches the candidate round with today's thresholds), the
request it sends, and that the M11 path is gone. No sockets."""
import importlib

import pytest

from tests import music_snapshot as snapmod
from tool_service import corpus_check as cc

pytestmark = pytest.mark.usefixtures("no_network")

SNAP = snapmod.load()

ROW = {"id": "t", "text": "play the album Blue Lines by Massive Attack", "tags": ["music"],
       "origin": {"area": "Kitchen", "device": "kitchen_pe"},
       "expect": {"tool": "play_music", "kind": "named", "media_type": "album", "name": "Blue Lines",
                  "artist": "Massive Attack", "player": "area:Kitchen"}}
NO_ITEM = {**ROW, "tags": ["music", "no-such-item"], "expect": {**ROW["expect"], "name": "Zorblax", "artist": None}}


def _c(name, artist="Massive Attack", media_type="album", score=0.74):
    return {"name": name, "artist": artist, "media_type": media_type, "uri": f"library://album/{name}",
            "providers": ["library"], "score": score}


def test_a_play_of_the_item_is_played():
    v = cc.judge(ROW, 200, {"status": "dry_run", "resolved": {"name": "Blue Lines (2012 Mix/Master)",
                                                               "artist": "Massive Attack", "media_type": "album"}})
    assert v["result"] == "played" and v["ok"]


@pytest.mark.parametrize("resolved", [
    {"name": "Blue Lines", "artist": "Portishead", "media_type": "album"},       # another artist
    {"name": "Blue Lines", "artist": "Massive Attack", "media_type": "track"},   # another type
    {"name": "Blue Line Swinger", "artist": "Massive Attack", "media_type": "album"},
])
def test_a_play_of_another_item_fails(resolved):
    v = cc.judge(ROW, 200, {"status": "dry_run", "resolved": resolved})
    assert v["result"] == "fail" and not v["ok"] and v["why"] == "want album 'Blue Lines' by Massive Attack"


def test_the_item_among_the_candidates_is_a_candidate():
    offer = [_c("Blue Line Swinger", score=0.74), _c("Blue Lines", score=0.72)]
    v = cc.judge(ROW, 200, {"status": "undecided", "candidates": offer, "not_found": "…"})
    assert v["result"] == "candidate" and v["ok"] and "candidate 2" in v["outcome"]


def test_candidates_without_the_item_fail():
    v = cc.judge(ROW, 200, {"status": "undecided", "candidates": [_c("Protection")], "not_found": "…"})
    assert v["result"] == "fail" and v["why"] == "the expected item is not among the candidates"


def test_not_found_fails_a_real_item_and_passes_a_missing_one():
    answer = {"detail": "I couldn't find an album called Zorblax in Music Assistant."}
    assert cc.judge(ROW, 502, answer)["result"] == "fail"
    assert cc.judge(NO_ITEM, 502, answer)["result"] == "not_found"
    assert cc.judge(NO_ITEM, 200, {"status": "undecided", "candidates": [_c("Zorbla")]})["ok"]
    played = cc.judge(NO_ITEM, 200, {"status": "dry_run", "would_play": {"media_id": "Zorblax", "media_type": "album"}})
    assert played["result"] == "fail" and "literal" in played["outcome"]


def test_a_genre_pick_for_a_named_row_fails():
    v = cc.judge(ROW, 200, {"status": "dry_run", "pick": {"label": "Portishead", "kind": "artist", "phrase": "trip hop"}})
    assert v["result"] == "fail" and v["why"] == "a genre pick, not the named item"


def test_a_station_is_compared_as_radio():
    row = {**ROW, "expect": {**ROW["expect"], "media_type": "radio", "name": "Anime Pop Radio", "artist": None}}
    v = cc.judge(row, 200, {"status": "dry_run", "station": {"name": "Anime Pop Radio", "created": False}})
    assert v["result"] == "played"


def test_the_request_is_the_music_agents_without_the_player():
    body = cc.resolver_args(ROW, SNAP, said="play the album Blue Lines by Massive Attack")
    assert body == {"query": "Blue Lines by Massive Attack", "said": "play the album Blue Lines by Massive Attack",
                    "media_type": "album", "kind": "named", "origin_area": "Kitchen",
                    "origin_device": cc.DEVICE_IDS["kitchen_pe"], "candidates": cc.CANDIDATES}


def test_the_candidate_count_is_the_music_agents():
    import tools
    assert cc.CANDIDATES == tools.MAX_CANDIDATES


def test_only_named_rows_with_an_item_are_in_the_layer():
    assert cc.in_layer(ROW)
    assert not cc.in_layer({**ROW, "expect": {**ROW["expect"], "kind": "genre"}})
    assert not cc.in_layer({**ROW, "expect": {**ROW["expect"], "name": None}})
    assert not cc.in_layer({**ROW, "expect": {**ROW["expect"], "tool": "control_music"}})


# ── the M11 path is gone ─────────────────────────────────────────────────────

@pytest.mark.parametrize("module", ["tool_service.music_decide", "tool_service.music_shadow"])
def test_the_m11_modules_are_gone(module):
    with pytest.raises(ImportError):
        importlib.import_module(module)


def test_main_keeps_no_m11_name():
    import tool_service.main as ts
    for name in ("ReadOnlyMusic", "decide_sentence", "ask_style_or_named", "MusicSayRequest", "_LIVE_SENT",
                 "MUSIC_MODEL_URL", "voice_sentence", "play_music_voice", "music_say"):
        assert not hasattr(ts, name), name
    from tool_service import config_loader
    assert "decision" not in config_loader.Music.model_fields


def test_a_music_yaml_with_the_retired_decision_block_is_refused():
    """The live music.yaml files still carry `decision:` until the deploy
    removes it; the strict loader refuses the file (the coordinator's step)."""
    from tool_service import settings_info
    check = settings_info.validate("music.yaml", "decision:\n  strong_min_score: 0.75\n")
    assert not check["ok"] and any("decision" in e["message"] for e in check["errors"])


def test_a_row_whose_reads_miss_the_snapshot_is_not_judged(tmp_path, monkeypatch):
    """The /settings check: a read the snapshot lacks would leave the verdict
    to a guess, so the row is "not judged" (ok None) and says why; it is
    never "newly failing" (M61 step 1 test ruling S1, M61-step2 scope 9).
    The suite's own run of the corpus still fails on a miss
    (tests/test_voice_corpus.py, test_corpus_resolver)."""
    import asyncio
    from tool_service import config_loader
    monkeypatch.setattr(config_loader, "_current", config_loader._current)   # run_rows sets it (child process)
    row = {**ROW, "id": "miss", "expect": {**ROW["expect"], "name": "Zzqx Never Recorded", "artist": None}}
    out = asyncio.run(cc.run_rows([row], SNAP, config_loader.Music(), {}, tmp_path))
    assert out["miss"]["result"] == "not_judged" and out["miss"]["ok"] is None
    assert "not in the snapshot" in out["miss"]["why"]


@pytest.mark.parametrize("after_ok,after_result,newly", [
    (False, "fail", True), (None, "not_judged", False)])
def test_not_judged_is_never_newly_failing(monkeypatch, after_ok, after_result, newly):
    """settings_corpus.check over a resolver answer (S1): a row that passed
    and now cannot be judged is listed as changed, never newly failing."""
    import asyncio
    import settings_corpus
    rows = settings_corpus.load_rows()
    rid = next(r["id"] for r in rows if "music" in r.get("tags", []))
    ok = {"result": "played", "outcome": "plays album 'X'", "ok": True, "why": ""}
    then = {"result": after_result, "outcome": "unreachable", "ok": after_ok, "why": "w"}

    async def fake_resolver(body):
        return {"baseline": {rid: ok}, "candidate": {rid: then}}
    monkeypatch.setattr(settings_corpus, "_resolver", fake_resolver)
    out = asyncio.run(settings_corpus.check("music.yaml", "x: 1\n"))
    [c] = [c for c in out["changed"] if c["layer"] == "resolver"]
    assert c["id"] == rid and c["newly_fails"] is newly
    assert [x["id"] for x in out["newly_failing"]] == ([rid] if newly else [])
