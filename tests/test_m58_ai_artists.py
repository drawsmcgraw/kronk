"""Work item M58: the nightly AI-artist review (docs/sprint/M58-criteria.md,
docs/features/ai-artist-review.md).

Offline throughout: no socket is opened (no_network). MusicBrainz is an
httpx.MockTransport, HA's history and SearXNG are stubs, the model is a
scripted stand-in for llm.stream, and the orchestrator reaches tool_service's
app in-process (httpx.ASGITransport).

Covers: the verdict check's four cases and the discard path (criterion 3);
the batch lock class (criterion 7); off chat (criterion 6); the signal test,
the release figures, the store and its skip rules, the history row filter,
the MusicBrainz client (limiter, busy answers, generic client name); picks
(criterion 5); the page and its actions (criterion 4); one trace with a span
per artist, failures named, a restart losing at most one artist (criterion
8); and the zero-call test of "Never sends anything" (criterion 9).
"""
import asyncio
import json
import logging
import re
import sqlite3
import time
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

import agents
import ai_artist_review as rv
import ai_artists_api
import config_loader
import model_lock
import routing
import tools
import tool_service.main as ts
from tool_service import ai_artists as store
from tool_service import taste
from tests.test_error_surfacing import FakeHA, music_env  # noqa: F401  (fixture)
from tests.test_music_taste import genre_env, _seed_db  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
CFG = config_loader.current().tuning.ai_artist_review


# ── criterion 3: the verdict check ────────────────────────────────────────────

SHEET = ('Artist as played: "Velvet Fake"\n'
         'MusicBrainz: no artist named exactly "Velvet Fake" (3 search results, none an exact name or alias match).\n'
         'Absent: no MusicBrainz entry.\n'
         'Web search for "Velvet Fake" AI generated music: 2 results (1 name the artist and AI generation).\n'
         '- [Velvet Fake is an AI band](https://news.example.org/velvet-fake-ai) [names AI generation]\n'
         '  The band released 4 albums between 2025-06-01 (June 2025) and 2025-07-20 (July 2025).\n')


def _v(verdict="likely_ai", reasons=None, sources=None):
    return {"verdict": verdict,
            "reasons": reasons if reasons is not None else ["A report says Velvet Fake is an AI band.",
                                                            "4 albums between June 2025 and July 2025."],
            "sources": sources if sources is not None else ["https://news.example.org/velvet-fake-ai"]}


def test_a_verdict_quoting_the_sheet_passes():
    assert rv.check_verdict(_v(), SHEET, []) == (True, None)
    # A date as written on the sheet, split into its parts, passes too.
    assert rv.check_verdict(_v(reasons=["First album 2025-06-01."]), SHEET, [])[0]


def test_an_invented_number_is_discarded():
    ok, bad = rv.check_verdict(_v(reasons=["37 albums in 60 days."]), SHEET, [])
    assert not ok and bad == "number not seen: 37"


def test_an_invented_url_is_discarded_in_sources_and_in_reasons():
    ok, bad = rv.check_verdict(_v(sources=["https://news.example.org/made-up"]), SHEET, [])
    assert not ok and bad == "source not seen: https://news.example.org/made-up"
    ok, bad = rv.check_verdict(_v(reasons=["See https://elsewhere.example.com/x."]), SHEET, [])
    assert not ok and bad == "URL not seen: https://elsewhere.example.com/x"


def test_a_number_word_is_read_as_its_digits():
    assert rv.check_verdict(_v(reasons=["Four albums in a few weeks."]), SHEET, [])[0]
    ok, bad = rv.check_verdict(_v(reasons=["Nineteen albums in a few weeks."]), SHEET, [])
    assert not ok and bad == "number not seen: 19"


def test_a_tool_result_counts_as_seen():
    reason = ["The page lists 12 tracks."]
    assert not rv.check_verdict(_v(reasons=reason), SHEET, [])[0]
    assert rv.check_verdict(_v(reasons=reason), SHEET, ["[Page content]\n12 tracks"])[0]


NO_EVIDENCE_TOKEN = "likely_ai with no positive evidence (no AI-naming source, AI tag or burst figure)"


def _task(sheet, signals):
    return rv.TASK_TEXT.format(sheet=sheet, signals="; ".join(signals))


def test_likely_ai_needs_positive_evidence():
    """Fix round 1 (finding 1): an AI-marked search result, a URL from the
    agent's own tool results, a MusicBrainz AI tag, or the burst figure."""
    task = _task(SHEET, ["no MusicBrainz entry", "web: 1 search result name the artist and AI generation"])
    ok, bad = rv.check_verdict(_v(reasons=["It sounds generated."], sources=[]), task, [])
    assert not ok and bad == NO_EVIDENCE_TOKEN
    assert rv.check_verdict(_v(), task, [])[0]                                     # the marked result
    page = "[Page content]\nSee https://tracker.example.net/velvet-fake for the report."
    assert rv.check_verdict(_v(reasons=["A tracker lists it."], sources=["https://tracker.example.net/velvet-fake"]),
                            task, [page])[0]                                       # a tool result's URL
    burst = _task(SHEET, ["burst: 4 albums or EPs in 60 days"])
    assert rv.check_verdict(_v(reasons=["4 albums in a few weeks."], sources=[]), burst, [])[0]
    assert not rv.check_verdict(_v(reasons=["2025 debut."], sources=[]), burst, [])[0]   # a figure, not the burst
    tagged = _task(SHEET, ["MusicBrainz tag: ai"])
    assert rv.check_verdict(_v(reasons=["Tagged on MusicBrainz."], sources=[]), tagged, [])[0]
    # human and unsure need none of it
    assert rv.check_verdict(_v("human", ["A long career."], []), task, [])[0]
    assert rv.check_verdict(_v("unsure", ["No MusicBrainz entry."], []), task, [])[0]


# The dev night's three shapes (M58-e2e.md finding 1), as unit cases.
ABSENT_SHEET = ('Artist as played: "Brought To You"\n'
                'MusicBrainz: no artist named exactly "Brought To You" (1 search results, none an exact name '
                'or alias match).\n'
                'Absent: no MusicBrainz entry.\n'
                'Web search for "Brought To You" AI generated music: 1 results (0 name the artist and AI '
                'generation).\n'
                '- [AI Blues Fusion playlist](https://music.example.com/ai-blues-fusion)\n')
ABSENT_TASK = _task(ABSENT_SHEET, ["no MusicBrainz entry"])


def test_the_night_prose_sources_are_refused_and_handed_back():
    for prose in (["no MusicBrainz entry", "Signals code found: no MusicBrainz entry."],
                  ["[AI Blues Fusion playlist](https://music.example.com/ai-blues-fusion)"],
                  ['Fact sheet, gathered by code: MusicBrainz: no artist named exactly "Brought To You"']):
        verdict = {"verdict": "likely_ai", "reasons": ["No MusicBrainz entry."], "sources": prose}
        ok, bad = rv.check_verdict(verdict, ABSENT_TASK, [])
        assert not ok and bad == f"source is not a URL: {prose[0]}", bad
        out = asyncio.run(tools.execute("record_verdict", verdict))
        assert out.failed and out.continue_turn and "every source must be one http(s) URL" in out.text
    # an unsure or human verdict with a prose source is refused the same way
    out = asyncio.run(tools.execute("record_verdict", {"verdict": "unsure", "reasons": ["No entry."],
                                                       "sources": ["MusicBrainz"]}))
    assert out.failed and out.continue_turn


def test_likely_ai_on_an_absence_alone_is_discarded():
    verdict = {"verdict": "likely_ai", "reasons": ["No MusicBrainz entry."], "sources": []}
    assert rv.check_verdict(verdict, ABSENT_TASK, []) == (False, NO_EVIDENCE_TOKEN)
    # a sheet URL that is not marked as naming AI is not positive evidence either
    verdict["sources"] = ["https://music.example.com/ai-blues-fusion"]
    assert rv.check_verdict(verdict, ABSENT_TASK, []) == (False, NO_EVIDENCE_TOKEN)
    assert rv.evidence_problem(verdict, ABSENT_TASK, []).startswith("a likely_ai verdict needs positive evidence")
    assert rv.evidence_problem({**verdict, "verdict": "unsure"}, ABSENT_TASK, []) is None


def test_a_www_variant_of_a_sheet_url_passes():
    """The Beatles' discard: the model wrote www. before a sheet URL."""
    sheet = ("MusicBrainz: 1 exact match for the name; facts below are for MBID b10bbbfc-cf9e-42e0-be17-"
             "e2c3e1d2600d (Group, GB), https://musicbrainz.org/artist/b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d\n")
    for cited in ("https://www.musicbrainz.org/artist/b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d",
                  "http://musicbrainz.org/artist/b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d/"):
        v = {"verdict": "human", "reasons": ["A long career."], "sources": [cited]}
        assert rv.check_verdict(v, sheet, []) == (True, None), cited
    # and a marked result cited with www. still counts as positive evidence
    assert rv.check_verdict(_v(sources=["https://www.news.example.org/velvet-fake-ai/"]), SHEET, []) == (True, None)
    v = {"verdict": "human", "reasons": ["A long career."], "sources": ["https://www.musicbrainz.org/artist/other"]}
    assert rv.check_verdict(v, sheet, [])[1] == "source not seen: https://www.musicbrainz.org/artist/other"


# ── criterion 7: the batch lock ───────────────────────────────────────────────

def test_a_later_household_request_overtakes_a_waiting_batch_generation():
    async def go():
        lock = model_lock.PriorityLock("s", max_overtakes=lambda: 3)
        order = []
        await lock.acquire(model_lock.DISPLAY)               # a generation in progress

        async def waiter(cls, tag):
            await lock.acquire(cls)
            order.append(tag)
            lock.release()
        b = asyncio.create_task(waiter(model_lock.BATCH, "batch"))
        await asyncio.sleep(0)
        d = asyncio.create_task(waiter(model_lock.DISPLAY, "display"))
        await asyncio.sleep(0)
        v = asyncio.create_task(waiter(model_lock.VOICE, "voice"))
        await asyncio.sleep(0)
        assert lock.waiting() == ["batch", "display", "voice"]
        lock.release()
        await asyncio.gather(b, d, v)
        return order
    assert asyncio.run(go()) == ["voice", "display", "batch"]


def test_the_batch_flag_sets_the_class_and_stays_in_its_task():
    async def go():
        async def batch_task():
            model_lock.batch.set(True)
            return model_lock.priority()
        got = await asyncio.create_task(batch_task())
        return got, model_lock.priority()
    assert asyncio.run(go()) == ("batch", "display")


# ── criterion 6: off chat ─────────────────────────────────────────────────────

def test_the_coordinator_has_no_ask_artist_check_and_no_rule_routes_to_it():
    assert "artist_check" in agents.AGENTS
    names = [d["function"]["name"] for d in agents.COORDINATOR.tool_defs()]
    assert "ask_artist_check" not in names and "ask_artist_check" not in agents.COORDINATOR.tool_names
    assert all(r["route"] != "artist_check" for r in routing.rules_table())


def test_nginx_answers_404_for_internal_on_both_instances():
    conf = (REPO / "nginx" / "nginx.conf").read_text()
    assert "location ^~ /internal/     { return 404; }" in conf
    assert "location ^~ /dev/internal/ { return 404; }" in conf


def test_the_orchestrator_refuses_a_proxied_run_request():
    import orchestrator.main as orch
    r = TestClient(orch.app).post("/internal/ai_artists/run", headers={"X-Real-IP": "192.0.2.9"})
    assert r.status_code == 403


def test_the_agent_is_batch_shaped():
    a = agents.AGENTS["artist_check"]
    assert a.tool_names == ["musicbrainz_lookup", "web_search", "fetch_url", "record_verdict"]
    assert a.terminal_tools == frozenset({"record_verdict"}) and a.tools_required and a.no_answer
    assert a.max_rounds == 4 == config_loader.current().tuning.agent_loop.max_rounds.for_agent("artist_check")


def test_the_prompt_is_the_shipped_file():
    import prompt_defaults
    shipped = config_loader.load(REPO / "config")
    assert shipped.prompts["artist_check"] == prompt_defaults.PROMPTS["artist_check"]
    assert (REPO / "config/prompts/artist_check.md").read_text() == prompt_defaults.file_text("artist_check")


def test_record_verdict_refuses_a_malformed_call_and_hands_it_back():
    out = asyncio.run(tools.execute("record_verdict", {"verdict": "ai", "reasons": "x", "sources": []}))
    assert out.failed and out.continue_turn and "verdict must be one of" in out.text
    out = asyncio.run(tools.execute("record_verdict", {"verdict": "human", "reasons": ["Long career."],
                                                       "sources": []}))
    assert not out.failed and out.text == "Verdict recorded: human"


# ── the signal test and the figures ───────────────────────────────────────────

def _mbfacts(burst=1, first_months=120):
    return {"musicbrainz": {"stats": {"burst": burst, "window_days": 60, "first_months": first_months}},
            "web": {"results": []}}


def test_signals():
    assert rv.signals(_mbfacts(), CFG) == []
    assert rv.signals(_mbfacts(burst=CFG.burst_releases), CFG) == [
        f"burst: {CFG.burst_releases} albums or EPs in 60 days"]
    assert rv.signals(_mbfacts(first_months=CFG.new_artist_months - 1), CFG) == [
        f"new: first album or EP {CFG.new_artist_months - 1} months ago"]
    assert rv.signals({"musicbrainz": None, "web": {"results": [{"ai": True}]}}, CFG) == [
        "no MusicBrainz entry", "web: 1 search result name the artist and AI generation"]


def test_a_musicbrainz_ai_tag_is_a_signal():
    """Coordinator's ruling after the build: the tag "ai" or "ai-generated"
    (exact names, case-folded) on the matched artist sends it to the agent,
    even when it is not among the sheet's top tags."""
    fake = FakeMB({"Tagged Act": ("m-9", ["2001-05-01"], ["Warp"])})
    many = [{"name": f"genre {i}", "count": 50 - i} for i in range(10)]
    fake.tags = {"m-9": many + [{"name": "AI-Generated", "count": 1}, {"name": "ai music", "count": 1}]}
    f = asyncio.run(store.gather_facts("Tagged Act", _mb(fake), None, date(2026, 12, 13), search=False))
    mb = f["musicbrainz"]
    assert mb["ai_tags"] == ["AI-Generated"] and "AI-Generated" in mb["tags"]     # "ai music" is not an exact name
    assert "AI-Generated" in f["sheet"]
    assert rv.signals(f, CFG) == ["MusicBrainz tag: AI-Generated"]
    assert rv.signals(_mbfacts(), CFG) == []


def test_release_stats_window_recent_and_first():
    groups = [{"first-release-date": d} for d in
              ("2026-10-01", "2026-10-20", "2026-11-15", "2026-11-29", "2026-12-05", "2019", "")]
    s = store.release_stats(groups, date(2026, 12, 13))
    assert s["total"] == 7 and s["recent"] == 5 and s["first"] == "2019"
    # 60-day windows: 10-01..11-29 holds 4; 10-20..12-05 holds 4 (12-18 not inside).
    assert s["burst"] == 4 and s["burst_from"] == "2026-10-01"
    assert s["first_months"] == 95


def test_only_albums_and_eps_count():
    assert store.kept_release_group({"primary-type": "Album", "secondary-types": []})
    assert store.kept_release_group({"primary-type": "EP"})
    assert not store.kept_release_group({"primary-type": "Single"})
    assert not store.kept_release_group({"primary-type": "Album", "secondary-types": ["Compilation"]})
    assert not store.kept_release_group({"primary-type": "Album", "secondary-types": ["Live"]})


def test_a_snippet_must_call_the_artist_ai():
    hit = "Velvet Fake is an AI band whose songs were made with Suno."
    assert store.AI_WORDS.search(hit) and store.names_artist(hit, "Velvet Fake")
    # the trackers' and Spotify's own wording (calibration: 19s Soulers)
    # (fix round 1: the SlopTracker case carries its real snippet's first sentence; its title-case
    # title alone, "Does 19s Soulers Use AI-Generated Music?", no longer names the act, below)
    for also in ("Does 19s Soulers Use AI-Generated Music? 19s Soulers is listed on SlopTracker. In our "
                 "assessment, music released under this name is made fully or partially with generative AI.",
                 "Spotify labels 19s Soulers an AI Persona."):
        assert store.AI_WORDS.search(also) and store.names_artist(also, "19s Soulers"), also
    assert not store.names_artist("Does 19s Soulers Use AI-Generated Music?", "19s Soulers")
    # a song title that starts with the artist's name is not the artist (fix round 1, finding 2:
    # the dev night's Bitter:Sweet hits were AI covers of "Bitter Sweet Symphony")
    for title in ("Bitter Sweet Symphony - But the lyrics are AI generated ...",
                  "“Bitter Sweet Symphony” by The Verve, reimagined as an unofficial AI-generated walk"):
        assert not store.names_artist(title, "Bitter:Sweet"), title
    for named in ("Bitter Sweet is an AI band", "Bitter Sweet: the AI band", "An AI act called Bitter Sweet.",
                  "BITTER SWEET - AI artist"):
        assert store.names_artist(named, "Bitter:Sweet"), named
    # the calibration AI acts' night snippets still name them (a title-case title alone does not)
    for text, name in (("The Velvet Sundown: The AI Band Controversy Explained", "The Velvet Sundown"),
                       ("Breaking Rust is an AI-generated country music project", "Breaking Rust"),
                       ("Xania Monet — an AI-powered R&B singer has cracked billboard", "Xania Monet"),
                       ("Earlier this week, MBW reported on Aventhis, the outlaw-country “artist”", "Aventhis"),
                       ("Tag: The Devil Inside - Music Business Worldwide", "The Devil Inside"),
                       ("Spotify shows a “Likely AI Persona” badge on Cain Walker’s profile", "Cain Walker"),
                       ("Blank & Jones are an AI act", "Blank & Jones")):
        assert store.names_artist(text, name), text
    assert not store.names_artist("Is Cain Walker Real or AI?", "Cain Walker")
    assert not store.names_artist("Breaking Rusty nails", "Breaking Rust")             # whole words only
    # fans' AI work near a real act is not a report about the act
    for miss in ("AI-generated music video for Awake by Tycho", "Sunny D - Tycho Inspired AI Music Mix"):
        assert not store.AI_WORDS.search(miss), miss


def test_split_parts_only_for_joined_names():
    assert store.split_parts("Kruder & Dorfmeister") == ["Kruder", "Dorfmeister"]
    assert store.split_parts("A, B feat. C") == ["A", "B", "C"]
    assert store.split_parts("Lil Nas X") == [] and store.split_parts("Bonobo") == []


# ── the store ─────────────────────────────────────────────────────────────────

@pytest.fixture
def db(tmp_path, monkeypatch):
    p = tmp_path / "ai_artists.db"
    monkeypatch.setattr(store, "AI_ARTISTS_DB", p)
    return p


def test_history_rows_from_music_assistant_only():
    hist = [[{"attributes": {"app_id": "music_assistant", "media_artist": "Bonobo"}},
             {"attributes": {"app_id": "music_assistant", "media_artist": "bonobo"}},
             {"attributes": {"app_id": "crunchyroll", "media_artist": "Some Anime"}},
             {"attributes": {"app_id": "music_assistant", "media_artist": "Various Artists"}},
             {"attributes": {"app_id": "music_assistant"}}]]
    assert store.played_artists(hist) == ["Bonobo"]


def test_first_run_reads_ten_days_then_from_the_last_read(db):
    con = store.db()
    now = 1_000_000_000.0
    start, end, first = store.history_window(con, now)
    assert first and start == now - 10 * 86400 and end == now
    rid = store.run_start(con, now)
    store.run_update(con, rid, {}, history=(start, now))
    # a night later: from the last read's end, at least 24 hours back
    start, _, first = store.history_window(con, now + 86400)
    assert not first and start == now
    start, _, _ = store.history_window(con, now + 3600)
    assert start == now + 3600 - 86400


def test_skip_rules_and_queue(db):
    con = store.db()
    now = time.time()
    store.write_verdict(con, "Reviewed Lately", "no_signal", [], [], {}, [], 90, now)
    store.write_verdict(con, "Old Review", "human", [], [], {}, [], 90, now - 100 * 86400)
    store.write_verdict(con, "Was Flagged", "likely_ai", [], [], {}, [], 90, now)
    store.decide(con, "was flagged", "dismiss", now)
    counts = store.enqueue(con, ["Loved One", "Reviewed Lately", "Old Review", "Was Flagged", "New Act"],
                           now, loved=["Loved One"])
    assert counts == {"skipped": {"loved": 1, "decided": 1, "reviewed": 1}, "newly_queued": 2}
    assert [q["name"] for q in store.queue_list(con, now, [])] == ["New Act", "Old Review"]
    # fewest attempts first
    store.note_attempt(con, "New Act", "discarded: number not seen: 9", now)
    assert [q["name"] for q in store.queue_list(con, now, [])] == ["Old Review", "New Act"]
    # loved since it was queued: it leaves the queue
    assert [q["name"] for q in store.queue_list(con, now, ["New Act"])] == ["Old Review"]


def test_unsure_comes_back_sooner(db):
    con = store.db()
    now = time.time()
    store.write_verdict(con, "Maybe", "unsure", [], [], {}, [], CFG.unsure_review_days, now)
    after = con.execute("SELECT review_after FROM verdicts").fetchone()[0]
    assert round((after - now) / 86400) == 30


def test_block_dismiss_unblock_and_loved_mark(db):
    con = store.db()
    now = time.time()
    for n in ("Fake One", "Fake Two"):
        store.write_verdict(con, n, "likely_ai", ["4 albums in 60 days."], [], {}, [], 90, now)
    d = store.page_data(con, loved=[])
    assert sorted(a["name"] for a in d["review"]) == ["Fake One", "Fake Two"]
    store.decide(con, "fake one", "block", now)
    store.decide(con, "fake two", "dismiss", now)
    d = store.page_data(con, loved=["Fake One"])
    assert d["review"] == [] and [a["name"] for a in d["blocked"]] == ["Fake One"]
    assert d["blocked"][0]["loved"] is True and d["dismissed"] == 1
    assert store.blocked_keys() == {"fake one"}
    # Unblock: to dismissed (A6)
    assert store.decide(con, "fake one", "unblock", now)["decision"] == "dismissed"
    assert store.blocked_keys() == set()
    with pytest.raises(ValueError):
        store.decide(con, "fake one", "unblock", now)
    with pytest.raises(LookupError):
        store.decide(con, "nobody", "block", now)


def test_a_restart_marks_the_run_interrupted(db):
    con = store.db()
    r1 = store.run_start(con, 1.0)
    store.run_start(con, 2.0)
    assert con.execute("SELECT status FROM runs WHERE id = ?", (r1,)).fetchone()[0] == "interrupted"


def test_a_missing_store_blocks_nothing(tmp_path):
    assert store.blocked_keys(tmp_path / "none.db") == set()
    assert not (tmp_path / "none.db").exists()


# ── MusicBrainz ───────────────────────────────────────────────────────────────

class FakeMB:
    """MusicBrainz's ws/2 for a few artists, as an httpx.MockTransport."""

    def __init__(self, artists: dict, busy: int = 0):
        self.artists = artists                 # name -> (mbid, release dates, labels)
        self.busy = busy
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.busy:
            self.busy -= 1
            return httpx.Response(503, headers={"retry-after": "1"}, json={"error": "busy"})
        path, q = request.url.path, request.url.params
        if path.endswith("/artist"):
            name = re.search(r'artist:"(.*)"', q["query"]).group(1)
            hits = [{"id": v[0], "name": n, "score": 100} for n, v in self.artists.items()
                    if n.lower() == name.lower()]
            return httpx.Response(200, json={"count": len(hits) + 2, "artists": hits})
        if "/artist/" in path:
            mbid = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"id": mbid, "type": "Group", "relations": [
                {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}}],
                "tags": getattr(self, "tags", {}).get(mbid, [])})
        mbid = q["artist"]
        dates, labels = next((v[1], v[2]) for v in self.artists.values() if v[0] == mbid)
        if path.endswith("/release-group"):
            return httpx.Response(200, json={"release-group-count": len(dates), "release-groups": [
                {"title": f"Record {i}", "primary-type": "Album", "secondary-types": [], "first-release-date": d}
                for i, d in enumerate(dates)]})
        return httpx.Response(200, json={"releases": [{"label-info": [{"label": {"id": "L1", "name": l}}]}
                                                      for l in labels]})


def _mb(fake, sleeps=None):
    async def sleep(s):
        if sleeps is not None:
            sleeps.append(s)
    return store.MusicBrainz(base="https://mb.test/ws/2", transport=httpx.MockTransport(fake), sleep=sleep)


def test_the_client_name_is_generic_and_the_limit_is_kept():
    fake = FakeMB({"Real Band": ("m-1", ["2001-05-01"], ["Warp"])})
    sleeps = []
    mb = _mb(fake, sleeps)
    asyncio.run(store.gather_facts("Real Band", mb=mb, search=False, today=date(2026, 12, 13)))
    ua = {r.headers["user-agent"] for r in fake.requests}
    assert ua == {"kronk-music-check/1.0"}
    assert not any(c in u for u in ua for c in ("@", "http", "Drew", "drew"))
    assert len(fake.requests) == 4 and len(sleeps) >= 3          # search, artist, release groups, releases
    assert all(0 < s <= store.MB_SPACING_S for s in sleeps)


def test_a_busy_answer_is_waited_out_and_four_in_a_row_fail_by_name():
    fake = FakeMB({"Real Band": ("m-1", ["2001-05-01"], ["Warp"])}, busy=1)
    f = asyncio.run(store.gather_facts("Real Band", mb=_mb(fake), search=False, today=date(2026, 12, 13)))
    assert f.get("mb_error") is None and f["mb_busy"] == 1 and f["musicbrainz"]["labels"] == ["Warp"]
    fake = FakeMB({}, busy=10)
    f = asyncio.run(store.gather_facts("Real Band", mb=_mb(fake), search=False))
    assert f["mb_error"] == "MusicBrainz busy (HTTP 503) 4 times in a row"


def test_no_entry_and_a_joined_name():
    fake = FakeMB({"Kruder": ("m-k", ["1999-01-01"], ["G-Stone"])})
    f = asyncio.run(store.gather_facts("Velvet Fake", mb=_mb(fake), search=False))
    assert f["musicbrainz"] is None and f["absences"] == ["no MusicBrainz entry"]
    assert "no artist named exactly" in f["sheet"]
    f = asyncio.run(store.gather_facts("Kruder & Dorfmeister", mb=_mb(fake), search=False))
    assert f["split"] == ["Kruder", "Dorfmeister"]


def test_the_sheet_writes_dates_both_ways_and_counts_namesakes():
    fake = FakeMB({"Prolific": ("m-p", ["2026-10-01", "2026-10-15", "2026-11-01", "2026-11-20"], [])})
    f = asyncio.run(store.gather_facts("Prolific", mb=_mb(fake), search=False, today=date(2026, 12, 13)))
    sheet = f["sheet"]
    assert "2026-10-01 (October 2026)" in sheet and "Most released in any 60 days: 4" in sheet
    assert "1 exact match for the name" in sheet and "MBID m-p" in sheet
    assert "no label on any MusicBrainz release" in sheet


# ── criterion 5: picks ────────────────────────────────────────────────────────

def test_a_blocked_artist_and_its_radio_are_never_picked_loved_or_not(tmp_path):
    dbp = tmp_path / "t.db"
    _seed_db(dbp, [("Velvet Fake", "library://artist/vf", ["deep house"], 9.0),
                   ("Parov Stelar", "library://artist/ps", ["deep house"], 3.0)],
             [("library://radio/vf", "Velvet Fake Radio", 5.0), ("library://radio/dh", "Deep House Radio", 0.2)])
    con = taste.db(dbp)
    con.execute("UPDATE artists SET station = 1 WHERE name = 'Velvet Fake'")
    doc = {"love": ["Velvet Fake"], "never": [], "blocked": {"velvet fake"}}
    for terms in (["deep house"], []):
        labels = [p.label for p in taste.local_genre_picks(terms, con, doc)]
        assert labels and not any("Velvet Fake" in l for l in labels), labels
    unblocked = [p.label for p in taste.local_genre_picks(["deep house"], con, {**doc, "blocked": set()})]
    assert "Velvet Fake Radio" in unblocked
    # a station named for it found by search is left out too (A7)
    res = [{"radio": [{"uri": "pandora://radio/1", "name": "Velvet Fake Radio", "item_id": "1"},
                      {"uri": "pandora://radio/2", "name": "Deep House Radio", "item_id": "2"}]}]
    names = [p.label for p in taste.provider_genre_picks(["deep house", "velvet fake"], res, con, doc)]
    assert names == ["Deep House Radio"]
    con.close()


def test_a_blocked_artist_is_not_picked_but_asking_by_name_still_plays(genre_env, db, monkeypatch):
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", True)
    con = store.db()
    store.write_verdict(con, "Parov Stelar", "likely_ai", ["x"], [], {}, [], 90, time.time())
    store.decide(con, "parov stelar", "block", time.time())
    taste.TASTE.update("love", "Parov Stelar")
    r = TestClient(ts.app).post("/music", json={"query": "some deep house", "kind": "genre"})
    assert r.status_code == 200, r.text
    assert r.json()["pick"]["label"] != "Parov Stelar"
    r = TestClient(ts.app).post("/music", json={"query": "Parov Stelar", "media_type": "artist"})
    assert r.status_code == 200, r.text
    assert r.json()["dry_run"] and r.json()["would_play"]["media_id"] == "Parov Stelar"
    assert genre_env.calls == []


# ── the run, the page, telemetry and criterion 9 (never sends) ────────────────

class Model:
    """agents.llm.stream stand-in: one scripted round per call."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.calls = 0

    def __call__(self, messages, model, tools_arg=None, **kw):
        self.calls += 1
        calls = self.rounds.pop(0) if self.rounds else []

        async def gen():
            if calls:
                yield {"tool_calls": calls}
            else:
                yield {"token": "no call"}
            yield {"timings": {"prompt_n": 10, "cache_n": 0, "predicted_n": 5}}
        return gen()


def _verdict_call(args, cid="c1"):
    return [{"id": cid, "function": {"name": "record_verdict", "arguments": args}}]


GOOD = {"verdict": "likely_ai", "reasons": ["A report: Velvet Fake is an AI band."],
        "sources": ["https://news.example.org/velvet-fake-ai"]}


@pytest.fixture
def house(db, monkeypatch):
    """tool_service in-process with HA, MusicBrainz and SearXNG stubbed, and
    ma_command and ha_call_service recording every call (they must stay empty)."""
    sent = SimpleNamespace(ma=[], ha=[], history=None)
    sent.history = [[{"attributes": {"app_id": "music_assistant", "media_artist": n}}
                     for n in ("Velvet Fake", "Real Band", "Loved Act")]]

    async def ma(command, *a, **kw):
        sent.ma.append(command)

    async def ha(*a, **kw):
        sent.ha.append(a)

    async def players(client, headers, origin_device=None):
        return [{"entity_id": "media_player.kitchen_ma"}], None, []

    async def history(client, url, headers, entities, start, end):
        return sent.history

    async def web(client, name):
        r = [{"title": "Velvet Fake is an AI band", "url": "https://news.example.org/velvet-fake-ai",
              "snippet": "Velvet Fake is an AI band.", "ai": name == "Velvet Fake"}]
        return {"query": f'"{name}" AI generated music', "results": r, "unresponsive": []}

    fake_mb = FakeMB({"Real Band": ("m-1", ["2001-05-01", "2003-02-01"], ["Warp"])})
    monkeypatch.setattr(ts, "ma_command", ma)
    monkeypatch.setattr(ts, "ha_call_service", ha)
    monkeypatch.setattr(ts, "HA_TOKEN", "t")
    monkeypatch.setattr(ts, "_fetch_players", players)
    monkeypatch.setattr(store, "read_history", history)
    monkeypatch.setattr(store, "web_search", web)
    monkeypatch.setattr(store, "MB", _mb(fake_mb))
    tf = taste.TasteFile(db.parent / "taste.yaml")
    tf.load()
    tf.update("love", "Loved Act")
    monkeypatch.setattr(taste, "TASTE", tf)
    monkeypatch.setattr(rv, "TRANSPORT", httpx.ASGITransport(app=ts.app))
    monkeypatch.setattr(rv.Pacer, "wait", lambda self: asyncio.sleep(0))
    return sent


def _night(model, **kw):
    async def go():
        with patch("agents.llm.stream", new=model), patch("agents.metrics.record"):
            return await rv.run_night(**kw)
    return asyncio.run(go())


def test_a_night_reviews_flags_and_sends_nothing(house):
    model = Model(_verdict_call(GOOD))
    st = _night(model)
    assert model.calls == 1                         # only the artist with a signal reached the model
    assert st["read"] == 3 and st["skipped"] == {"loved": 1, "decided": 0, "reviewed": 0}
    assert (st["started"], st["no_signal"], st["agent"], st["likely_ai"], st["errors"], st["left"]) == \
        (2, 1, 1, 1, 0, 0)
    assert "Looked at 2: 1 with no signal, 1 reviewed by the agent (1 likely AI" in st["line"]
    con = store.db()
    assert {r[0]: r[1] for r in con.execute("SELECT name, verdict FROM verdicts")} == \
        {"Velvet Fake": "likely_ai", "Real Band": "no_signal"}
    # the page and every action
    import orchestrator.main as orch
    c = TestClient(orch.app)
    d = c.get("/api/ai_artists").json()
    assert [a["name"] for a in d["review"]] == ["Velvet Fake"] and d["review"][0]["sources"] == GOOD["sources"]
    assert d["last_run"]["status"] == "done" and d["last_run"]["stats"]["line"] == st["line"]
    for action in ("block", "unblock"):
        assert c.post(f"/api/ai_artists/{action}", json={"key": "velvet fake"}).status_code == 200
    assert c.post("/api/ai_artists/dismiss", json={"key": "velvet fake"}).status_code == 200
    assert c.post("/api/ai_artists/unblock", json={"key": "velvet fake"}).status_code == 409
    # criterion 9: the night and every page action made no MA or HA service call
    assert house.ma == [] and house.ha == []


def test_a_discarded_verdict_is_logged_counted_and_retried(house, caplog):
    bad = {**GOOD, "reasons": ["37 albums in 60 days."]}
    caplog.set_level(logging.WARNING)
    st = _night(Model(_verdict_call(bad)))
    assert st["discarded"] == 1 and st["likely_ai"] == 0
    assert any("discarded by the verdict check: number not seen: 37" in r.getMessage() for r in caplog.records)
    con = store.db()
    q = store.queue_list(con, time.time(), [])
    assert [(x["name"], x["attempts"], x["last_outcome"]) for x in q] == \
        [("Velvet Fake", 1, "discarded: number not seen: 37")]
    # the next night reads only new plays, and the queue brings it back
    house.history = [[]]
    st = _night(Model(_verdict_call(GOOD)))
    assert st["likely_ai"] == 1 and store.queue_list(store.db(), time.time(), []) == []


def test_after_max_attempts_a_discarded_artist_is_written_unsure(house):
    """Coordinator's ruling after the build: an artist whose verdict keeps
    being discarded is written unsure after max_attempts tries, so it
    reaches the page instead of a model call every night."""
    bad = {**GOOD, "reasons": ["37 albums in 60 days."]}
    for night in range(1, CFG.max_attempts + 1):
        if night > 1:
            house.history = [[]]                     # the queue brings it back
        st = _night(Model(_verdict_call(bad)))
        assert st["discarded"] == 1
        con = store.db()
        row = con.execute("SELECT verdict, reasons FROM verdicts WHERE key = 'velvet fake'").fetchone()
        if night < CFG.max_attempts:
            assert row is None and st["gave_up"] == 0
    assert row[0] == "unsure" and json.loads(row[1]) == [f"no checked verdict after {CFG.max_attempts} tries"]
    assert st["gave_up"] == 1 and st["unsure"] == 1
    assert f"(1 unsure after {CFG.max_attempts} tries with no checked verdict)" in st["line"]
    assert store.queue_list(store.db(), time.time(), []) == []
    house.history = [[]]
    model = Model()
    _night(model)
    assert model.calls == 0                          # no model call the next night
    assert [a["name"] for a in store.page_data(store.db(), [])["review"]] == ["Velvet Fake"]


def test_no_verdict_is_a_discard(house):
    st = _night(Model([], [], [], []))
    assert st["discarded"] == 1


def test_likely_ai_on_an_absence_is_handed_back_in_the_run():
    """Fix round 1 (finding 1): record_verdict refuses it during the run and
    the model answers again; the second call is the verdict."""
    first = {"verdict": "likely_ai", "reasons": ["No MusicBrainz entry."], "sources": []}
    then = {"verdict": "unsure", "reasons": ["No MusicBrainz entry."], "sources": []}
    model = Model(_verdict_call(first, "c1"), _verdict_call(then, "c2"))

    async def go():
        with patch("agents.llm.stream", new=model), patch("agents.metrics.record"):
            return await rv.run_agent(ABSENT_SHEET, ["no MusicBrainz entry"])
    verdict, log = asyncio.run(go())
    assert model.calls == 2 and verdict == then
    assert log[0]["failed"] and "needs positive evidence" in log[0]["result"] and not log[1]["failed"]
    assert tools.verdict_rule.get() is None                      # the rule goes with the run


def test_the_cap_leaves_the_rest_for_tomorrow(house):
    st = _night(Model(_verdict_call(GOOD)), cap=1)
    assert st["started"] == 1 and st["left"] == 1 and st["stopped"] == "cap"
    assert "1 left for tomorrow (artist cap reached)" in st["line"]


def test_a_source_failure_is_named_and_the_artist_kept(house, monkeypatch):
    async def down(client, name):
        raise RuntimeError("SearXNG answered HTTP 502")
    monkeypatch.setattr(store, "web_search", down)
    st = _night(Model())
    assert st["errors"] == 2 and st["stopped"] is None
    assert "Velvet Fake: SearXNG: SearXNG answered HTTP 502" in st["failures"]
    assert "Failures: " in st["line"]
    assert {q["name"] for q in store.queue_list(store.db(), time.time(), [])} == {"Velvet Fake", "Real Band"}


def test_failures_in_a_row_stop_the_run(house, monkeypatch):
    house.history = [[{"attributes": {"app_id": "music_assistant", "media_artist": f"Act {i}"}}
                      for i in range(6)]]
    monkeypatch.setattr(store, "MB", _mb(FakeMB({}, busy=100)))
    st = _night(Model())
    assert st["started"] == CFG.max_failures_in_a_row and st["stopped"] == "failures"


def test_the_deadline_stops_new_artists(house):
    ticks = iter([datetime(2026, 12, 13, 4, 20, tzinfo=agents.house_zone())]
                 + [datetime(2026, 12, 13, 7, 0, tzinfo=agents.house_zone())] * 10)
    st = _night(Model(), now=lambda: next(ticks))
    assert st["started"] == 0 and st["stopped"] == "deadline" and st["left"] == 2


def test_next_deadline():
    z = agents.house_zone()
    assert rv.next_deadline(datetime(2026, 12, 13, 4, 20, tzinfo=z), "06:30").hour == 6
    nxt = rv.next_deadline(datetime(2026, 12, 13, 14, 0, tzinfo=z), "06:30")
    assert (nxt.day, nxt.hour, nxt.minute) == (14, 6, 30)


def test_a_second_start_answers_409(house):
    import orchestrator.main as orch

    async def go():
        gate = asyncio.Event()

        async def slow(cap=None):
            await gate.wait()
        with patch.object(rv, "run_night", slow):
            assert rv.start() is True
            assert rv.start() is False
            gate.set()
            await rv._task
    asyncio.run(go())
    rv._task = None


def test_one_trace_with_a_span_per_artist(house, monkeypatch):
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    import telemetry
    exp = InMemorySpanExporter()
    telemetry.enable_for_tests(exp)
    exp.clear()
    _night(Model(_verdict_call(GOOD)))
    telemetry.flush()
    spans = [s for s in exp.get_finished_spans() if s.name.startswith(("ai_artists.", "agent.artist_check"))]
    root = next(s for s in spans if s.name == "ai_artists.run")
    per_artist = [s for s in spans if s.name == "ai_artists.artist"]
    assert len(per_artist) == 2
    assert {s.context.trace_id for s in spans} == {root.context.trace_id}
    assert all(s.parent.span_id == root.context.span_id for s in per_artist)
    agent = next(s for s in spans if s.name == "agent.artist_check")
    assert agent.parent.span_id in {s.context.span_id for s in per_artist}
    assert {s.attributes.get("ai.outcome") for s in per_artist} == {"likely_ai", "no_signal"}


def test_the_page_is_registered_relative_and_phone_width():
    import pages_api
    assert any(p.path == "/ai-artists" for p in pages_api.PAGES)
    page = (REPO / "orchestrator/static/ai_artists.html").read_text()
    script = page[page.index("<script>"):]
    assert "fetch('api/ai_artists'" in script and "fetch('api/ai_artists/'" in script
    assert "fetch('/" not in script
    assert 'name="viewport" content="width=device-width' in page and "overflow-wrap: anywhere" in page
    assert "Block" in page and "Dismiss" in page and "Unblock" in page and "also on love" in page
