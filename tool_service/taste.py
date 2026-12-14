"""Household music taste (docs/plans/MUSIC_TASTE_AGENT_PLAN.md).

Two stores, explicit over learned:

- TOLD — `music_taste.yaml`, one operator-editable file. Kronk writes to the
  same file when the household says "we love X" / "never play X" / "when I
  say chill I mean downtempo". Round-trip YAML (ruamel) so Kronk's writes
  keep the operator's comments and ordering. Re-read whenever its mtime
  changes; a file that no longer parses keeps the last good version and the
  error is reported (GET /music/taste, and the log) rather than silently
  emptying the household's taste.
- LEARNED — `music_taste.db` (SQLite), rebuilt nightly from Music
  Assistant: play history (recency-weighted, the strongest signal), Pandora
  stations, then the NAS library (weakest — operator decision 2026-10-21).
  Derived only: delete the file and the next build recreates it, except
  the `tags` (model genre guesses, kept so they're made once) and the
  `feedback` / `picks` tables (what the household did with Kronk's picks).

MA's play history carries no timestamps and no player (measured
2026-10-21), so the learned profile has no room/time patterns; standing
rules in the file cover that. MA filters the history by queue, time and
user-initiated, though, and the build uses that to leave Kronk's own picks
out of what it learns (kronk_pick_rows, sprint M23).
"""
import asyncio
import functools
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

try:
    from . import music_resolve, telemetry
except ImportError:
    import music_resolve
    import telemetry

logger = logging.getLogger("tool_service.taste")


def _text(v):
    """Stated taste quotes what was said: logged only with text recording on (M12)."""
    return telemetry.text(v, 120)

TASTE_FILE = Path(os.getenv("MUSIC_TASTE_FILE", "/data/music_taste.yaml"))

DEFAULT_TASTE = """\
# Kronk's household music taste. Edit freely — Kronk re-reads this file
# whenever it changes. Kronk also writes here when you tell it things:
#   "we love Ulrich Schnauss"            → love
#   "never play Nickelback"              → never
#   "forget that we love X"              → removed from love/never
#   "when I say chill I mean deep house" → genres
# Anything here beats what Kronk learns from listening.
# Docs: docs/features/music-taste.md

# Artists, albums, or genres the household loves. Favored when Kronk picks.
love: []

# Never chosen when Kronk picks. Asking for one by name still plays it.
never: []

# What a genre word means in this house. Asking for the word makes Kronk
# pick from these genres.
genres:
  chill: [deep house, downtempo, chillout]

# Standing rules for "play some music" when no genre is named. The first
# rule that matches wins. All conditions optional:
#   days: [mon, tue, wed, thu, fri, sat, sun]
#   hours: "07-11"        (local time, start inclusive, end exclusive)
#   room: Kitchen         (the room of the speaker that will play)
# Example:
#   - {days: [sat, sun], hours: "07-11", room: Kitchen, play: jazz}
rules: []
"""

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_HOURS_RE = re.compile(r"^\s*(\d{1,2})\s*-\s*(\d{1,2})\s*$")


class TasteError(ValueError):
    """The taste file is unusable; str(e) says where and why."""


def _yaml() -> YAML:
    y = YAML()                    # round-trip: comments and order survive
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 100
    return y


def _str_list(v, where: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, (str, int, float)) for x in v):
        raise TasteError(f"{where} must be a list of names")
    return [str(x).strip() for x in v if str(x).strip()]


def validate(doc) -> dict:
    """Shape-check a parsed taste document; return a plain normalized dict."""
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise TasteError("the file must be a mapping with love / never / genres / rules")
    out = {"love": _str_list(doc.get("love"), "love"),
           "never": _str_list(doc.get("never"), "never"),
           "genres": {}, "rules": []}
    genres = doc.get("genres") or {}
    if not isinstance(genres, dict):
        raise TasteError("genres must map a word to a list of genres")
    for word, meaning in genres.items():
        if isinstance(meaning, str):
            meaning = [meaning]
        out["genres"][music_resolve.fold(str(word))] = _str_list(meaning, f"genres.{word}")
    rules = doc.get("rules") or []
    if not isinstance(rules, list):
        raise TasteError("rules must be a list")
    for i, r in enumerate(rules):
        if not isinstance(r, dict) or not str(r.get("play") or "").strip():
            raise TasteError(f"rules[{i}] needs a 'play'")
        days = [str(d).lower()[:3] for d in _str_list(r.get("days"), f"rules[{i}].days")]
        if any(d not in _DAYS for d in days):
            raise TasteError(f"rules[{i}].days must be from {', '.join(_DAYS)}")
        hours = None
        if r.get("hours") is not None:
            m = _HOURS_RE.match(str(r["hours"]))
            if not m or not (0 <= int(m.group(1)) <= 24 and 0 <= int(m.group(2)) <= 24):
                raise TasteError(f"rules[{i}].hours must look like \"07-11\"")
            hours = (int(m.group(1)), int(m.group(2)))
        out["rules"].append({"play": str(r["play"]).strip(), "days": days, "hours": hours,
                             "room": str(r["room"]).strip() if r.get("room") else None})
    return out


class TasteFile:
    def __init__(self, path: Path = TASTE_FILE):
        self.path = Path(path)
        self._mtime: float | None = None
        self._data = validate({})
        self.error: str | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(DEFAULT_TASTE)
            logger.info("taste file created with defaults at %s", self.path)

    def load(self, create: bool = True) -> dict:
        """Current taste. Cheap when the file hasn't changed. `create=False`
        (the M11 decision order) never writes the default file."""
        with self._lock:
            try:
                if create:
                    self._ensure()
                mtime = self.path.stat().st_mtime
            except OSError as e:
                self.error = f"can't read {self.path}: {e}"
                logger.error("taste file: %s", self.error)
                return self._data
            if mtime == self._mtime:
                return self._data
            try:
                data = validate(_yaml().load(self.path.read_text()))
            except (YAMLError, TasteError) as e:
                self.error = f"{self.path.name} is not valid, keeping the last good version: {e}"
                logger.error("taste file: %s", self.error)
            else:
                self._data, self.error = data, None
            self._mtime = mtime
            return self._data

    # ── writes ───────────────────────────────────────────────────────────────
    def update(self, action: str, value: str, meaning: list[str] | None = None) -> str:
        """Apply one told preference and return the sentence to speak.
        Raises TasteError when the file can't be safely edited."""
        value = (value or "").strip().strip(".")
        if not value:
            raise TasteError("Tell me what — an artist, album, or genre.")
        with self._lock:
            self._ensure()
            y = _yaml()
            try:
                doc = y.load(self.path.read_text())
                validate(doc)
            except (YAMLError, TasteError) as e:
                # Never overwrite a file we can't parse — that would destroy
                # the operator's edits.
                raise TasteError(f"The taste file has an error, so I didn't change it: {e}") from e
            if doc is None:
                doc = y.load(DEFAULT_TASTE)
            for key in ("love", "never"):
                if doc.get(key) is None:
                    doc[key] = []
            key = music_resolve.fold(value)

            def drop(lst) -> bool:
                hit = [x for x in lst if music_resolve.fold(str(x)) == key]
                for x in hit:
                    lst.remove(x)
                return bool(hit)

            if action == "love":
                drop(doc["never"])
                if not any(music_resolve.fold(str(x)) == key for x in doc["love"]):
                    doc["love"].append(value)
                said = f"Got it — you love {value}. I'll favor it when I pick."
            elif action == "never":
                drop(doc["love"])
                if not any(music_resolve.fold(str(x)) == key for x in doc["never"]):
                    doc["never"].append(value)
                said = f"Got it — I won't pick {value}. Ask for it by name and I'll still play it."
            elif action == "forget":
                hit = drop(doc["love"]) | drop(doc["never"])
                said = (f"Forgotten — {value} is off the list." if hit
                        else f"{value} wasn't on the love or never list.")
            elif action == "means":
                parts = [m.strip() for m in (meaning or []) if m and m.strip()]
                if not parts:
                    raise TasteError(f"Tell me what {value} means — which genres.")
                if doc.get("genres") is None:
                    doc["genres"] = {}
                for k in [k for k in doc["genres"] if music_resolve.fold(str(k)) == key]:
                    del doc["genres"][k]
                doc["genres"][value.lower()] = parts
                said = f"Got it — {value} means {', '.join(parts)}."
            else:
                raise TasteError(f"Unknown preference action '{action}'.")
            buf = io.StringIO()
            y.dump(doc, buf)
            tmp = self.path.with_suffix(".yaml.tmp")
            tmp.write_text(buf.getvalue())
            os.replace(tmp, self.path)
            self._mtime = None                       # re-read on next load
        logger.info("taste file: %s %r %s", action, _text(value), _text(meaning or ""))
        return said


# ── reads used by the pickers ───────────────────────────────────────────────

def matches_any(name: str | None, names: list[str]) -> bool:
    k = music_resolve.fold(name)
    return bool(k) and any(music_resolve.fold(n) == k for n in names)


def is_blocked(name: str | None, blocked: set[str] | frozenset[str]) -> bool:
    """A name blocked by the AI-artist review (work item M58): its fold key,
    or the key of the name with a trailing " Radio" removed (a station named
    for the artist, ruling A7), is in `blocked` (ai_artists.blocked_keys()).
    Checked before love: block wins in picks (ruling A4)."""
    if not blocked:
        return False
    keys = {music_resolve.fold(name), music_resolve.fold(re.sub(r"(?i)\s+radio$", "", name or ""))}
    return bool(keys & set(blocked) - {""})


def rule_for(taste: dict, now, room: str | None) -> str | None:
    """The first standing rule matching this moment and room, or None."""
    day = _DAYS[now.weekday()]
    for r in taste["rules"]:
        if r["days"] and day not in r["days"]:
            continue
        if r["hours"]:
            start, end = r["hours"]
            if not (start <= now.hour < end if start <= end else now.hour >= start or now.hour < end):
                continue
        if r["room"] and music_resolve.fold(r["room"]) != music_resolve.fold(room):
            continue
        return r["play"]
    return None


TASTE = TasteFile()


# ── the learned half ─────────────────────────────────────────────────────────

TASTE_DB        = Path(os.getenv("MUSIC_TASTE_DB", "/data/music_taste.db"))
TASTE_TZ        = os.getenv("MUSIC_TASTE_TZ", "America/New_York")
TASTE_BUILD_AT  = os.getenv("MUSIC_TASTE_BUILD_AT", "03:30")       # local, daily
TASTE_LLM_URL   = os.getenv("MUSIC_TASTE_LLM_URL", "http://host.docker.internal:8002/v1")
TASTE_TAG_MODEL = os.getenv("MUSIC_TASTE_TAG_MODEL", "gemma-4-e4b")
TAG_TOP_N       = int(os.getenv("MUSIC_TASTE_TAG_TOP_N", "300"))   # tag at most this many untagged artists
HISTORY_LIMIT   = 500
HISTORY_DECAY   = 0.99     # weight of the n-th most recent play: 0.99**n
CONCURRENCY     = 8

# Kronk's own picks are not household taste (sprint M23, fix 3). A history
# row is Kronk's when MA last played it on the pick's queue inside the pick's
# window, it belongs to the pick (the picked artist's tracks, the artist
# itself, or the picked station or playlist), and MA does not mark it as one
# the household started (user_initiated). Such rows are left out of the
# history the profile learns from. Only the most recent picks are read.
# The window opens PICK_LEAD_S before the pick's recorded time: a pick is
# recorded after its play is verified, and MA marks the picked item played
# when the play starts (pick 19 of 2026-11-21: 13:40:56 against 13:40:57).
# It ends at the first play started on that queue after the pick (the next
# request, the household's or Kronk's), and never runs past PICK_WINDOW_S:
# a day, so a pick left playing all night is covered, and a start MA never
# saw cannot hand the household's plays to Kronk for longer than that
# (fix round 1 of sprint M23; kronk_pick_rows).
PICK_WINDOW_S   = 24 * 3600
PICK_LEAD_S     = 60
# Starts count from PICK_START_MARGIN_S after the pick's recorded second,
# not from the second itself (fix round 2 of sprint M23). MA stamps a track
# when its play ends or is cut short, and the track the pick replaced is
# stamped when MA's tracker sees the new item: about when the verify poll
# sees it, so a hair before or after the pick is recorded, and the
# recorded second is truncated. Counted as a start, that household track
# closed the window at once and handed the whole pick to the profile. MA
# drops any item played under 5 s (playback_tracker), so no track started
# after the pick is stamped earlier than 5 s after it. A station or
# playlist is stamped when it starts: the nearest real start after a pick
# is a station 5.6 s after pick 16 was recorded (6.1 s after its truncated
# second; play_history, the 2026-11-08 bench), still a start. One started
# inside the margin is missed (docs/sprint/M23-fix2.md, ruling D).
PICK_START_MARGIN_S = 5
PICK_LOOKBACK   = 100

# Weights of the learned score (explicit love/never apply at pick time).
W_HISTORY = 3.0            # scaled so the most-played artist scores 3
W_STATION = 1.0            # a Pandora station seeded on the artist
W_LIBRARY = 0.3            # it's on the NAS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS artists (key TEXT PRIMARY KEY, name TEXT, uri TEXT, genres TEXT,
    genre_source TEXT, history REAL, station INTEGER, library INTEGER, score REAL);
CREATE TABLE IF NOT EXISTS stations (uri TEXT PRIMARY KEY, name TEXT, provider TEXT, plays REAL);
CREATE TABLE IF NOT EXISTS tags (key TEXT PRIMARY KEY, name TEXT, genres TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS feedback (key TEXT, delta REAL, reason TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS picks (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, entity TEXT,
    phrase TEXT, key TEXT, uri TEXT, label TEXT, outcome TEXT, queue TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def db(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or TASTE_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    # picks.queue (sprint M23): the Music Assistant queue a pick played on.
    # A DB made before it gains the column; old rows keep NULL. A read-only
    # DB (the dev pair mounts production's data read-only) stays as it is:
    # everything that reads picks.queue allows it to be missing.
    if "queue" not in {r["name"] for r in con.execute("PRAGMA table_info(picks)")}:
        try:
            con.execute("ALTER TABLE picks ADD COLUMN queue TEXT")
            con.commit()
        except sqlite3.OperationalError as e:
            logger.info("taste db %s: picks.queue not added (%s)", path, e)
    return con


def db_readonly(path: Path | None = None) -> sqlite3.Connection:
    """The taste DB opened read-only (sprint M11: the decision order and its
    shadow read the genre vocabulary and never write). Raises sqlite3.Error
    when the file or its tables are missing; nothing is created."""
    path = Path(path or TASTE_DB)
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        con.execute("SELECT 1 FROM artists LIMIT 1")
    except sqlite3.Error:
        con.close()
        raise
    return con


def artist_key(name: str | None) -> str:
    return "artist:" + music_resolve.fold(name)


def feedback_totals(con: sqlite3.Connection) -> dict[str, float]:
    return {r["key"]: r["t"] for r in con.execute("SELECT key, SUM(delta) t FROM feedback GROUP BY key")}


def record_feedback(key: str, delta: float, reason: str, path: Path | None = None) -> None:
    with db(path) as con:
        con.execute("INSERT INTO feedback VALUES (?,?,?,?)", (key, delta, reason, time.time()))
    logger.info("taste feedback %s %+.2f (%s)", key, delta, reason)


async def _gather_limited(coros, limit: int = CONCURRENCY):
    sem = asyncio.Semaphore(limit)

    async def one(c):
        async with sem:
            try:
                return await c
            except Exception as e:                  # one bad item never sinks a build
                return e
    return await asyncio.gather(*(one(c) for c in coros))


async def _paged(ma, command: str, page: int = 500) -> list[dict]:
    out, offset = [], 0
    while True:
        batch = await ma(command, limit=page, offset=offset) or []
        out += batch
        if len(batch) < page:
            return out
        offset += page


# Badly tagged NAS files surface as "artists" named "00", "01" or
# "[02] Memories Erased in the Storm-…" (first build, 2026-10-21): a bare
# number, or a name that starts with a track number.
_JUNK_ARTIST = re.compile(r"^\s*(?:\d{1,2}\s*$|0\d[\s._-]|[\[(]?\d{1,3}[\])]?\s*[-._\]]|\[\d{1,3}\])")


def _genres_of(item) -> list[str]:
    if not isinstance(item, dict):
        return []
    return [str(g).lower() for g in ((item.get("metadata") or {}).get("genres") or []) if g]


async def tag_artists(names: list[str], client: httpx.AsyncClient | None = None) -> dict[str, list[str]]:
    """Genre guesses for artists MA has no genres for — one local model call
    per 25 names. Returns {name: [genres]}; unknown artists get []. Errors
    are logged and skipped: an untagged artist just can't be picked by genre."""
    out: dict[str, list[str]] = {}
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        for i in range(0, len(names), 25):
            batch = names[i:i + 25]
            prompt = (
                "For each music artist below, give 1 to 3 genres, lowercase, using common genre "
                "names (e.g. \"deep house\", \"downtempo\", \"trip hop\", \"indie rock\", \"jazz\", "
                "\"j-pop\", \"video game soundtrack\"). If you do not know the artist, give an "
                "empty list — do not guess. Reply with ONLY a JSON object mapping each artist "
                "name exactly as given to its list.\n\n" + "\n".join(batch))
            try:
                resp = await client.post(f"{TASTE_LLM_URL}/chat/completions", timeout=120, json={
                    "model": TASTE_TAG_MODEL, "temperature": 0.1, "max_tokens": 1500,
                    "messages": [{"role": "user", "content": prompt}]})
                resp.raise_for_status()
                text = resp.json()["choices"][0]["message"]["content"]
                m = re.search(r"\{.*\}", text, re.DOTALL)
                parsed = json.loads(m.group(0)) if m else {}
            except Exception as e:
                logger.warning("taste: genre tagging batch %d failed: %s", i // 25, str(e)[:200])
                continue
            wanted = {music_resolve.fold(n): n for n in batch}
            for k, v in parsed.items():
                n = wanted.get(music_resolve.fold(k))
                if n and isinstance(v, list):
                    out[n] = [str(g).lower().strip() for g in v if str(g).strip()][:3]
    finally:
        if own:
            await client.aclose()
    return out


async def build_profile(ma, path: Path | None = None, tagger=tag_artists) -> dict:
    """Rebuild the learned tables from MA. `ma` is main.ma_command."""
    t0 = time.time()
    artists: dict[str, dict] = {}

    def entry(name: str, uri: str | None = None) -> dict:
        k = music_resolve.fold(name) if not _JUNK_ARTIST.match(name or "") else ""
        if not k:
            return {"name": name, "uri": None, "genres": [], "genre_source": None,     # discarded
                    "history": 0.0, "station": 0, "library": 0}
        a = artists.setdefault(k, {"name": name, "uri": None, "genres": [], "genre_source": None,
                                   "history": 0.0, "station": 0, "library": 0})
        if uri and (not a["uri"] or uri.startswith("library://")):
            a["uri"] = uri
        return a

    # 1. Library artists (weakest signal) and their MA genres.
    lib = await _paged(ma, "music/artists/library_items")
    full = await _gather_limited([ma("music/item_by_uri", uri=a["uri"]) for a in lib])
    for a, f in zip(lib, full):
        e = entry(a.get("name") or "", a.get("uri"))
        e["library"] = 1
        g = _genres_of(f)
        if g:
            e["genres"], e["genre_source"] = g, "ma"

    # 2. Play history (strongest): newest first, recency-weighted. Track and
    # album items need a full fetch for their artists.
    hist = await ma("music/recently_played_items", limit=HISTORY_LIMIT) or []
    need = [h for h in hist if h.get("media_type") in ("track", "album")]
    fetched = dict(zip([h["uri"] for h in need],
                       await _gather_limited([ma("music/item_by_uri", uri=h["uri"]) for h in need])))
    # 2b. Kronk's own picks are left out, and the rest keeps its order, so
    # the household's plays are weighted as if Kronk's had not happened.
    kronk = await kronk_pick_rows(ma, _recent_picks(path), hist, fetched)
    hist = [h for h in hist if h.get("uri") not in kronk]
    station_plays: dict[str, float] = {}
    for n, h in enumerate(hist):
        w = HISTORY_DECAY ** n
        mt = h.get("media_type")
        if mt == "artist":
            entry(h.get("name") or "", h.get("uri"))["history"] += w
        elif mt in ("track", "album"):
            f = fetched.get(h["uri"])
            for a in (f.get("artists") or [])[:2] if isinstance(f, dict) else []:
                if a.get("name"):
                    entry(a["name"], a.get("uri"))["history"] += w
        elif mt == "radio":
            station_plays[music_resolve.fold(h.get("name"))] = station_plays.get(
                music_resolve.fold(h.get("name")), 0.0) + w

    # 3. Stations: a station named after an artist marks that artist.
    radios = await _paged(ma, "music/radios/library_items")
    stations = []
    for r in radios:
        name = r.get("name") or ""
        stations.append((r.get("uri"), name, r.get("provider"), station_plays.get(music_resolve.fold(name), 0.0)))
        seed = re.sub(r"\s+radio$", "", name, flags=re.IGNORECASE).strip()
        k = music_resolve.fold(seed)
        if k in artists:
            artists[k]["station"] = 1

    # 4. Genres for the history artists MA didn't tag: MA first, then the
    # model, cached in `tags` so each artist is asked about once.
    con = db(path)
    try:
        cached = {r["key"]: json.loads(r["genres"]) for r in con.execute("SELECT key, genres FROM tags")}
        untagged = [a for a in artists.values() if not a["genres"] and a["history"] > 0 and a["uri"]
                    and not a["uri"].startswith("library://")]
        more = await _gather_limited([ma("music/item_by_uri", uri=a["uri"]) for a in untagged])
        for a, f in zip(untagged, more):
            g = _genres_of(f)
            if g:
                a["genres"], a["genre_source"] = g, "ma"
        for k, a in artists.items():
            if not a["genres"] and k in cached:
                a["genres"], a["genre_source"] = cached[k], "model"
        top = sorted((a for k, a in artists.items() if not a["genres"] and k not in cached),
                     key=lambda a: (a["history"], a["station"], a["library"]), reverse=True)[:TAG_TOP_N]
        top = [a for a in top if a["history"] > 0 or a["station"]] + \
              [a for a in top if not (a["history"] > 0 or a["station"])][:max(0, TAG_TOP_N // 3)]
        tagged = await tagger([a["name"] for a in top]) if top else {}
        now = time.time()
        for a in top:
            g = tagged.get(a["name"])
            if g is not None:
                con.execute("INSERT OR REPLACE INTO tags VALUES (?,?,?,?)",
                            (music_resolve.fold(a["name"]), a["name"], json.dumps(g), now))
                if g:
                    a["genres"], a["genre_source"] = g, "model"

        # 5. Score and store.
        max_hist = max((a["history"] for a in artists.values()), default=0.0) or 1.0
        with con:
            con.execute("DELETE FROM artists")
            con.execute("DELETE FROM stations")
            for k, a in artists.items():
                sc = W_HISTORY * a["history"] / max_hist + W_STATION * a["station"] + W_LIBRARY * a["library"]
                con.execute("INSERT INTO artists VALUES (?,?,?,?,?,?,?,?,?)",
                            (k, a["name"], a["uri"], json.dumps(a["genres"]), a["genre_source"],
                             a["history"], a["station"], a["library"], sc))
            con.executemany("INSERT OR REPLACE INTO stations VALUES (?,?,?,?)", [s for s in stations if s[0]])
            summary = {
                "built_at": time.time(), "seconds": round(time.time() - t0, 1),
                "artists": len(artists), "with_genres": sum(1 for a in artists.values() if a["genres"]),
                "history_items": len(hist), "kronk_pick_items": len(kronk),
                "stations": len(stations), "model_tagged": len(tagged),
            }
            con.execute("INSERT OR REPLACE INTO meta VALUES ('last_build', ?)", (json.dumps(summary),))
    finally:
        con.close()
    logger.info("taste profile built: %s", summary)
    return summary


def _recent_picks(path: Path | None = None) -> list[sqlite3.Row]:
    with db(path) as con:
        return con.execute("SELECT * FROM picks ORDER BY id DESC LIMIT ?", (PICK_LOOKBACK,)).fetchall()


def _row_artist_keys(h: dict, fetched: dict) -> set[str]:
    """The artists a history row is credited to, as build_profile credits
    them: an artist row itself; a track or album row's first two artists."""
    mt = h.get("media_type")
    if mt == "artist":
        return {music_resolve.fold(h.get("name"))}
    if mt in ("track", "album"):
        f = fetched.get(h.get("uri"))
        return {music_resolve.fold(a["name"]) for a in ((f.get("artists") or [])[:2] if isinstance(f, dict) else [])
                if a.get("name")}
    return set()


async def _window_end(ma, p, q: dict, fetched: dict) -> int:
    """When the pick's window ends: the first play started on its queue
    after the pick, or PICK_WINDOW_S after it. In MA's records that is the
    first item the household (or another pick) started that was stamped
    PICK_START_MARGIN_S or more after the pick: a track is stamped when its
    play ends or is cut short, a station or playlist when it starts.

    A start is a user-initiated row (MA sets the flag on the item handed to
    play_media, sticky once set) last played after the pick, except rows
    whose time says nothing about a start:
    - artist rows: every track played credits its artists, moving their
      row and keeping its flag (MA's _credit_artist_plays), so an artist
      row moves while the pick plays; the picked artist's own row with it;
    - tracks credited to the picked artist: a track the household once
      asked for by name keeps the flag, and the pick replays it;
    - the pick's own item while its last play is the pick's own start
      (within PICK_LEAD_S of it). A station or playlist row moves only when
      it is started again (MA marks it at the start of a play), so a later
      one is a new request for it (2026-11-08: the station of pick 13,
      asked for by name 21 times within six minutes of it).
    MA's answer carries no time, so the first start's time is found by
    bisecting played_after_timestamp to the second: about 17 reads, only
    for a pick that has a start after it."""
    ts = int(p["ts"])
    cap = ts + PICK_WINDOW_S
    artist = p["key"][len("artist:"):] if (p["key"] or "").startswith("artist:") else None

    async def starts(t: int, own: bool) -> set[str]:
        """The starts last played at or after t; the pick's own item only
        when `own` (it was started again)."""
        rows = await ma("music/recently_played_items", limit=HISTORY_LIMIT, played_after_timestamp=t,
                        user_initiated_only=True, fully_played_only=False, **q) or []
        out = set()
        for h in rows:
            uri = h.get("uri")
            if uri == p["uri"]:
                if own:
                    out.add(uri)
                continue
            if h.get("media_type") == "artist":
                continue
            if artist and h.get("media_type") == "track":
                if not isinstance(fetched.get(uri), dict):
                    # Not read yet, or the build's own read of it failed
                    # (kept as an exception there): one more try. A track
                    # that still cannot be read has no artist to compare, so
                    # it counts as a start, which is the pre-M23 reading of
                    # the rows after it, and the log says so.
                    try:
                        fetched[uri] = await ma("music/item_by_uri", uri=uri)
                    except Exception as e:  # noqa: BLE001 (one bad item never sinks a build)
                        fetched[uri] = e
                        logger.warning("taste: pick %s: could not read %s (%s); counted as a start, "
                                    "so the pick's later rows count as the household's", p["id"], uri, e)
                if artist in _row_artist_keys(h, fetched):
                    continue
            out.add(uri)
        return out

    # The pick's own station or playlist, last played after its own start.
    own = not artist and p["uri"] in await starts(ts + PICK_LEAD_S, own=True)
    t0 = ts + PICK_START_MARGIN_S       # not the track the pick cut short
    first = await starts(t0, own)
    if not first or await starts(cap, own) == first:
        return cap
    lo, hi = t0, cap                    # every start is at or after lo; one is before hi
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if await starts(mid, own) == first:
            lo = mid
        else:
            hi = mid
    return lo


async def kronk_pick_rows(ma, picks, hist: list[dict], fetched: dict) -> set[str]:
    """URIs of the history rows that Kronk's own picks played (fix 3 above).

    MA's history has one row per item, newest first, with no time or player
    in the answer, but it can be asked for the rows last played on one queue
    after a time, and for the ones the user started (user_initiated: the
    item handed to play_media, sticky once set; tracks played out of an
    artist, album or station are not). So for each pick: the rows played on
    its queue from PICK_LEAD_S before the pick to the end of its window
    (_window_end), minus those the household started, except the pick's own
    item. Of those, the picked artist's rows (or, for a station or playlist
    pick, the station or playlist itself) are Kronk's. Rows played after the
    window are the household's, tracks included. A pick recorded before the
    queue was (picks.queue NULL) is read on every queue."""
    in_hist = {h.get("uri") for h in hist}
    out: set[str] = set()
    for p in picks:
        t0 = int(p["ts"]) - PICK_LEAD_S
        q = {"queue_id": p["queue"]} if "queue" in p.keys() and p["queue"] else {}
        end = await _window_end(ma, p, q, fetched)
        after = await ma("music/recently_played_items", limit=HISTORY_LIMIT, played_after_timestamp=t0, **q) or []
        later = await ma("music/recently_played_items", limit=HISTORY_LIMIT, played_after_timestamp=end, **q) or []
        named = await ma("music/recently_played_items", limit=HISTORY_LIMIT, played_after_timestamp=t0,
                         user_initiated_only=True, **q) or []
        skip = {h.get("uri") for h in later} | ({h.get("uri") for h in named} - {p["uri"]})
        artist = p["key"][len("artist:"):] if (p["key"] or "").startswith("artist:") else None
        mine = {h.get("uri") for h in after if h.get("uri") in in_hist and h.get("uri") not in skip
                and (h.get("uri") == p["uri"] or (artist and artist in _row_artist_keys(h, fetched)))}
        logger.info("taste pick %d (%s): window %+d s, %d history items left out as Kronk's",
                    p["id"], p["key"], end - int(p["ts"]), len(mine))
        out |= mine
    return out


def last_build(path: Path | None = None) -> dict | None:
    with db(path) as con:
        r = con.execute("SELECT v FROM meta WHERE k='last_build'").fetchone()
    return json.loads(r["v"]) if r else None


def _ranked_artists(con: sqlite3.Connection) -> list[dict]:
    """Every learned artist with its score (the build's score plus feedback),
    highest first."""
    fb = feedback_totals(con)
    rows = con.execute("SELECT * FROM artists").fetchall()
    return sorted(({"name": r["name"], "score": round(r["score"] + fb.get("artist:" + r["key"], 0.0), 2),
                    "genres": json.loads(r["genres"]), "genre_source": r["genre_source"]} for r in rows),
                  key=lambda a: a["score"], reverse=True)


def profile(limit: int = 30, path: Path | None = None) -> dict:
    """Top of the learned profile, for GET /music/taste/profile."""
    with db(path) as con:
        arts = _ranked_artists(con)
        stations = con.execute("SELECT name, plays FROM stations ORDER BY plays DESC, name LIMIT 20").fetchall()
    return {"last_build": last_build(path), "artists": arts[:limit], "stations": [dict(r) for r in stations]}


def top_artists(limit: int = 15, path: Path | None = None) -> list[str]:
    """The names of the top `limit` learned artists, in /music/taste/profile's
    order, read through db_readonly (work item M61-step3: the music agent's
    facts read creates nothing). Equal scores order by name, so the same
    database gives the same list. Raises sqlite3.Error as db_readonly does."""
    con = db_readonly(path)
    try:
        arts = _ranked_artists(con)
    finally:
        con.close()
    arts.sort(key=lambda a: (-a["score"], music_resolve.fold(a["name"]), a["name"] or ""))
    return [a["name"] for a in arts if (a["name"] or "").strip()][:limit]


def _next_build_time(now: datetime) -> datetime:
    hh, mm = (int(x) for x in TASTE_BUILD_AT.split(":"))
    nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return nxt if nxt > now else nxt + timedelta(days=1)


_BUILD_LOCK = asyncio.Lock()


async def rebuild(ma, force: bool = True) -> dict | None:
    """One build at a time; with force=False, skip when the profile is fresh."""
    async with _BUILD_LOCK:
        lb = last_build()
        if not force and lb and time.time() - lb["built_at"] < 20 * 3600:
            return None
        return await build_profile(ma)


async def refresh_loop(ma) -> None:
    """Build once at startup if the profile is missing or a day stale, then
    nightly at MUSIC_TASTE_BUILD_AT local time. A failed build keeps the old
    profile and retries at the next slot."""
    await asyncio.sleep(120)                     # let MA and the LLMs settle after a restart
    while True:
        try:
            await rebuild(ma, force=False)
        except Exception as e:
            logger.error("taste profile build failed (keeping the previous one): %s", str(e)[:300])
        now = datetime.now(ZoneInfo(TASTE_TZ))
        await asyncio.sleep(max(60.0, (_next_build_time(now) - now).total_seconds()))


# ── genre picks (MUSIC_TASTE_AGENT_PLAN step 5) ─────────────────────────────
# "Play some deep house" is not a title to search for — MA played an album
# literally called "Some Chill Music". A genre request picks from what this
# household plays, filtered to the genre, and announces the pick.

_FILLER = re.compile(r"^(?:(?:some|a\s+bit\s+of|a\s+little(?:\s+bit\s+of)?|any|more|good|nice|great|"
                     r"something|anything|me|us|play)\s+)+", re.IGNORECASE)
_GENERIC = re.compile(r"(?:\s+|^)(?:music|songs?|tunes|stuff|tracks|vibes?|mix|playlist|please)$", re.IGNORECASE)
GENERIC_WORDS = {"", "music", "something", "anything", "songs", "tunes", "stuff"}

# Enough to recognize a genre request before the learned vocabulary exists.
BUILTIN_GENRES = {
    "ambient", "blues", "bluegrass", "bossa nova", "chillout", "chill", "classical", "country", "dance",
    "deep house", "disco", "downtempo", "drum and bass", "dubstep", "edm", "electronic", "electro swing",
    "folk", "funk", "gospel", "hip hop", "house", "indie", "indie rock", "jazz", "j pop", "k pop", "latin",
    "lofi", "lo fi", "lounge", "metal", "new age", "opera", "pop", "punk", "r and b", "rap", "reggae",
    "rock", "classic rock", "soul", "soundtrack", "synthwave", "techno", "trance", "trip hop", "world",
    "acid jazz", "smooth jazz", "progressive rock", "grunge", "shoegaze", "video game soundtrack",
    # Genres a mapped word sits inside (M46 ruling 2a): "chill" in "chill hop"
    # is not the household's chill. No artist here is tagged with them.
    "chill hop", "chillhop", "lofi hip hop", "jazz hop",
}

RANDOM = __import__("random").Random()


# A genre request that ends in "radio station" asks for something to play,
# not for a title carrying those words: "lo fi chill hop radio station"
# matched no YouTube Music result name, and the reply said the service had
# nothing (M46 fix round 1, F1). A station the sentence names is decided
# before the genre path (main.py, music_resolve.radio_name).
_STATION_WORDS = re.compile(r"\s+(?:radio\s+station|radio|station)s?$", re.IGNORECASE)
_STATION_ONLY = re.compile(r"(?:radio|station)s?", re.IGNORECASE)


def _strip_generic(s: str) -> str:
    prev = None
    while s != prev:
        prev = s
        s = _FILLER.sub("", s).strip()
        s = _GENERIC.sub("", s).strip()
    return s


def genre_phrase(text: str | None) -> str:
    """'some deep house chill music' → 'deep house chill'; 'music' → '';
    'lo fi chill hop radio station' → 'lo fi chill hop'. A trailing
    "radio"/"station" is never stripped to an empty phrase: "music radio"
    stays "music radio", not "play some music"."""
    s = _strip_generic(music_resolve.fold(text))
    if s in GENERIC_WORDS:
        return ""
    t = _strip_generic(_STATION_WORDS.sub("", s).strip())
    return t if t and t not in GENERIC_WORDS and not _STATION_ONLY.fullmatch(t) else s


# ── a stripped request (sprint M23, fix 2) ──────────────────────────────────
# The model can drop the subject: "Play right here, right now, bud. That
# boy's slow." reached /music as query "music", which is "play some music",
# which plays the top of the profile (INVESTIGATION_2026-11-21_cracker_radio.md).
# The user's own sentence (MusicRequest.said) decides whether the request was
# generic. "Play some music" is a feature (Drew, 2026-11-21) and people add
# anything to it ("..., thank you", "... tonight", "... buddy"), so no list
# of fillers can say a sentence is generic. The test is the other way round:
# a sentence is refused only when it holds no word that means music in
# general, anywhere in it (fix round 1 of sprint M23).

# A request verb anywhere in a sentence segment ("can you play ...", "I'm
# cooking, play ..."). A sentence without one is unknown: today's pick.
_SAID_VERB_RE = re.compile(r"\b(?:play|put\s+on|throw\s+on|listen\s+to|shuffle|queue\s+up|spin)\b",
                           re.IGNORECASE)
# Nouns and pronouns that mean "music in general". Any word starting with
# "music" counts too (musics, music's, musical).
SAID_MUSIC_WORDS = frozenset({
    "something", "anything", "everything", "whatever", "stuff", "song", "songs", "tune", "tunes",
    "track", "tracks", "jam", "jams", "mix", "playlist", "playlists", "radio", "station", "album", "albums",
    "record", "records", "library", "sounds", "vibes", "noise", "favorites", "favourites", "usual",
    "more", "again",
})
# Pronouns count only as the thing played: the first word after a request
# verb ("play it", "play that again"). Anywhere else they are chatter:
# "That boy's slow." is the end of a stripped title (capture 1).
SAID_MUSIC_PRONOUNS = frozenset({"that", "it", "this", "one"})
# "some" counts when nothing but these follows it in its sentence ("play
# some", "play some, please"); a request verb followed by nothing but these
# asks for nothing in particular ("Play.").
SAID_FILLER = frozenset({"please", "thanks", "thank", "you", "now", "kronk", "okay", "ok", "um", "uh"})
_SAID_SOME = frozenset({"some", "sum"})


def _said_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("\u2019", "'"))


def _said_music_word(w: str) -> bool:
    """A word for music in general: one starting with "music", or a listed
    word, with or without an apostrophe suffix ("whatever's good", the
    second end-to-end test's finding 1). Pronouns are not read here: "it's"
    is not "it" ("play it's my life")."""
    return w.startswith("music") or w in SAID_MUSIC_WORDS or w.split("'", 1)[0] in SAID_MUSIC_WORDS


def _said_without_room(seg: str, players: list[dict] | None) -> str:
    """The segment without a room or speaker named at its right-hand end
    ("in the Kitchen", "on the Kitchen speaker": the blueprint hand-off's
    suffix), read as the M11 parser reads it (music_resolve._room_clause),
    so "Play in the Kitchen" is a bare verb (the second end-to-end test's
    finding 3)."""
    rc = music_resolve._room_clause(seg.rstrip(music_resolve._TAIL_PUNCT), players or [],
                                    music_resolve.parser_words().room_min_score)
    return rc[0] if rc else seg


def _said_generic(said: str, players: list[dict] | None = None) -> bool:
    """Does the sentence hold a word that means music in general?"""
    if re.search(r"\bsurprise\s+me\b", said, re.IGNORECASE):
        return True
    for seg in re.split(r"[.!?;]+", said):
        if any(_said_music_word(w) for w in _said_words(seg)):
            return True
        seg = _said_without_room(seg, players)
        words = _said_words(seg)
        for i, w in enumerate(words):
            if w in _SAID_SOME and all(x in SAID_FILLER for x in words[i + 1:]):
                return True
        for m in _SAID_VERB_RE.finditer(seg):
            after = _said_words(seg[m.end():])
            if not after or all(x in SAID_FILLER for x in after):
                return True
            if after[0] in SAID_MUSIC_PRONOUNS:
                return True
    return False


def said_request(said: str | None, players: list[dict] | None = None) -> tuple[bool | None, str]:
    """Is the user's own sentence a generic request ("play some music")?

    Read only when music.yaml stripped_request.refuse is on (main.py; off
    by default since fix round 2 of sprint M23).

    (None, "") when there is no sentence or no request verb in it: unknown,
    so the caller keeps today's behaviour. (True, "") when the sentence
    holds a word that means music in general (_said_generic; `players`
    lets it drop a room named at the end first). Otherwise (False, words):
    the sentence named something that did not reach the query, with the
    words after its first request verb, to the end of that sentence, for
    the closest-match lookup."""
    if not (said or "").strip():
        return None, ""
    what = None
    for seg in re.split(r"[.!?;]+", said):
        if (m := _SAID_VERB_RE.search(seg)):
            what = seg[m.end():].strip(" ,:")
            break
    if what is None:
        return None, ""
    if _said_generic(said, players):
        return True, ""
    return False, what


# ── matching a genre phrase (work item M46) ─────────────────────────────────
# One match function serves artist tags, household station names and
# provider result names. The fold is inside it: words after
# music_resolve.fold plus each pair of adjacent words joined, so "lofi" =
# "lo-fi" = "lo fi", "chillhop" = "chill hop", "trip-hop" = "triphop" =
# "trip hop", and "pop" never matches inside "hiphop". Before M46 the tag
# test also took a tag whose words were a subset of the phrase, so "anime
# pop" matched every artist tagged "pop" (Sublime, 2026-11-08), and the
# result-name test compared raw words, so 1 of 10 YouTube Music playlists
# for "lo fi chill hop" passed (INVESTIGATION_2026-11-29_chillhop_queue_end.md).

@functools.lru_cache(maxsize=16384)
def _units(s: str) -> tuple[frozenset[str], tuple[str, ...]]:
    """(the word set with adjacent pairs joined, the words), folded."""
    w = tuple(music_resolve.fold(s).split())
    return frozenset(w) | {a + b for a, b in zip(w, w[1:])}, w


def carries(text: str, phrase: str) -> bool:
    """Does `text` (a tag, a station or playlist name) carry the whole of
    `phrase`? Every word of the phrase must be in the text, alone or joined
    with its neighbour; order is free ("Best J-pop/Anime Songs" carries
    "anime pop"). Compared as sets of folded words plus joined pairs."""
    have, _ = _units(text or "")
    _, words = _units(phrase or "")
    if not words or not have:
        return False
    return all(w in have or (i and words[i - 1] + w in have) or (i + 1 < len(words) and w + words[i + 1] in have)
               for i, w in enumerate(words))


def term_matches(term: str, genre: str) -> bool:
    """Strict: the tag or result name carries the whole term. 'deep house'
    ~ 'Deep-House'; 'chill hop' ~ 'Chillhop'; a broader tag does not match
    a narrower term: 'pop' is not 'anime pop', and 'house' is not 'deep
    house' (53 house artists in this library, decided in M46 with a test).
    A narrower tag still matches a broader term: 'deep house' ~ 'house'."""
    return carries(genre, term)


def station_matches(term: str, station: str) -> bool:
    """A household station either way round: the station carries the term,
    or the term carries the station's name. A station is the household's
    own, named on purpose, so "japanese city pop" reaching City Pop Radio
    is not the "pop" tag fault (M46 ruling 2b)."""
    name = re.sub(r"(?i)\s+radio$", "", station or "")
    return carries(name, term) or carries(term, name)


def genre_terms(phrase: str, taste_doc: dict, vocab: set[str] | None = None) -> list[str]:
    """The phrase first, then the household's meaning of it.

    A mapped word (taste file `genres`) applies when the phrase is the
    word, or holds the word anywhere except inside a longer genre of the
    vocabulary (BUILTIN_GENRES, the mapped words, and `vocab`: the learned
    tags when the caller has them) that the phrase also holds. So "deep
    chill" and "deep house chill" take chill's meaning, and "chill hop",
    "lo fi chill hop" and "chill hop beats" do not: chill hop is a genre
    of its own (M46 ruling 2a). The phrase is first because the caller
    searches only the first two terms: before M46 "chill hop" searched
    "deep house" and "downtempo" and never "chill hop"."""
    phrase = music_resolve.fold(phrase)
    if not phrase:
        return []
    gmap = taste_doc.get("genres") or {}
    known = set(BUILTIN_GENRES) | set(gmap) | set(vocab or ())
    terms = [phrase]
    if phrase in gmap:
        terms += gmap[phrase]
    else:
        for word, meaning in gmap.items():
            if not word or not carries(phrase, word):
                continue
            inside = any(v != word and len(v) > len(word) and carries(v, word) and carries(phrase, v)
                         for v in known)
            if not inside:
                terms += meaning
    return list(dict.fromkeys(t for t in terms if t))


def vocabulary(con: sqlite3.Connection, taste_doc: dict) -> set[str]:
    vocab = set(BUILTIN_GENRES) | set((taste_doc.get("genres") or {}).keys())
    for r in con.execute("SELECT genres FROM artists WHERE genres != '[]'"):
        vocab.update(music_resolve.fold(g) for g in json.loads(r["genres"]))
    return vocab


def is_genre(phrase: str, con: sqlite3.Connection, taste_doc: dict, vocab: set[str] | None = None) -> bool:
    if not phrase:
        return False
    vocab = vocab if vocab is not None else vocabulary(con, taste_doc)
    if phrase in vocab:
        return True
    # every word of the phrase is part of some genre: "deep chill house"
    words = phrase.split()
    return all(any(w in v.split() for v in vocab) for w in words)


class Pick:
    __slots__ = ("kind", "uri", "label", "key", "score", "media_type", "radio_mode", "provider", "name",
                 "source")

    def __init__(self, kind, uri, label, key, score, media_type, radio_mode=False, provider=None, name=None,
                 source="taste"):
        self.kind, self.uri, self.label, self.key, self.score = kind, uri, label, key, score
        self.media_type, self.radio_mode, self.provider = media_type, radio_mode, provider
        self.name = name or label
        self.source = source            # "taste" (the household's own) or "search" (an MA search result)

    def play_data(self) -> dict:
        """play_media service data. An artist known only from Pandora history
        has a pandora://artist URI, which can't seed artist radio — play it
        by name and let MA find it in the library or YouTube Music."""
        mid = self.name if self.kind == "artist" and self.uri.startswith("pandora://") else self.uri
        data = {"media_id": mid, "media_type": self.media_type, "enqueue": music_resolve.PLAY_ENQUEUE}
        if self.radio_mode:
            data["radio_mode"] = True
        return data

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):
        return f"Pick({self.kind} {self.label!r} {self.score:.2f})"


LOVE_BONUS = 2.0
# Artist picks as MA artist radio (a mix seeded on the artist) or as the
# artist's own tracks, shuffled. Radio took 11.3 s to start vs 1.0 s plain
# (measured 2026-10-21, basement Voice PE) — past the voice budget once the
# LLM's ~5 s is added (tenet 12), so plain is the default.
ARTIST_RADIO = os.getenv("MUSIC_GENRE_ARTIST_RADIO", "0") == "1"

# Every household station is a Pandora station: MA stores them with
# provider "library" (all 50 on 2026-11-29), and the stations table keeps
# that, so a station pick is read as Pandora's (M46 ruling 2f).
HOUSEHOLD_STATION_PROVIDER = "pandora"
# A library artist (`library` = 1) plays from the NAS (W_LIBRARY above:
# "it's on the NAS"); "from my library" names it (music_resolve._PROVIDERS).
LIBRARY_PROVIDER = "filesystem_local"


def _uri_provider(uri: str | None) -> str | None:
    """'ytmusic--kGmHoQDn://artist/x' → 'ytmusic'; 'library://…' → None."""
    m = re.match(r"^([a-z_]+)(?:--[^:]*)?://", uri or "")
    return m.group(1) if m and m.group(1) != "library" else None


def local_genre_picks(terms: list[str], con: sqlite3.Connection, taste_doc: dict) -> list[Pick]:
    """Artists tagged with the genre and our own stations named for it. An
    empty `terms` means no genre: the household's top artists.

    An artist with a household station seeded on it (`station` = 1) plays
    that station, not its own library tracks: "chill hop" played Tosca's
    two library tracks and the queue ended (M46 ruling 4b). Its score is
    still the artist's, and so is the feedback key, so the ranking and what
    the household teaches it stay with the artist."""
    fb = feedback_totals(con)
    love, never = taste_doc.get("love") or [], taste_doc.get("never") or []
    # The AI-artist review's block list (M58), put on the doc by the caller
    # from ai_artists.blocked_keys(); taste never writes it to the file.
    blocked = taste_doc.get("blocked") or set()
    stations = list(con.execute("SELECT * FROM stations"))
    seeded = {music_resolve.fold(re.sub(r"(?i)\s+radio$", "", s["name"] or "")): s for s in stations}
    picks: list[Pick] = []
    for r in con.execute("SELECT * FROM artists"):
        genres = json.loads(r["genres"])
        if terms and not any(term_matches(t, g) for t in terms for g in genres):
            continue
        if not r["uri"] or matches_any(r["name"], never) or any(matches_any(g, never) for g in genres):
            continue
        if is_blocked(r["name"], blocked):
            continue
        sc = r["score"] + fb.get("artist:" + r["key"], 0.0)
        if matches_any(r["name"], love):
            sc += LOVE_BONUS
        st = seeded.get(r["key"]) if r["station"] else None
        if st is not None and st["uri"] and not matches_any(st["name"], never) and not is_blocked(st["name"], blocked):
            picks.append(Pick("station", st["uri"], st["name"], "artist:" + r["key"], sc, "radio",
                              provider=HOUSEHOLD_STATION_PROVIDER, name=r["name"]))
            continue
        provider = LIBRARY_PROVIDER if r["library"] else _uri_provider(r["uri"])
        picks.append(Pick("artist", r["uri"], f"{r['name']} radio" if ARTIST_RADIO else r["name"],
                          "artist:" + r["key"], sc, "artist", radio_mode=ARTIST_RADIO, provider=provider,
                          name=r["name"]))
    if terms:
        for r in stations:
            if (not any(station_matches(t, r["name"]) for t in terms) or matches_any(r["name"], never)
                    or is_blocked(r["name"], blocked)):
                continue
            picks.append(Pick("station", r["uri"], r["name"], "uri:" + r["uri"],
                              1.0 + 2.0 * r["plays"] + fb.get("uri:" + r["uri"], 0.0), "radio",
                              provider=HOUSEHOLD_STATION_PROVIDER))
    else:                                             # "play some music": the top of the profile,
        picks = [p for p in picks if p.key.startswith("artist:")]   # its seeded stations included
    return sorted(picks, key=lambda p: p.score, reverse=True)


# Search results rank below anything the household has played or owns
# (a library-only artist scores W_LIBRARY = 0.3): the first live deep house
# request played a stranger's YTM playlist over our own deep house artists
# (2026-10-21). They still serve a genre the household has nothing in.
# M46 kept this (ruling 4a): where artists match only through the
# household's own meaning of a word, the household said what it means. A
# named service is what moves search results up (choose, `provider`).
STATION_BASE  = 0.28     # an existing station found by search
PLAYLIST_BASE = 0.25
SEED_BASE     = 0.15     # a Pandora station that playing would create


def result_provider(it: dict) -> str:
    """The MA provider domain of a search result. A household item comes
    back as provider "library"; where it really plays from is in its
    provider_mappings ("Anime Pop Radio": library, mapped to pandora)."""
    p = (it.get("provider") or "").split("--")[0]
    if p == "library":
        for m in it.get("provider_mappings") or []:
            d = (m.get("provider_domain") or "").split("--")[0] if isinstance(m, dict) else ""
            if d and d != "library":
                return d
    return p


def provider_genre_picks(terms: list[str], results: list[dict | None], con: sqlite3.Connection,
                         taste_doc: dict) -> list[Pick]:
    """Genre playlists and stations from an MA search (YTM, Pandora). Only
    items whose name carries a term (term_matches: the fold, strict) — a
    search result is not a match. A Pandora `seed:` item is a station the
    account doesn't have; playing it creates one, so it ranks below
    everything that already exists. None came back from MA 2.11.0b11 in
    M46's 32 recorded searches (create-station was dropped with the custom
    image); the code stays for an MA that offers them again."""
    fb = feedback_totals(con) if con else {}
    never = taste_doc.get("never") or []
    blocked = taste_doc.get("blocked") or set()     # M58, as in local_genre_picks
    out: dict[str, Pick] = {}
    for res in results:
        for key, mt in (("playlists", "playlist"), ("radio", "radio")):
            for it in (res or {}).get(key) or []:
                uri, name = it.get("uri"), it.get("name") or ""
                if not uri or uri in out or matches_any(name, never) or is_blocked(name, blocked):
                    continue
                if not any(term_matches(t, name) for t in terms):
                    continue
                seed = str(it.get("item_id", "")).startswith("seed:")
                base = SEED_BASE if seed else (STATION_BASE if mt == "radio" else PLAYLIST_BASE)
                out[uri] = Pick("playlist" if mt == "playlist" else "station", uri, name, "uri:" + uri,
                                base + fb.get("uri:" + uri, 0.0), mt, provider=result_provider(it),
                                source="seed" if seed else "search")
    return list(out.values())


def provider_results(results: list[dict | None], provider: str) -> int:
    """How many distinct items `provider`'s searches returned, matched or
    not. Zero is the only "nothing on <service> here" (M46 fix round 1, F1)."""
    return len({it.get("uri") or it.get("name") for res in results for key in ("playlists", "radio")
                for it in (res or {}).get(key) or [] if result_provider(it) == provider})


# ── a named service (M46 scope 5, rulings 2e and 2h) ────────────────────────
# "Search YouTube Music for some chill hop": the service named comes from
# the query's own hint (music_resolve.normalize → Query.provider), else the
# request's segment of the user's sentence, read with the same table
# (music_resolve._PROVIDERS). Code reads it, not a model argument (tenet 5).
SERVICE_NAMES = {"ytmusic": "YouTube Music", "pandora": "Pandora", "spotify": "Spotify",
                 "filesystem_local": "your library"}
_SAID_REQUEST_RE = re.compile(r"\b(?:play|put\s+on|throw\s+on|listen\s+to|shuffle|queue\s+up|spin|search|"
                              r"look\s+for|find|start)\b", re.IGNORECASE)


def said_segment(said: str | None, phrase: str) -> str:
    """The sentence of `said` that holds the request: the first that carries
    the phrase, else the first with a request verb, else "" (a whole messy
    transcript is never read for a service, M14)."""
    segs = [s for s in re.split(r"[.!?;]+", said or "") if s.strip()]
    if phrase:
        for s in segs:
            if carries(s, phrase):
                return s
    return next((s for s in segs if _SAID_REQUEST_RE.search(s)), "")


def named_service(query_provider: str | None, said: str | None, phrase: str) -> str | None:
    """The MA provider domain the request named, or None."""
    if query_provider:
        return query_provider
    seg = said_segment(said, phrase)
    best = None
    for dom, pat in music_resolve._PROVIDERS.items():
        m = re.search(rf"\b{pat}\b", seg, re.IGNORECASE)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), dom)
    return best[1] if best else None


def serves(p: Pick, provider: str | None) -> bool:
    """Is `p` the named service's own? Its playlists and stations, or for
    "my library" its library artists. A seed is never: it creates a
    station, so it stays last even when Pandora is named (ruling 2g)."""
    if not provider or p.source == "seed" or p.provider != provider:
        return False
    return p.kind in ("playlist", "station") or (provider == LIBRARY_PROVIDER and p.kind == "artist")


def rank(picks: list[Pick], provider: str | None = None) -> tuple[list[Pick], int]:
    """One entry per URI (library and search can both find it), in score
    order; with a named service, its picks first, in their own score order.
    Returns the list and how many lead it (0: the service had none)."""
    best: dict[str, Pick] = {}
    for p in picks:
        if p.uri not in best or p.score > best[p.uri].score:
            best[p.uri] = p
    ranked = sorted(best.values(), key=lambda p: p.score, reverse=True)
    lead = [p for p in ranked if serves(p, provider)]
    return lead + [p for p in ranked if not serves(p, provider)], len(lead)


def choose(picks: list[Pick], rng=None, top: int = 3, provider: str | None = None) -> list[Pick]:
    """Order to try: one of the top `top`, weighted by score, then the rest
    in rank order. A DJ that plays the same record every time isn't one.

    With a named service that has picks, the top `top` are its own.
    Otherwise they are the household's own (source "taste") when it has
    any, so a search result never plays first over them: the 2026-10-21
    rule above, which the weighted draw broke once the strict match left
    one household item in a head of three (M46 dev check: "play some anime
    pop" drew a stranger's "anime pop" playlist over Anime Pop Radio, 1.00
    against 0.25, one time in three). Search results lead only when the
    household has nothing for the phrase."""
    ranked, lead = rank(picks, provider)
    if not ranked:
        return []
    rng = rng or RANDOM
    if lead:
        head = ranked[:min(top, lead)]
    else:
        head = [p for p in ranked if p.source == "taste"][:top] or ranked[:top]
    weights = [max(p.score, 0.05) for p in head]
    first = rng.choices(head, weights=weights, k=1)[0]
    return [first] + [p for p in ranked if p is not first]


def record_pick(entity: str, phrase: str, pick: Pick, path: Path | None = None, queue: str | None = None) -> int:
    """`queue`: the MA queue it plays on (the player's `active_queue`), so the
    nightly build can tell its plays from the household's (kronk_pick_rows)."""
    with db(path) as con:
        cur = con.execute("INSERT INTO picks (ts, entity, phrase, key, uri, label, outcome, queue) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (time.time(), entity, phrase, pick.key, pick.uri, pick.label, None, queue))
        return cur.lastrowid


def set_pick_outcome(pick_id: int, outcome: str, delta: float, key: str, path: Path | None = None) -> bool:
    """First outcome wins: a pick the watcher already scored is not scored
    again by a later "not that" (or the other way round)."""
    with db(path) as con:
        if con.execute("UPDATE picks SET outcome=? WHERE id=? AND outcome IS NULL",
                       (outcome, pick_id)).rowcount != 1:
            return False
        con.execute("INSERT INTO feedback VALUES (?,?,?,?)", (key, delta, outcome, time.time()))
    logger.info("taste pick %d %s → %s %+.2f", pick_id, outcome, key, delta)
    return True
