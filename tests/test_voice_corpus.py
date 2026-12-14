"""Voice regression corpus, layer one (offline). Sprint item M10.

Every row of tests/voice_corpus.jsonl runs through routing._classify_inner and
must land on its expected (route, rule). Rows whose routing is a known failure
today carry `xfail.routing` with the reason; they run as strict xfails, so
pytest counts them as "xfailed" and turns them into a failure (XPASS strict)
the day they start passing. Then delete the marker in the same commit.

The format and the corpus rule are in docs/features/voice-regression-corpus.md.
Layer two (live, through Home Assistant) is scripts/voice_replay.py.

The resolver layer (work item M61, in place of M11's parser layer) is at the
bottom: every named play_music row through /music's resolver offline.
"""
import asyncio
import json
import re
from pathlib import Path

import pytest

import corpus_routing
import routing

CORPUS = Path(__file__).resolve().parent / "voice_corpus.jsonl"
REPO = CORPUS.parent.parent

ROWS = [json.loads(line) for line in CORPUS.read_text().splitlines() if line.strip()]

# The 17 outcomes of routing._classify_inner, in order (plan C4 / M7; the
# lead-in first since M19; the messy gate after url since M14).
RULES = {
    "lead_in": "direct", "talkie_explicit": "talkie", "direct_override": "direct", "music_url": "music",
    "url": "research", "messy": "direct", "search_phrase": "research", "weather": "home",
    "playback": "home", "now_playing": "home", "rate": "home",
    "music_another": "music", "taste": "home", "music": "music",
    "mm_update": "home", "mm_ops": "devops", "default": "direct",
}
TIERS = {"ha_local", "kronk"}
HA_SOURCES = {"trigger", "builtin"}
TRIGGERS = {"album", "track", "artist", "audiobook", "radio", "playlist", "loose", "catchall"}
TOOLS = {None, "play_music", "control_music", "now_playing", "rate_music", "news_brief",
         "update_magicmirror", "get_weather"}
KINDS = {"named", "genre", "another"}
MEDIA_TYPES = {None, "artist", "album", "track", "playlist", "radio"}
PROVIDERS = {"pandora", "youtube_music", "nas"}
PICK_KINDS = {"artist", "station", "playlist"}                       # taste.Pick.kind
PICK_PROVIDERS = {"ytmusic", "pandora", "filesystem_local", None}  # MA provider domains
AREAS = {None, "Kitchen", "Office", "Basement Theater"}
DEVICES = {"Kitchen": "kitchen_pe", "Office": "office_sat1", "Basement Theater": "basement_pe"}
XFAIL_LAYERS = {"routing", "live", "resolver"}
# The rules whose match fixes the whole tool call (sprint M7): their rows
# carry expect.direct = true, and Kronk runs the tool with no model call.
DIRECT_RULES = {"playback", "now_playing", "rate", "music_another", "mm_update"}
PLAYER_RE = re.compile(r"^(origin|area:.+|entity:media_player\.[a-z0-9_]+|unknown:.+)$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _ids(rows):
    return [r["id"] for r in rows]


# ── Schema: the format the doc promises ──────────────────────────────────────

def test_corpus_ids_unique_and_well_formed():
    ids = _ids(ROWS)
    assert len(ids) == len(set(ids)), [i for i in ids if ids.count(i) > 1]
    bad = [i for i in ids if not ID_RE.match(i)]
    assert not bad, bad


@pytest.mark.parametrize("row", ROWS, ids=_ids(ROWS))
def test_corpus_row_schema(row):
    rid = row["id"]
    assert isinstance(row["text"], str) and row["text"].strip(), rid
    assert set(row) <= {"id", "text", "origin", "expect", "source", "tags", "xfail", "note", "ref",
                        "history"}, rid
    # history (work item M36): the earlier turns of a follow-up, read only
    # by scripts/voice_replay.py --history. Routing never reads it. A row
    # with a history is tagged needs-context, so the HA replay skips it.
    if "history" in row:
        h = row["history"]
        assert h and [m["role"] for m in h] == ["user", "assistant"] * (len(h) // 2), rid
        assert len(h) % 2 == 0 and all(set(m) == {"role", "content"} and m["content"] for m in h), rid
        assert "needs-context" in row["tags"], rid

    o = row["origin"]
    assert o["area"] in AREAS, f"{rid}: unknown origin area {o['area']!r}"
    if o["area"] is not None:
        assert o.get("device") == DEVICES[o["area"]], rid

    e = row["expect"]
    assert e["tier"] in TIERS, rid
    if e["tier"] == "ha_local":
        assert e["ha"]["source"] in HA_SOURCES, rid
        if e["ha"]["source"] == "trigger":
            assert e["ha"].get("trigger") in TRIGGERS | {None}, rid
        else:
            assert e["ha"]["intent"].startswith("Hass"), rid
    else:
        assert "ha" not in e, rid
    assert e["rule"] in RULES, f"{rid}: unknown rule {e['rule']!r}"
    assert RULES[e["rule"]] == e["route"], f"{rid}: rule {e['rule']} never routes to {e['route']}"
    assert e["tool"] in TOOLS, rid
    if e["tool"] == "play_music":
        assert e["kind"] in KINDS, rid
        assert e["media_type"] in MEDIA_TYPES, rid
        assert e.get("provider") in PROVIDERS | {None}, rid
        # expect.pick (work item M46): what a genre request should pick, in
        # MA's words (kind, provider domain). The dry-run bench compares it
        # with the music.dry_run span; layer one reads the parse only.
        if "pick" in e:
            assert e["kind"] == "genre", rid
            assert set(e["pick"]) <= {"kind", "provider"} and e["pick"], rid
            assert e["pick"].get("kind") in PICK_KINDS, rid
            assert e["pick"].get("provider") in PICK_PROVIDERS, rid
    if "player" in e:
        assert PLAYER_RE.match(e["player"]), f"{rid}: bad player {e['player']!r}"
    # expect.accept (work item M61-step2): the endings that count as right,
    # graded by scripts/music_stages.py bench. Each is "not_found" or an
    # item: name (or a `contains` name test), artist or null, media_type or
    # null; matched after folding, any provider. Every m61-graded row has one.
    if "accept" in e:
        assert e["tool"] == "play_music" and isinstance(e["accept"], list) and e["accept"], rid
        for a in e["accept"]:
            if a == "not_found":
                continue
            assert isinstance(a, dict) and set(a) <= {"name", "artist", "media_type", "contains"}, rid
            assert a.get("name") or a.get("contains") or a.get("artist"), rid
            assert a.get("media_type") in MEDIA_TYPES, rid
            assert all(a.get(k) is None or (isinstance(a[k], str) and a[k].strip())
                       for k in ("name", "artist", "contains")), rid
    assert ("accept" in e) is ("m61-graded" in row["tags"]), f"{rid}: m61-graded rows, and only they, carry expect.accept"
    # expect.direct pins the path: present (and true) exactly on the M7 rules.
    assert e.get("direct", False) is (e["rule"] in DIRECT_RULES), (
        f"{rid}: expect.direct must be true exactly for rules {sorted(DIRECT_RULES)}")

    assert row["source"], rid
    for src in row["source"]:
        path = REPO / src.split("#")[0]
        assert path.exists(), f"{rid}: source {src!r} does not exist"
    assert row["tags"] and all(isinstance(t, str) for t in row["tags"]), rid

    for layer, reason in row.get("xfail", {}).items():
        assert layer in XFAIL_LAYERS, f"{rid}: unknown xfail layer {layer!r}"
        assert isinstance(reason, str) and len(reason) > 20, f"{rid}: xfail.{layer} needs a reason"


def test_corpus_holds_the_plan_named_utterances():
    """Plan M10 step 2, verbatim (criterion A2)."""
    texts = {r["text"] for r in ROWS}
    named = [
        "Play Anime Pop Radio. That's probably about it. Everything is pretty wet.",
        "Like massive attack radio",
        "play The Girl with the Sun in Her Head by Orbital",
        "shuffle my YouTube playlist anime bangers",
        "put on some jazz",
        "Stop!",
        "Pasta",
        "What's up?",
    ]
    missing = [t for t in named if t not in texts]
    assert not missing, missing
    # Recorded with the transcript's full stop; the plan's text is a prefix.
    assert any(t.startswith("Start an orbital radio station on YouTube Music") for t in texts)
    assert any("ninety's two thousands" in t for t in texts)


def test_mirror_rows_carry_the_mirror_tag():
    """scripts/voice_replay.py skips rows tagged `mirror` against production
    (MUSIC_DRY_RUN does not cover the mirror; a pinned row would start a real
    update). The skip is by tag, so every row that mentions the magic mirror
    or expects update_magicmirror must carry it (M4b e2e observation 10)."""
    untagged = [r["id"] for r in ROWS
                if (routing._MM_RE.search(r["text"])
                    or r["expect"].get("tool") == "update_magicmirror")
                and "mirror" not in r["tags"]]
    assert not untagged, f"rows missing the 'mirror' tag: {untagged}"


# ── Layer one: routing ───────────────────────────────────────────────────────

def _routing_params():
    for r in ROWS:
        reason = r.get("xfail", {}).get("routing")
        marks = [pytest.mark.xfail(strict=True, reason=f"[{r['id']}] {reason}")] if reason else []
        yield pytest.param(r, id=r["id"], marks=marks)


@pytest.mark.parametrize("row", list(_routing_params()))
def test_corpus_routing(row):
    # corpus_routing is also what the /settings page runs before a lead-in
    # save (sprint M21 step 2): one check, two callers.
    actual = asyncio.run(routing._classify_inner(row["text"]))
    o = corpus_routing.outcome(row["text"])
    assert (o["route"], o["rule"]) == actual
    why = corpus_routing.routing_diff(row, o)
    assert why is None, f"corpus row {row['id']}: {row['text']!r} {why}"


# ── Layer one: the direct call (sprint M7) ───────────────────────────────────

def _direct_params():
    # A routing xfail makes the direct check fail only on rows that expect
    # the direct path; elsewhere "no direct call" already holds.
    for r in ROWS:
        reason = r.get("xfail", {}).get("routing") if r["expect"].get("direct") else None
        marks = [pytest.mark.xfail(strict=True, reason=f"[{r['id']}] {reason}")] if reason else []
        yield pytest.param(r, id=r["id"], marks=marks)


@pytest.mark.parametrize("row", list(_direct_params()))
def test_corpus_direct_call(row):
    """A row that expects the direct path gets routing.decide's direct call
    for its tool, with its action / thumb; any other row gets none. Rows
    marked xfail.routing are strict xfails here too."""
    why = corpus_routing.direct_diff(row, corpus_routing.outcome(row["text"]))
    assert why is None, f"corpus row {row['id']}: {row['text']!r} {why}"


# ── The resolver layer (work item M61) ───────────────────────────────────────
#
# Until M61 this was the M11 parser layer (the sentence parser and decision
# order, retired). Each named play_music row now runs through /music's own
# code offline (tool_service/corpus_check.py): the music agent's request
# (the row's item, its type and kind, the sentence the orchestrator hands
# on as `said`, the origin, the candidate round on), Music Assistant and
# Home Assistant replayed from the recorded snapshot (tests/music_snapshot.py;
# MUSIC_DRY_RUN on, HA service calls refused). A row passes when /music
# would play its expected item ("played"), or offers it among the ranked
# candidates ("candidate"); a no-such-item row passes when nothing plays
# ("not_found"). corpus_check.is_expected has the comparison: name equal
# after music_resolve.fold (or without a subtitle MA's name carries),
# artist one of the credited, type equal when the row gives one. Where it
# plays is the live pin's (tests/test_music_live_pin.py), not this layer's.
# Genre and "another" rows go the genre plan and are not in this layer.
# Rows with `xfail.resolver` run as strict xfails. The /settings page runs
# the same functions before a music-policy save.
try:
    from tests import music_snapshot as _snap
    from tool_service import corpus_check as _cc
    from tool_service import music_resolve as _mr
    _SNAP = _snap.load()
except (ImportError, FileNotFoundError):  # pragma: no cover
    _snap = None


def RESOLVE(row, tmp_path):
    """The resolver layer's verdict on a corpus row, offline, and the reads
    the snapshot did not hold. A lead-in row is read as the orchestrator
    hands it on: origin.said is the request without "ask Kronk to" (sprint
    M19)."""
    said = routing.lead_in_request(row["text"]) or row["text"]
    with _snap.offline_env(_SNAP, tmp_path) as replay:
        got = asyncio.run(_snap.resolve_row(row, _SNAP, said))
    return got, replay.missing


def _resolver_params():
    for r in ROWS:
        if not _cc.in_layer(r):
            continue
        reason = r.get("xfail", {}).get("resolver")
        marks = [pytest.mark.xfail(strict=True, reason=f"[{r['id']}] {reason}")] if reason else []
        yield pytest.param(r, id=r["id"], marks=marks)


if _snap is not None:
    @pytest.mark.usefixtures("no_network")
    @pytest.mark.parametrize("row", list(_resolver_params()))
    def test_corpus_resolver(row, tmp_path):
        got, missing = RESOLVE(row, tmp_path)
        assert not missing, f"corpus row {row['id']}: reads not in the snapshot: {missing}"
        assert got["ok"], f"corpus row {row['id']}: {row['text']!r}: {got['outcome']} ({got['why']})"

    @pytest.mark.parametrize("row", [r for r in ROWS if "non-music" in r["tags"]], ids=lambda r: r["id"])
    def test_corpus_parser_says_not_music(row):
        """music_resolve.parse_sentence, which /music's stripped-request guard
        still reads a sentence with."""
        p = _mr.parse_sentence(row["text"], _SNAP["players"])
        assert p.music is False, f"corpus row {row['id']}: {row['text']!r} parsed as music"

    def test_resolver_xfails_only_on_rows_in_the_layer():
        stray = [r["id"] for r in ROWS if "resolver" in r.get("xfail", {}) and not _cc.in_layer(r)]
        assert not stray, stray


def test_parser_rows_carry_the_m11_fields():
    """Every play_music row states at least the kind and the name (or says it
    is unknown), and the player: the resolver layer and the live pin read
    them."""
    rows = [r for r in ROWS if r["expect"]["tool"] == "play_music"]
    assert rows
    for r in rows:
        assert "kind" in r["expect"] and "name" in r["expect"] and "player" in r["expect"], r["id"]
