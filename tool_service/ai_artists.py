"""AI-artist review: the store, the night's candidates, and the facts
(work item M58; docs/features/ai-artist-review.md).

Each night the orchestrator's review (orchestrator/ai_artist_review.py)
asks this module, through tool_service's /ai_artists/* routes, for the
artists the house played, gathers facts on each one here (MusicBrainz and
one SearXNG query), decides by code whether the facts show a signal, runs
the artist_check agent on the ones that do, and writes each verdict back
here. /ai-artists lists the suspects; Drew blocks or dismisses each. A
blocked artist is kept out of Kronk's own picks (taste.py reads
blocked_keys()).

Nothing here sends anything to Music Assistant or a player. The only
requests that leave the house carry an artist name: MusicBrainz lookups
(a generic client name, no contact or personal details; Drew, 2026-12-13)
and the SearXNG query.

The store is one SQLite file, AI_ARTISTS_DB (default /data/ai_artists.db:
production data/, dev data/dev/, so the two never share it). Every key is
music_resolve.fold of the artist's name (M58 ruling A2).
"""
import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

try:
    from . import music_resolve
except ImportError:
    import music_resolve

logger = logging.getLogger("tool_service.ai_artists")

AI_ARTISTS_DB = Path(os.getenv("AI_ARTISTS_DB", "/data/ai_artists.db"))

# Verdicts the review writes. likely_ai and unsure go on the page;
# human, no_signal and split do not.
LISTED = ("likely_ai", "unsure")
VERDICTS = ("likely_ai", "unsure", "human", "no_signal", "split")
DECISIONS = ("blocked", "dismissed")

# HA's recorder keeps 10 days by default (M58 criteria, "What exists"); the
# first run reads all of it.
FIRST_RUN_DAYS = 10
# A later run reads from where the last read ended, and never less than a day.
NIGHT_HOURS = 24

# Not artists: what MA reports when it has no artist name.
NOT_ARTISTS = {"", "various artists", "unknown artist", "unknown", "va"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS verdicts (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, verdict TEXT NOT NULL,
    reasons TEXT NOT NULL DEFAULT '[]', sources TEXT NOT NULL DEFAULT '[]',
    facts TEXT NOT NULL DEFAULT '{}', signal TEXT NOT NULL DEFAULT '[]',
    reviewed_at REAL NOT NULL, review_after REAL NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, decision TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS queue (
    key TEXT PRIMARY KEY, name TEXT NOT NULL, first_seen REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, last_outcome TEXT);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL, finished_at REAL,
    status TEXT NOT NULL, history_start REAL, history_end REAL,
    stats TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS guard_switch (
    id INTEGER PRIMARY KEY CHECK (id = 1), on_ INTEGER NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS guard_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, entity TEXT NOT NULL,
    queue_item_id TEXT NOT NULL, uri TEXT NOT NULL, action TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS guard_actions_at ON guard_actions (at);
CREATE TABLE IF NOT EXISTS guard_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, entity TEXT NOT NULL,
    speaker TEXT, title TEXT, artist TEXT, track_uri TEXT, queue_item_id TEXT,
    case_ TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, why TEXT NOT NULL DEFAULT '');
"""


def key_of(name: str | None) -> str:
    return music_resolve.fold(name)


def db(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or AI_ARTISTS_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5)
    con.row_factory = sqlite3.Row
    con.executescript(_SCHEMA)
    return con


def blocked_keys(path: Path | None = None) -> set[str]:
    """The blocked artists' keys, for taste's picks. A missing or unreadable
    store blocks nothing (logged); this never raises and never creates the
    file."""
    path = Path(path or AI_ARTISTS_DB)
    if not path.exists():
        return set()
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return {r[0] for r in con.execute("SELECT key FROM decisions WHERE decision = 'blocked'")}
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning("ai_artists store %s unreadable; no artist blocked from picks: %s", path, e)
        return set()


# ── the night's candidates ──────────────────────────────────────────────────

def history_window(con: sqlite3.Connection, now: float) -> tuple[float, float, bool]:
    """(start, end, first) of the HA history this run reads: from where the
    last successful read ended, at least NIGHT_HOURS back, never more than
    FIRST_RUN_DAYS; the first run reads FIRST_RUN_DAYS."""
    row = con.execute("SELECT MAX(history_end) FROM runs WHERE history_end IS NOT NULL").fetchone()
    floor = now - FIRST_RUN_DAYS * 86400
    if row[0] is None:
        return floor, now, True
    return max(floor, min(row[0], now - NIGHT_HOURS * 3600)), now, False


def played_artists(history: list) -> list[str]:
    """Distinct artist strings from HA's history answer (a list of per-entity
    row lists), keeping only rows Music Assistant played
    (attributes.app_id == "music_assistant": drops the Shields' Crunchyroll
    rows; review B4). First spelling seen wins; keyed by fold."""
    seen: dict[str, str] = {}
    for rows in history or []:
        for row in rows or []:
            attrs = (row or {}).get("attributes") or {}
            if attrs.get("app_id") != "music_assistant":
                continue
            name = str(attrs.get("media_artist") or "").strip()
            k = key_of(name)
            if k in NOT_ARTISTS:
                continue
            seen.setdefault(k, name)
    return list(seen.values())


async def read_history(client: httpx.AsyncClient, ha_url: str, headers: dict,
                       entities: list[str], start: float, end: float) -> list:
    """HA's history for the MA players, every attribute change included
    (significant_changes_only=0: the default drops track changes on a
    player that stays `playing`, 14 artists against 79 in a day, review
    B4). Raises RuntimeError naming the cause."""
    if not entities:
        raise RuntimeError("Home Assistant lists no Music Assistant player")
    s = datetime.fromtimestamp(start, timezone.utc).isoformat()
    e = datetime.fromtimestamp(end, timezone.utc).isoformat()
    try:
        resp = await client.get(f"{ha_url}/api/history/period/{quote(s)}", headers=headers,
                                params={"filter_entity_id": ",".join(entities), "end_time": e,
                                        "significant_changes_only": "0"})
    except httpx.HTTPError as ex:
        raise RuntimeError(f"Home Assistant history unreachable ({type(ex).__name__})")
    if resp.status_code != 200:
        raise RuntimeError(f"Home Assistant history answered HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError:
        raise RuntimeError("Home Assistant history answered with something other than JSON")


def enqueue(con: sqlite3.Connection, names: list[str], now: float, loved: list[str]) -> dict:
    """Queue every played artist the review should look at, and return the
    counts of the rest by why they were skipped: loved, blocked or
    dismissed, or reviewed within its review interval (scope 1)."""
    decided = {r["key"] for r in con.execute("SELECT key FROM decisions")}
    fresh = {r["key"] for r in con.execute("SELECT key FROM verdicts WHERE review_after > ?", (now,))}
    loved_keys = {key_of(n) for n in loved}
    skipped = {"loved": 0, "decided": 0, "reviewed": 0}
    queued = 0
    for name in names:
        k = key_of(name)
        if k in loved_keys:
            skipped["loved"] += 1
        elif k in decided:
            skipped["decided"] += 1
        elif k in fresh:
            skipped["reviewed"] += 1
        else:
            cur = con.execute("INSERT OR IGNORE INTO queue (key, name, first_seen) VALUES (?, ?, ?)",
                              (k, name, now))
            queued += cur.rowcount
    con.commit()
    return {"skipped": skipped, "newly_queued": queued}


def queue_list(con: sqlite3.Connection, now: float, loved: list[str]) -> list[dict]:
    """The queue, fewest attempts first, then oldest. An entry that has
    since been loved, decided or reviewed leaves the queue here."""
    decided = {r["key"] for r in con.execute("SELECT key FROM decisions")}
    fresh = {r["key"] for r in con.execute("SELECT key FROM verdicts WHERE review_after > ?", (now,))}
    loved_keys = {key_of(n) for n in loved}
    out = []
    for r in con.execute("SELECT * FROM queue ORDER BY attempts, first_seen, key"):
        if r["key"] in decided or r["key"] in fresh or r["key"] in loved_keys:
            con.execute("DELETE FROM queue WHERE key = ?", (r["key"],))
            continue
        out.append({"key": r["key"], "name": r["name"], "attempts": r["attempts"],
                    "last_outcome": r["last_outcome"]})
    con.commit()
    return out


# ── writes from the run ─────────────────────────────────────────────────────

def write_verdict(con: sqlite3.Connection, name: str, verdict: str, reasons: list, sources: list,
                  facts: dict, signal: list, review_days: float, now: float) -> str:
    """One artist's verdict, committed at once (a restart loses at most the
    artist in hand); the artist leaves the queue."""
    if verdict not in VERDICTS:
        raise ValueError(f"unknown verdict {verdict!r}")
    k = key_of(name)
    if not k:
        raise ValueError("an artist name with no letters or digits")
    con.execute("INSERT OR REPLACE INTO verdicts (key, name, verdict, reasons, sources, facts, signal, "
                "reviewed_at, review_after) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (k, name, verdict, json.dumps(reasons), json.dumps(sources), json.dumps(facts),
                 json.dumps(signal), now, now + review_days * 86400))
    con.execute("DELETE FROM queue WHERE key = ?", (k,))
    con.commit()
    return k


def note_attempt(con: sqlite3.Connection, name: str, outcome: str, now: float) -> int:
    """An artist the run could not decide (discarded verdict, no verdict, a
    failed source): it stays queued for the next night. Returns its
    attempts so far (the run's give-up limit reads it)."""
    k = key_of(name)
    con.execute("INSERT OR IGNORE INTO queue (key, name, first_seen) VALUES (?, ?, ?)", (k, name, now))
    con.execute("UPDATE queue SET attempts = attempts + 1, last_outcome = ? WHERE key = ?", (outcome, k))
    con.commit()
    return con.execute("SELECT attempts FROM queue WHERE key = ?", (k,)).fetchone()[0]


def queue_parts(con: sqlite3.Connection, parts: list[str], now: float, loved: list[str]) -> list[dict]:
    """The parts of a joined artist string (A1), queued like played artists."""
    enqueue(con, parts, now, loved)
    keys = {key_of(p) for p in parts}
    return [q for q in queue_list(con, now, loved) if q["key"] in keys]


def run_start(con: sqlite3.Connection, now: float) -> int:
    """A new run row. A row still `running` is from a run that never
    finished (the orchestrator restarted): it becomes `interrupted`."""
    con.execute("UPDATE runs SET status = 'interrupted' WHERE status = 'running'")
    cur = con.execute("INSERT INTO runs (started_at, status) VALUES (?, 'running')", (now,))
    con.commit()
    return cur.lastrowid


def run_update(con: sqlite3.Connection, run_id: int, stats: dict, status: str | None = None,
               finished_at: float | None = None, history: tuple[float, float] | None = None) -> None:
    if status is not None and status not in ("running", "done", "failed", "interrupted"):
        raise ValueError(f"unknown run status {status!r}")
    sets, args = ["stats = ?"], [json.dumps(stats)]
    if status is not None:
        sets.append("status = ?"); args.append(status)
    if finished_at is not None:
        sets.append("finished_at = ?"); args.append(finished_at)
    if history is not None:
        sets += ["history_start = ?", "history_end = ?"]; args += list(history)
    con.execute(f"UPDATE runs SET {', '.join(sets)} WHERE id = ?", (*args, run_id))
    con.commit()


# ── the page's data and actions ─────────────────────────────────────────────

def _verdict_row(r: sqlite3.Row) -> dict:
    facts = json.loads(r["facts"] or "{}")
    return {"key": r["key"], "name": r["name"], "verdict": r["verdict"],
            "reasons": json.loads(r["reasons"] or "[]"), "sources": json.loads(r["sources"] or "[]"),
            "signal": json.loads(r["signal"] or "[]"), "reviewed_at": r["reviewed_at"],
            "releases": (facts.get("release_groups") or [])[:12],
            "musicbrainz": facts.get("mbid"), "facts_summary": facts.get("summary")}


def page_data(con: sqlite3.Connection, loved: list[str]) -> dict:
    decided = {r["key"]: dict(r) for r in con.execute("SELECT * FROM decisions")}
    loved_keys = {key_of(n) for n in loved}
    review, blocked = [], []
    for r in con.execute("SELECT * FROM verdicts WHERE verdict IN ('likely_ai', 'unsure') "
                         "ORDER BY verdict = 'unsure', reviewed_at DESC"):
        d = decided.get(r["key"])
        if d is None:
            review.append(_verdict_row(r))
    for k, d in sorted(decided.items(), key=lambda kv: -kv[1]["at"]):
        if d["decision"] != "blocked":
            continue
        v = con.execute("SELECT * FROM verdicts WHERE key = ?", (k,)).fetchone()
        row = _verdict_row(v) if v else {"key": k, "name": d["name"], "reasons": [], "sources": [],
                                          "releases": [], "verdict": None, "signal": []}
        row.update(blocked_at=d["at"], loved=k in loved_keys)
        blocked.append(row)
    run = con.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    last = None
    if run:
        last = {"id": run["id"], "started_at": run["started_at"], "finished_at": run["finished_at"],
                "status": run["status"], "history_start": run["history_start"],
                "history_end": run["history_end"], "stats": json.loads(run["stats"] or "{}")}
    queued = con.execute("SELECT COUNT(*) FROM queue").fetchone()[0]
    dismissed = con.execute("SELECT COUNT(*) FROM decisions WHERE decision = 'dismissed'").fetchone()[0]
    return {"review": review, "blocked": blocked, "last_run": last, "queued": queued,
            "dismissed": dismissed}


def decide(con: sqlite3.Connection, key: str, action: str, now: float) -> dict:
    """Block, Dismiss or Unblock one artist on the page. Unblock moves a
    blocked artist to dismissed (ruling A6). Writes the store only."""
    v = con.execute("SELECT name FROM verdicts WHERE key = ?", (key,)).fetchone()
    d = con.execute("SELECT decision, name FROM decisions WHERE key = ?", (key,)).fetchone()
    if v is None and d is None:
        raise LookupError(f"no reviewed artist with key {key!r}")
    name = v["name"] if v else d["name"]
    if action == "block":
        new = "blocked"
    elif action == "dismiss":
        new = "dismissed"
    elif action == "unblock":
        if d is None or d["decision"] != "blocked":
            raise ValueError(f"{name} is not blocked")
        new = "dismissed"
    else:
        raise ValueError(f"unknown action {action!r}")
    con.execute("INSERT OR REPLACE INTO decisions (key, name, decision, at) VALUES (?, ?, ?, ?)",
                (key, name, new, now))
    con.execute("DELETE FROM queue WHERE key = ?", (key,))
    con.commit()
    return {"key": key, "name": name, "decision": new}


# ── the guard's store (work item M58-step2; ai_guard.py) ───────────────────
# The switch (one row; a missing row is off), the actions counted against
# the cap (thumb-and-skip or skip-only, one row per track acted on or, on
# an instance that only logs, that it would have acted on), and the log the
# page shows. Only set_guard_on writes guard_switch, and only tool_service's
# POST /ai_artists/guard (the page's toggle) calls it.

GUARD_LOG_KEEP = 500          # rows of guard_log kept
GUARD_ACTIONS_KEEP_S = 7 * 86400


def guard_on(con: sqlite3.Connection) -> bool:
    row = con.execute("SELECT on_ FROM guard_switch WHERE id = 1").fetchone()
    return bool(row and row[0])


def guard_on_readonly(path: Path | None = None) -> bool:
    """The switch, read without creating the store or its tables: a missing
    file, table or row is off."""
    path = Path(path or AI_ARTISTS_DB)
    if not path.exists():
        return False
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT on_ FROM guard_switch WHERE id = 1").fetchone()
        finally:
            con.close()
    except sqlite3.Error as e:
        if "no such table" not in str(e):
            logger.warning("ai_artists store %s unreadable; the guard reads off: %s", path, e)
        return False
    return bool(row and row[0])


def set_guard_on(con: sqlite3.Connection, on: bool, now: float) -> bool:
    con.execute("INSERT OR REPLACE INTO guard_switch (id, on_, at) VALUES (1, ?, ?)", (1 if on else 0, now))
    con.commit()
    return bool(on)


def guard_switch_at(con: sqlite3.Connection) -> float | None:
    row = con.execute("SELECT at FROM guard_switch WHERE id = 1").fetchone()
    return row[0] if row else None


def guard_counts(con: sqlite3.Connection, now: float) -> tuple[int, int]:
    """(actions in the last hour, actions in the last 24 hours)."""
    hour = con.execute("SELECT COUNT(*) FROM guard_actions WHERE at > ?", (now - 3600,)).fetchone()[0]
    day = con.execute("SELECT COUNT(*) FROM guard_actions WHERE at > ?", (now - 86400,)).fetchone()[0]
    return hour, day


def guard_seen(con: sqlite3.Connection, queue_item_id: str, uri: str) -> bool:
    return con.execute("SELECT 1 FROM guard_actions WHERE queue_item_id = ? AND uri = ? LIMIT 1",
                       (queue_item_id, uri)).fetchone() is not None


def guard_count_action(con: sqlite3.Connection, now: float, entity: str, queue_item_id: str, uri: str,
                       action: str) -> None:
    """One action against the cap, written before it is attempted: a
    failed attempt counts too (criteria R4)."""
    con.execute("INSERT INTO guard_actions (at, entity, queue_item_id, uri, action) VALUES (?, ?, ?, ?, ?)",
                (now, entity, queue_item_id, uri, action))
    con.execute("DELETE FROM guard_actions WHERE at < ?", (now - GUARD_ACTIONS_KEEP_S,))
    con.commit()


def guard_log(con: sqlite3.Connection, now: float, entity: str, speaker: str | None, title: str | None,
              artist: str | None, track_uri: str | None, queue_item_id: str | None, case: str,
              action: str, outcome: str, why: str) -> int:
    cur = con.execute("INSERT INTO guard_log (at, entity, speaker, title, artist, track_uri, queue_item_id, "
                      "case_, action, outcome, why) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (now, entity, speaker, title, artist, track_uri, queue_item_id, case, action, outcome,
                       why))
    con.execute("DELETE FROM guard_log WHERE id <= ?", (cur.lastrowid - GUARD_LOG_KEEP,))
    con.commit()
    return cur.lastrowid


def guard_log_rows(con: sqlite3.Connection, limit: int = 50) -> list[dict]:
    return [{"at": r["at"], "entity": r["entity"], "speaker": r["speaker"], "title": r["title"],
             "artist": r["artist"], "track_uri": r["track_uri"], "queue_item_id": r["queue_item_id"],
             "case": r["case_"], "action": r["action"], "outcome": r["outcome"], "why": r["why"]}
            for r in con.execute("SELECT * FROM guard_log ORDER BY id DESC LIMIT ?", (limit,))]


# ── MusicBrainz ─────────────────────────────────────────────────────────────
# One client and one limiter for the fact gatherer and the agent's lookup
# tool: MusicBrainz asks for at most one request a second. The client name
# is generic, with no contact or personal details (Drew, 2026-12-13). A 503
# is MusicBrainz's own "busy" answer (zone `global` on the first request the
# build made, M58-build.md): wait its Retry-After, at most MB_RETRY_CAP_S,
# and try again, MB_TRIES times in all.

MB_URL = os.getenv("MUSICBRAINZ_URL", "https://musicbrainz.org/ws/2")
MB_CLIENT_NAME = "kronk-music-check/1.0"
MB_SPACING_S = 1.1
MB_TRIES = 4
MB_RETRY_CAP_S = 5.0
MB_TIMEOUT_S = 15.0
MB_RG_PAGES = 5            # 500 album and EP release groups at most
NO_LABEL_MBID = "157afde4-4bf5-4039-8ad2-5a15acc85176"   # MusicBrainz's "[no label]"
# MusicBrainz tags that mark an artist as AI (coordinator's ruling after the
# build: a fifth signal). Exact names, case-folded.
AI_TAGS = {"ai", "ai-generated"}


class MBError(RuntimeError):
    """A MusicBrainz request failed; str(e) names how."""


class MusicBrainz:
    def __init__(self, base: str = MB_URL, spacing_s: float = MB_SPACING_S,
                 transport: httpx.AsyncBaseTransport | None = None, sleep=asyncio.sleep):
        self.base = base.rstrip("/")
        self.spacing_s = spacing_s
        self.transport = transport
        self._sleep = sleep
        self._lock: asyncio.Lock | None = None
        self._last = 0.0
        self.requests = 0
        self.busy = 0          # 503 answers seen

    def _the_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def get(self, path: str, **params) -> dict | None:
        """GET <base>/<path>?fmt=json&...: the JSON, or None on 404."""
        params["fmt"] = "json"
        for attempt in range(MB_TRIES):
            async with self._the_lock():
                wait = self._last + self.spacing_s - time.monotonic()
                if wait > 0:
                    await self._sleep(wait)
                try:
                    async with httpx.AsyncClient(timeout=MB_TIMEOUT_S, transport=self.transport,
                                                 headers={"User-Agent": MB_CLIENT_NAME,
                                                          "Accept": "application/json"}) as c:
                        resp = await c.get(f"{self.base}/{path}", params=params)
                except httpx.HTTPError as e:
                    raise MBError(f"MusicBrainz unreachable ({type(e).__name__})")
                finally:
                    self._last = time.monotonic()
                    self.requests += 1
            if resp.status_code == 503:
                self.busy += 1
                try:
                    retry = float(resp.headers.get("retry-after", "1"))
                except ValueError:
                    retry = 1.0
                if attempt + 1 < MB_TRIES:
                    await self._sleep(min(max(retry, 1.0), MB_RETRY_CAP_S))
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code != 200:
                raise MBError(f"MusicBrainz answered HTTP {resp.status_code}")
            try:
                return resp.json()
            except ValueError:
                raise MBError("MusicBrainz answered with something other than JSON")
        raise MBError(f"MusicBrainz busy (HTTP 503) {MB_TRIES} times in a row")


MB = MusicBrainz()


def _lucene_phrase(name: str) -> str:
    return '"' + re.sub(r'([\\"])', r"\\\1", name) + '"'


def _exact(artist: dict, k: str) -> bool:
    if key_of(artist.get("name")) == k:
        return True
    return any(key_of(a.get("name")) == k for a in artist.get("aliases") or [])


async def mb_search(mb: MusicBrainz, name: str) -> tuple[list[dict], int]:
    """(exact matches by name or alias, in MusicBrainz's score order, the
    search's total count)."""
    data = await mb.get("artist", query=f"artist:{_lucene_phrase(name)}", limit=25) or {}
    k = key_of(name)
    return [a for a in data.get("artists") or [] if _exact(a, k)], int(data.get("count") or 0)


def _parse_date(s: str | None) -> tuple[date | None, str]:
    """(date, precision) of a MusicBrainz date: day, month or year."""
    s = (s or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s), "day"
        if re.fullmatch(r"\d{4}-\d{2}", s):
            return date.fromisoformat(s + "-01"), "month"
        if re.fullmatch(r"\d{4}", s):
            return date(int(s), 1, 1), "year"
    except ValueError:
        pass
    return None, ""


def month_year(d: date) -> str:
    return d.strftime("%B %Y")


def kept_release_group(rg: dict) -> bool:
    """Albums and EPs; compilations and live albums left out (scope 2)."""
    if (rg.get("primary-type") or "") not in ("Album", "EP"):
        return False
    return not ({"Compilation", "Live"} & set(rg.get("secondary-types") or []))


def release_stats(groups: list[dict], today: date, window_days: int = 60,
                  recent_days: int = 90) -> dict:
    """The figures of scope 2 from kept release groups: total, released in
    the last `recent_days`, the most in any `window_days` (with the window's
    first and last dates), and the first appearance. Year-only dates count
    in the total and the first appearance, never in a window."""
    dated = []
    first, first_raw = None, None
    for g in groups:
        d, prec = _parse_date(g.get("first-release-date"))
        if d is None:
            continue
        if first is None or d < first:
            first, first_raw = d, g.get("first-release-date").strip()
        if prec in ("day", "month"):
            dated.append(d)
    dated.sort()
    best, best_span = 0, None
    j = 0
    for i, d in enumerate(dated):
        if j < i:
            j = i
        while j + 1 < len(dated) and (dated[j + 1] - d).days < window_days:
            j += 1
        n = j - i + 1
        if n > best:
            best, best_span = n, (d, dated[j])
    recent = sum(1 for d in dated if 0 <= (today - d).days <= recent_days)
    return {"total": len(groups), "recent": recent, "burst": best,
            "burst_from": best_span[0].isoformat() if best_span else None,
            "burst_to": best_span[1].isoformat() if best_span else None,
            "first": first_raw,
            "first_months": ((today.year - first.year) * 12 + today.month - first.month) if first else None,
            "window_days": window_days, "recent_days": recent_days}


async def mb_artist_facts(mb: MusicBrainz, mbid: str, today: date) -> dict:
    """What MusicBrainz holds on one artist: its kept release groups and
    their figures, its links, tags and labels."""
    art = await mb.get(f"artist/{mbid}", inc="url-rels+tags") or {}
    groups, offset = [], 0
    for _ in range(MB_RG_PAGES):
        page = await mb.get("release-group", artist=mbid, type="album|ep", limit=100, offset=offset) or {}
        batch = page.get("release-groups") or []
        groups += [g for g in batch if kept_release_group(g)]
        offset += len(batch)
        if not batch or offset >= int(page.get("release-group-count") or 0):
            break
    rels = await mb.get("release", artist=mbid, inc="labels", limit=100) or {}
    labels = sorted({(li.get("label") or {}).get("name") for r in rels.get("releases") or []
                     for li in r.get("label-info") or []
                     if (li.get("label") or {}).get("id") not in (None, NO_LABEL_MBID)
                     and (li.get("label") or {}).get("name")})
    links = [{"type": r.get("type"), "url": (r.get("url") or {}).get("resource")}
             for r in art.get("relations") or [] if (r.get("url") or {}).get("resource")]
    groups.sort(key=lambda g: g.get("first-release-date") or "", reverse=True)
    tags = [t["name"] for t in sorted(art.get("tags") or [], key=lambda t: -int(t.get("count") or 0))]
    ai_tags = [t for t in tags if t.casefold() in AI_TAGS]
    shown = tags[:8] + [t for t in ai_tags if t not in tags[:8]]
    return {
        "mbid": mbid, "type": art.get("type"), "country": art.get("country"),
        "disambiguation": art.get("disambiguation") or "",
        "begin": (art.get("life-span") or {}).get("begin"),
        "tags": shown, "ai_tags": ai_tags,
        "links": links, "labels": labels,
        "release_groups": [{"date": g.get("first-release-date") or "", "title": g.get("title") or "",
                            "type": g.get("primary-type") or ""} for g in groups],
        "stats": release_stats(groups, today),
        "releases_seen": len(rels.get("releases") or []),
    }


# ── the web search ──────────────────────────────────────────────────────────

SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8080")
SEARCH_RESULTS = 8
# A snippet that names AI generation (scope 3), when it also names the artist.
# Phrases that call an act AI, not phrases about AI near an act: "AI music
# video for Awake by Tycho" and "a Tycho-inspired AI mix" are fans' work and
# say nothing about Tycho (the build's first sheet, M58-build.md).
AI_WORDS = re.compile(
    r"\bAI[- ](?:generated[- ]|created[- ]|made[- ])?(?:artist|artists|band|bands|singer|act|musician|project|group)\b"
    r"|\b(?:is|are|was|were) (?:an? |entirely |fully )?AI\b"
    r"|\bfake (?:artist|band|musician)s?\b|\bsynthetic (?:artist|band|musician)s?\b"
    r"|\bnot (?:a )?real (?:artist|band|person|musician)\b"
    r"|\b(?:made|generated|created) (?:entirely |fully |partially |fully or partially )?(?:with|by|using) "
    r"(?:Suno|Udio|generative AI)\b"
    r"|\bAI[- ]persona\b", re.IGNORECASE)


_WORD_RE = re.compile(r"\w+|&")


def names_artist(text: str, name: str) -> bool:
    """Whether `text` names the artist: its folded name occurs as whole
    words, at least once not running straight on into a capitalised word.
    "Bitter Sweet Symphony" is a song title, not the duo Bitter:Sweet (the
    dev night's one flag, M58 fix round 1); "Bitter Sweet is an AI act",
    "Bitter Sweet: AI band" and "Bitter Sweet." still name it. A headline
    in title case ("Is Cain Walker Real or AI?") counts only where the
    title or the snippet also names the act some other way."""
    want = key_of(name).split()
    if not want:
        return False
    words: list[tuple[str, int]] = []        # (folded word, index of its raw match)
    raw = list(_WORD_RE.finditer(text))
    for i, m in enumerate(raw):
        words += [(w, i) for w in key_of(m.group(0)).split()]      # "&" folds to "and"
    n = len(want)
    for j in range(len(words) - n + 1):
        if [w for w, _ in words[j:j + n]] != want:
            continue
        last = words[j + n - 1][1]
        if last + 1 < len(raw):
            nxt = raw[last + 1]
            if not text[raw[last].end():nxt.start()].strip() and nxt.group(0)[0].isupper():
                continue                     # runs on into a title: "Bitter Sweet Symphony"
        return True
    return False


async def web_search(client: httpx.AsyncClient, name: str) -> dict:
    """One SearXNG query for reports of AI generation. Raises RuntimeError
    naming the cause when SearXNG fails or every engine was unavailable."""
    q = f'"{name}" AI generated music'
    try:
        resp = await client.get(f"{SEARXNG_URL}/search",
                                params={"q": q, "format": "json", "categories": "general", "language": "en"})
    except httpx.HTTPError as e:
        raise RuntimeError(f"SearXNG unreachable ({type(e).__name__})")
    if resp.status_code != 200:
        raise RuntimeError(f"SearXNG answered HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError("SearXNG answered with something other than JSON")
    raw = data.get("results") or []
    unresponsive = sorted({f"{u[0]}: {u[1]}" for u in data.get("unresponsive_engines") or [] if u})
    if not raw and unresponsive:
        raise RuntimeError(f"SearXNG had no engine answer ({'; '.join(unresponsive)[:200]})")
    results = []
    for r in raw[:SEARCH_RESULTS]:
        title, snippet, url = r.get("title") or "", r.get("content") or "", r.get("url") or ""
        both = f"{title} {snippet}"
        results.append({"title": title, "url": url, "snippet": snippet,
                        "ai": bool(AI_WORDS.search(both)) and (names_artist(title, name)
                                                               or names_artist(snippet, name))})
    return {"query": q, "results": results, "unresponsive": unresponsive}


# ── the fact sheet ──────────────────────────────────────────────────────────

SPLIT_RE = re.compile(r"\s+&\s+|\s*,\s*|\s+feat\.?\s+|\s+ft\.?\s+|\s+x\s+|\s*/\s*", re.IGNORECASE)


def split_parts(name: str) -> list[str]:
    """The parts of a joined artist string, or [] when it joins nothing (A1)."""
    parts = [p.strip() for p in SPLIT_RE.split(name) if p and p.strip()]
    return parts if len(parts) > 1 else []


def _when(iso: str | None) -> str:
    d, prec = _parse_date(iso)
    if d is None:
        return "unknown"
    if prec == "year":
        return f"{iso} ({d.year})"
    return f"{iso} ({month_year(d)})"


def render_sheet(f: dict) -> str:
    """The fact sheet as the agent reads it. Dates are written both as ISO
    and as "Month YYYY" and windows as numbers, so a reason quoting the
    sheet passes the verdict check (scope 5)."""
    out = [f'Artist as played: "{f["name"]}"']
    mb = f.get("musicbrainz")
    if f.get("mb_error"):
        out.append(f"MusicBrainz: lookup failed ({f['mb_error']}).")
    elif not mb:
        out.append(f'MusicBrainz: no artist named exactly "{f["name"]}" '
                   f"({f.get('mb_search_count', 0)} search results, none an exact name or alias match).")
    else:
        n = f["mb_matches"]
        desc = ", ".join(x for x in (mb.get("type"), mb.get("country"),
                                     f'"{mb["disambiguation"]}"' if mb.get("disambiguation") else None,
                                     f"began {mb['begin']}" if mb.get("begin") else None) if x)
        out.append(f"MusicBrainz: {n} exact match{'es' if n != 1 else ''} for the name; facts below are for "
                   f"MBID {mb['mbid']}{f' ({desc})' if desc else ''}, https://musicbrainz.org/artist/{mb['mbid']}")
        for c in f.get("mb_others") or []:
            out.append(f"  Other artist with this name: MBID {c['mbid']} "
                       f"({c.get('disambiguation') or 'no disambiguation'})")
        s = mb["stats"]
        out.append(f"Albums and EPs on MusicBrainz (singles, compilations and live albums left out): {s['total']}.")
        out.append(f"First appearance: {_when(s['first'])}"
                   + (f", {s['first_months']} months ago." if s["first_months"] is not None else "."))
        out.append(f"Released in the last {s['recent_days']} days: {s['recent']}.")
        if s["burst"]:
            out.append(f"Most released in any {s['window_days']} days: {s['burst']}, "
                       f"from {_when(s['burst_from'])} to {_when(s['burst_to'])}.")
        else:
            out.append(f"Most released in any {s['window_days']} days: 0 (no dated album or EP).")
        groups = mb["release_groups"]
        if groups:
            out.append(f"Albums and EPs, newest first ({min(len(groups), 25)} of {len(groups)} shown):")
            out += [f"- {_when(g['date'])} {g['type']} \"{g['title']}\"" for g in groups[:25]]
        out.append("Labels on its releases: " + (", ".join(mb["labels"][:10]) if mb["labels"] else "none listed") + ".")
        if mb["tags"]:
            out.append("MusicBrainz tags: " + ", ".join(mb["tags"]) + ".")
        if mb["links"]:
            out.append("Links on MusicBrainz:")
            out += [f"- {l['type']}: {l['url']}" for l in mb["links"][:15]]
    if f.get("absences"):
        out.append("Absent: " + "; ".join(f["absences"]) + ".")
    ws = f.get("web")
    if f.get("web_error"):
        out.append(f"Web search: failed ({f['web_error']}).")
    elif ws is not None:
        out.append(f"Web search for {ws['query']}: {len(ws['results'])} results"
                   + (f" ({sum(r['ai'] for r in ws['results'])} name the artist and AI generation)"
                      if ws["results"] else "") + ".")
        for r in ws["results"]:
            out.append(f"- [{r['title']}]({r['url']})" + (" [names AI generation]" if r["ai"] else ""))
            if r["snippet"]:
                out.append(f"  {r['snippet'][:400]}")
    return "\n".join(out)


def absences(mb: dict | None) -> list[str]:
    if mb is None:
        return ["no MusicBrainz entry"]
    out = []
    if not mb["labels"]:
        out.append("no label on any MusicBrainz release")
    if not any(l["type"] in ("wikipedia", "wikidata") for l in mb["links"]):
        out.append("no Wikipedia or Wikidata link on MusicBrainz")
    if not mb["release_groups"]:
        out.append("no album or EP on MusicBrainz")
    return out


async def gather_facts(name: str, mb: MusicBrainz | None = None, client: httpx.AsyncClient | None = None,
                       today: date | None = None, search: bool = True) -> dict:
    """Every fact the review uses for one artist, by code (scope 2). Never
    raises: a failed source is named in mb_error / web_error, and the run
    leaves an artist with a failed source for the next night. When the
    whole string has no exact MusicBrainz artist and joins several names,
    `split` lists them (A1) and the web search is skipped."""
    mb = mb or MB
    today = today or datetime.now(timezone.utc).date()
    t0 = time.monotonic()
    req0, busy0 = mb.requests, mb.busy
    f: dict = {"name": name, "key": key_of(name), "musicbrainz": None, "mb_matches": 0,
               "mb_others": [], "split": [], "absences": [], "web": None}
    try:
        matches, count = await mb_search(mb, name)
        f["mb_matches"], f["mb_search_count"] = len(matches), count
        if not matches and split_parts(name):
            f["split"] = split_parts(name)
            f["ms"] = round((time.monotonic() - t0) * 1000)
            return f
        if matches:
            f["musicbrainz"] = await mb_artist_facts(mb, matches[0]["id"], today)
            f["mb_others"] = [{"mbid": a["id"], "disambiguation": a.get("disambiguation") or ""}
                              for a in matches[1:6]]
    except MBError as e:
        f["mb_error"] = str(e)
    f["mb_ms"] = round((time.monotonic() - t0) * 1000)
    # Requests and "busy" answers while this sheet was gathered (the agent's
    # lookups share the limiter, so a count can include one of theirs).
    f["mb_requests"], f["mb_busy"] = mb.requests - req0, mb.busy - busy0
    if "mb_error" not in f:
        f["absences"] = absences(f["musicbrainz"])
    if search:
        t1 = time.monotonic()
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=15) as c:
                    f["web"] = await web_search(c, name)
            else:
                f["web"] = await web_search(client, name)
        except RuntimeError as e:
            f["web_error"] = str(e)
        f["web_ms"] = round((time.monotonic() - t1) * 1000)
    f["ms"] = round((time.monotonic() - t0) * 1000)
    f["sheet"] = render_sheet(f)
    return f


async def lookup_text(mb: MusicBrainz, name: str | None = None, mbid: str | None = None,
                      today: date | None = None) -> str:
    """The agent's MusicBrainz lookup: by MBID, that artist's sheet; by
    name, the artists MusicBrainz has under it with their disambiguation."""
    today = today or datetime.now(timezone.utc).date()
    if mbid:
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", mbid):
            raise ValueError(f"{mbid!r} is not a MusicBrainz id")
        facts = await mb_artist_facts(mb, mbid, today)
        f = {"name": f"MBID {mbid}", "musicbrainz": facts, "mb_matches": 1, "absences": absences(facts)}
        return render_sheet(f)
    if not (name or "").strip():
        raise ValueError("give a name or an mbid")
    data = await mb.get("artist", query=f"artist:{_lucene_phrase(name.strip())}", limit=10) or {}
    rows = data.get("artists") or []
    if not rows:
        return f'MusicBrainz has no artist matching "{name}".'
    lines = [f'MusicBrainz artists for "{name}" ({data.get("count", len(rows))} results, top {len(rows)}):']
    for a in rows:
        desc = ", ".join(x for x in (a.get("type"), a.get("country"), a.get("disambiguation"),
                                     f"began {(a.get('life-span') or {}).get('begin')}"
                                     if (a.get("life-span") or {}).get("begin") else None) if x)
        lines.append(f"- {a.get('name')}: MBID {a['id']}" + (f" ({desc})" if desc else ""))
    return "\n".join(lines)
