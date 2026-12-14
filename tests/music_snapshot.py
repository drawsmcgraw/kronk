"""A recorded snapshot of Music Assistant and Home Assistant reads, for
offline music tests (sprint M11).

tests/fixtures/music_snapshot.json holds what the real services answered on
the day it was recorded (scripts/music_snapshot_record.py, reads only):

  players   the Music Assistant players HA listed (the /music template)
  genres    the genre tags in the household's taste DB (no artist names)
  taste     the household's music_taste.yaml
  ma        Music Assistant read commands -> trimmed results, keyed by
            key(command, args)

Tests replay it: `Replay` stands in for tool_service.main.ma_command and
answers only what was recorded. A read the snapshot does not hold raises
MAError("not in snapshot"), which the code under test treats as Music
Assistant being unreachable, and the call is listed in `Replay.missing`, so
a test that needs it fails loudly instead of passing on a guess.

Nothing here reaches the network.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "music_snapshot.json"

# Moved to tool_service/corpus_check.py in sprint M21 step 2 (live_args and
# spoken_player in M61), so the /settings page's corpus check runs the same
# code as the test suite; the names stay importable from here.
from tool_service.corpus_check import (  # noqa: E402,F401
    DEFAULT_PLAYER, DEVICE_IDS, ORIGIN_KEYS, READ_COMMANDS, Replay, WriteRefused, _FirstPick,
    key, live_args, offline_env, origin_of, players_answer, resolve_row, seed_taste, spoken_player,
)


def _trim_item(it: dict) -> dict:
    """The fields the resolver, the station lookup and the genre picks read."""
    out = {k: it[k] for k in ("uri", "name", "media_type", "provider", "item_id") if k in it}
    if it.get("provider_mappings"):
        out["provider_mappings"] = [{"provider_domain": m.get("provider_domain")}
                                    for m in it["provider_mappings"] if isinstance(m, dict)]
    if it.get("artists"):
        out["artists"] = [{"name": a.get("name")} for a in it["artists"] if isinstance(a, dict)]
    return out


def trim(result):
    if isinstance(result, list):
        return [_trim_item(x) if isinstance(x, dict) else x for x in result]
    if isinstance(result, dict):
        if "uri" in result:                       # one item (music/item_by_name)
            return _trim_item(result)
        return {k: (trim(v) if isinstance(v, list) else v) for k, v in result.items()
                if k in ("artists", "albums", "tracks", "playlists", "radio", "items", "count", "total")}
    return result


def load() -> dict:
    return json.loads(FIXTURE.read_text())


def corpus_rows() -> list[dict]:
    path = Path(__file__).resolve().parent / "voice_corpus.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def genres_from_db(path: Path) -> list[str]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        out = set()
        for (g,) in con.execute("SELECT genres FROM artists WHERE genres != '[]'"):
            out.update(x for x in json.loads(g) if isinstance(x, str))
        return sorted(out)
    finally:
        con.close()
