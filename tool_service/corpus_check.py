"""The voice corpus's offline music layer, as one module for the test suite
and the running service (sprint M21 step 2, criterion 12; the resolver
layer since M61).

The resolver layer runs every named play_music row of
tests/voice_corpus.jsonl through POST /music's own code (main.play_music)
offline: Music Assistant and Home Assistant replayed from
tests/fixtures/music_snapshot.json, dry run on, every HA service call
refused. The request is what the music agent sends: the row's item as the
query, its type and kind, the sentence as `said`, the origin, and the
candidate round on (`candidates`, the orchestrator's MAX_CANDIDATES). A row
passes when /music would play the row's expected item ("played"), or
answers undecided with the expected item among the ranked candidates it
offers ("candidate"). A row tagged no-such-item passes when nothing plays
("not_found"). Since work item M61-step2 only an exact match plays
(music_resolve.exact_match): an exact row is "played", any other row
passes as "candidate" when its item is among the ranked candidates (at
most 8, no score floor). On the /settings check a row whose reads the
snapshot lacks is "not_judged" (ok None), never failing (M61 step 1 test
ruling S1). Where it plays is not this layer's question (the live pin,
tests/test_music_live_pin.py, holds that): the row's player is left out.
Genre and "another" rows go the genre plan, not the resolver, and are not
in this layer.

Until M61 this module ran the M11 sentence parser and decision order
(retired). It lives in tool_service so the /settings page can run the same
check against a candidate music.yaml before a save; the test suite imports
it from here (tests/music_snapshot.py re-exports it), so the check the
page runs is the check the suite runs.

In the service, the check runs in a child process (`python corpus_check.py`
with a JSON request on stdin, run by main's POST /config/corpus): it
patches module globals of main and taste, which must never happen inside
the live service, and the child blocks every socket before it imports
anything, so the run reaches no network and plays nothing. The image
carries the corpus and the snapshot at /app/corpus/ (Dockerfile, from the
repo's tests/ at the same commit).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# Music Assistant commands that only read. The recorder refuses any other
# command, and so does Replay.
READ_COMMANDS = frozenset({
    "music/search", "music/item_by_name",
    "music/radios/library_items", "music/playlists/library_items",
    "music/albums/library_items", "music/artists/library_items", "music/tracks/library_items",
    "player_queues/get",      # the station of a queue (work item M60)
    # GET /music/facts (work item M61-step3); the resolver never sends them.
    "music/recently_played_items", "providers", "config/providers",
    "tasks/get",              # POST /music/refresh (work item M61-step4); never the resolver's
})

# The satellites (scripts/voice_replay.py DEVICES): HA device id and the key
# of their Music Assistant player ('up' + MAC), which is what the players
# template answers as origin_key for that device.
DEVICE_IDS = {
    "kitchen_pe": "e0949788663255952ce7778975527882",
    "office_sat1": "ac6dd1f1c8cf1d229cda0f42224a2013",
    "basement_pe": "1b6bd3b03f90e52f08dd98dca41eac82",
}
ORIGIN_KEYS = {
    "e0949788663255952ce7778975527882": "up20f83b0ac919",
    "ac6dd1f1c8cf1d229cda0f42224a2013": "up14c19fd8d1bc",
    "1b6bd3b03f90e52f08dd98dca41eac82": "up20f83b0ab117",
}
# MUSIC_DEFAULT_PLAYER on the dev path (.env.dev): the office speaker.
DEFAULT_PLAYER = "media_player.satellite1_d8d1bc"

# How many ranked candidates the music agent asks /music for
# (orchestrator/tools.py MAX_CANDIDATES).
CANDIDATES = 8


def _modules():
    """(main, taste, music_resolve, config_loader): package imports in tests,
    flat in the image."""
    try:
        from . import config_loader, main, music_resolve, taste
    except ImportError:
        import config_loader
        import main
        import music_resolve
        import taste
    return main, taste, music_resolve, config_loader


def key(command: str, args: dict) -> str:
    return json.dumps([command, {k: v for k, v in args.items() if not k.startswith("_")}],
                      sort_keys=True, ensure_ascii=False)


class Replay:
    """ma_command stand-in that answers from the snapshot."""

    def __init__(self, snap: dict, error_cls):
        self.ma = snap["ma"]
        self.error_cls = error_cls
        self.calls: list[tuple[str, dict]] = []
        self.missing: list[str] = []

    async def __call__(self, command: str, _timeout: float = 20, **args):
        assert command in READ_COMMANDS, f"not a read command: {command}"
        self.calls.append((command, args))
        k = key(command, args)
        if k not in self.ma:
            self.missing.append(k)
            raise self.error_cls("not in snapshot")
        v = self.ma[k]
        if isinstance(v, dict) and set(v) == {"__error__"}:
            raise self.error_cls(v["__error__"])
        return json.loads(json.dumps(v))           # a fresh copy: callers mutate results


_DEVICE_RE = re.compile(r"device_attr\('([0-9a-f]{32})'")


def players_answer(snap: dict, template: str) -> dict:
    """What HA's /api/template answers for tool_service's players template."""
    m = _DEVICE_RE.search(template or "")
    return {"players": snap["players"], "origin_key": ORIGIN_KEYS.get(m.group(1), "") if m else ""}


def seed_taste(db_path: Path, snap: dict) -> None:
    """A taste DB whose genre vocabulary is the household's, with no artist
    that can be picked (uri NULL) and no stations: genre picks come from the
    recorded searches only."""
    _, taste, _, _ = _modules()
    con = taste.db(db_path)
    with con:
        con.execute("INSERT INTO artists (key, name, uri, genres, genre_source, history, station, library, score)"
                    " VALUES ('artist:vocabulary', 'vocabulary', NULL, ?, 'fixture', 0, 0, 0, 0)",
                    (json.dumps(snap["genres"]),))
    con.close()


def origin_of(row: dict) -> tuple[str | None, str | None]:
    """(origin_area, origin_device) for a corpus row."""
    o = row.get("origin") or {}
    return o.get("area"), DEVICE_IDS.get(o.get("device") or "")


class _FirstPick:
    """Deterministic genre pick: always the top of the list."""
    @staticmethod
    def choices(head, weights, k):
        return [head[0]]


class WriteRefused(AssertionError):
    """Code under an offline snapshot env tried to change a player or MA."""


def offline_env(snap: dict, tmp: Path, ma=None):
    """Context manager: tool_service.main wired to the snapshot. HA answers
    only the players template (a state read or any other POST fails the
    test: under MUSIC_DRY_RUN nothing reads player state), MUSIC_DRY_RUN is
    on, every HA service call raises WriteRefused, Music Assistant is the
    Replay (or `ma`), the taste DB and file are temporary copies seeded from
    the snapshot, and the genre pick is deterministic. Yields the Replay."""
    from contextlib import ExitStack, contextmanager
    from unittest.mock import patch

    ts, taste, _, _ = _modules()

    @contextmanager
    def cm():
        replay = ma or Replay(snap, ts.MAError)
        tmp.mkdir(parents=True, exist_ok=True)
        dbp = tmp / "taste.db"
        if dbp.exists():
            dbp.unlink()
        seed_taste(dbp, snap)
        tf_path = tmp / "taste.yaml"
        tf_path.write_text(snap["taste"])
        tf = taste.TasteFile(tf_path)

        class _Resp:
            def __init__(self, body, status_code=200):
                self._body, self.status_code, self.text = body, status_code, json.dumps(body)

            def json(self):
                return self._body

        class FakeHA:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None, **kw):
                assert url.endswith("/api/template"), f"unexpected HA POST {url}"
                return _Resp(players_answer(snap, (json or {}).get("template", "")))

            async def get(self, url, headers=None, **kw):
                raise WriteRefused(f"unexpected HA read {url} under dry run")

        async def refuse(*a, **kw):
            raise WriteRefused(f"HA service call under an offline snapshot env: {a}")

        with ExitStack() as st:
            st.enter_context(patch.object(ts.httpx, "AsyncClient", FakeHA))
            st.enter_context(patch.object(ts, "ha_call_service", new=refuse))
            st.enter_context(patch.object(ts, "ma_command", new=replay))
            st.enter_context(patch.object(ts, "HA_TOKEN", "snapshot"))
            st.enter_context(patch.object(ts, "MUSIC_DRY_RUN", True))
            st.enter_context(patch.object(ts, "MUSIC_DEFAULT_PLAYER", DEFAULT_PLAYER))
            st.enter_context(patch.object(taste, "TASTE_DB", dbp))
            st.enter_context(patch.object(taste, "TASTE", tf))
            st.enter_context(patch.object(taste, "RANDOM", _FirstPick))
            ts._LAST_PICKS.clear()
            yield replay

    return cm()


def spoken_player(row: dict, snap: dict) -> str | None:
    """The speaker or room a model would pass as play_music's `player`, from
    the row's expected target."""
    p = row["expect"].get("player") or "origin"
    if p == "origin":
        return None
    kind, _, val = p.partition(":")
    if kind == "area":
        return val.lower()
    if kind == "entity":
        return next((x["name"] for x in snap["players"] if x["entity_id"] == val), val)
    return val


def live_args(row: dict, snap: dict) -> dict | None:
    """A deterministic stand-in for the model's play_music arguments, built
    from the row's expectations, plus what the orchestrator adds (said,
    origin). None when the row names nothing to play."""
    e = row["expect"]
    if e.get("tool") != "play_music" or not e.get("name"):
        return None
    query = e["name"] + (f" by {e['artist']}" if e.get("artist") else "")
    body = {"query": query, "said": row["text"]}
    if e.get("media_type"):
        body["media_type"] = e["media_type"]
    if e.get("kind") in ("named", "genre", "another"):
        body["kind"] = e["kind"]
    if e.get("shuffle"):
        body["shuffle"] = True
    if (p := spoken_player(row, snap)):
        body["player"] = p
    area, device = origin_of(row)
    if area:
        body["origin_area"] = area
    if device:
        body["origin_device"] = device
    return body


# ── the resolver layer ───────────────────────────────────────────────────────

def in_layer(row: dict) -> bool:
    """A named play_music row with an item to resolve."""
    e = row["expect"]
    return e.get("tool") == "play_music" and e.get("kind") == "named" and bool(e.get("name"))


def resolver_args(row: dict, snap: dict, said: str | None = None) -> dict:
    """The music agent's request for a row: live_args without the player,
    with the candidate round on, and `said` (the sentence the orchestrator
    hands on) in place of the row's text when given."""
    body = live_args({**row, "text": row["text"] if said is None else said}, snap)
    body.pop("player", None)
    body["candidates"] = CANDIDATES
    return body


def _artist_ok(want: str | None, got: str | None) -> bool:
    """One of the credited artists ("Ulrich Schnauss and Mark Peters")."""
    _, _, mr, _ = _modules()
    if not want:
        return True
    if not got:
        return False
    return mr.fold(want) == mr.fold(got) or mr.fold(want) in [mr.fold(a) for a in got.split(" and ")]


# A subtitle MA's names carry after the title: "Mambo No. 5 (a Little Bit
# of...)", "Hôtel Costes 3 - Etage 3". A row names the title as said.
_SUBTITLE_RE = re.compile(r"\s*(?:[(\[].*|\s-\s.*)$")


def is_expected(expect: dict, name: str | None, artist: str | None, media_type: str | None) -> bool:
    """The item is the row's: its name, or its name without a subtitle,
    equal to the row's after music_resolve.fold; the row's artist one of its
    credited artists; its type the row's when the row gives one."""
    _, _, mr, _ = _modules()
    want = mr.fold(expect["name"])
    if not name or want not in (mr.fold(name), mr.fold(_SUBTITLE_RE.sub("", name))):
        return False
    if expect.get("media_type") and media_type != expect["media_type"]:
        return False
    return _artist_ok(expect.get("artist"), artist)


def _item(c: dict) -> str:
    by = f" by {c['artist']}" if c.get("artist") else ""
    return f"{c.get('media_type') or '-'} {c.get('name')!r}{by}"


def judge(row: dict, status: int, answer: dict) -> dict:
    """{"result": "played" | "candidate" | "not_found" | "fail", "outcome",
    "ok", "why"} for /music's answer to a row's request."""
    e = row["expect"]
    no_item = "no-such-item" in row.get("tags", [])
    if status != 200:
        outcome = f"{status}: {answer.get('detail')}"
        if no_item and status == 502:
            return {"result": "not_found", "outcome": outcome, "ok": True, "why": ""}
        return {"result": "fail", "outcome": outcome, "ok": False, "why": f"/music answered {status}"}
    if answer.get("status") == "undecided":
        offer = answer.get("candidates") or []
        outcome = "undecided: " + "; ".join(f"{_item(c)} ({c.get('score')})" for c in offer)
        if no_item:
            return {"result": "not_found", "outcome": outcome, "ok": True, "why": ""}
        at = next((i for i, c in enumerate(offer, 1)
                   if is_expected(e, c.get("name"), c.get("artist"), c.get("media_type"))), None)
        if at:
            return {"result": "candidate", "outcome": f"{outcome} [expected item is candidate {at}]",
                    "ok": True, "why": ""}
        return {"result": "fail", "outcome": outcome, "ok": False,
                "why": "the expected item is not among the candidates"}
    res, station, pick = answer.get("resolved"), answer.get("station"), answer.get("pick")
    if res:
        got = {"name": res.get("name"), "artist": res.get("artist"), "media_type": res.get("media_type")}
    elif station:
        got = {"name": station.get("name"), "artist": None, "media_type": "radio"}
    elif pick:
        outcome = f"plays the {pick.get('kind')} pick {pick.get('label')!r} for {pick.get('phrase')!r}"
        return {"result": "fail", "outcome": outcome, "ok": False, "why": "a genre pick, not the named item"}
    else:
        wp = answer.get("would_play") or {}
        got = {"name": wp.get("media_id"), "artist": None, "media_type": wp.get("media_type")}
    outcome = f"plays {_item(got)}"
    if not res and not station:
        outcome += " (literal: no candidate)"
    if no_item:
        return {"result": "fail", "outcome": outcome, "ok": False, "why": "no such item, and something plays"}
    if is_expected(e, got["name"], got["artist"], got["media_type"]):
        return {"result": "played", "outcome": outcome, "ok": True, "why": ""}
    want = {"name": e["name"], "artist": e.get("artist"), "media_type": e.get("media_type")}
    return {"result": "fail", "outcome": outcome, "ok": False, "why": f"want {_item(want)}"}


async def resolve_row(row: dict, snap: dict, said: str | None = None) -> dict:
    """One row through main.play_music inside an offline_env (the caller's):
    judge()'s answer."""
    ts, _, _, _ = _modules()
    req = ts.MusicRequest(**resolver_args(row, snap, said))
    try:
        answer, status = await ts.play_music(req), 200
    except ts.HTTPException as e:
        answer, status = {"detail": e.detail}, e.status_code
    return judge(row, status, answer)


# ── the check for /settings ──────────────────────────────────────────────────

async def run_rows(rows: list[dict], snap: dict, music, said: dict, tmp: Path) -> dict:
    """Each resolver-layer row under the music policy `music` (a
    config_loader.Music), with `said` overriding a row's sentence.
    {row id: {"result", "outcome", "ok", "why"}}."""
    _, _, _, config_loader = _modules()
    config_loader._current = config_loader.Config(music=music, source="files")
    out = {}
    with offline_env(snap, tmp) as replay:
        for r in rows:
            if in_layer(r):
                n = len(replay.missing)
                got = await resolve_row(r, snap, said.get(r["id"]))
                if (miss := len(replay.missing) - n):
                    # A read the snapshot lacks answers as MA unreachable: the
                    # verdict would rest on a guess (tenet 7: say so). Not
                    # judged, ok None: never "newly failing" on /settings
                    # (M61 step 1 test ruling S1).
                    got = {"result": "not_judged", "outcome": got["outcome"], "ok": None,
                           "why": f"{miss} Music Assistant reads are not in the snapshot; this row cannot be "
                                  "judged offline (scripts/music_snapshot_record.py --path resolver)"}
                out[r["id"]] = got
    return out


def _block_network() -> None:
    import socket

    def refuse(*a, **kw):
        raise OSError("the corpus check reaches no network")
    for fn in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo",
               "create_connection"):
        setattr(socket, fn, refuse)
    real = socket.socket

    class NoInet(real):
        def __init__(self, family=socket.AF_INET, *a, **kw):
            if family in (socket.AF_INET, socket.AF_INET6):
                raise OSError("the corpus check reaches no network")
            super().__init__(family, *a, **kw)
    socket.socket = NoInet


def main() -> int:
    """Child-process entry: a JSON request on stdin, a JSON answer on stdout.
    {"corpus": path, "snapshot": path, "runs": {name: {"music": <dump> |
    null, "music_yaml": text | null, "said": {id: text}}}}."""
    import asyncio
    import os
    import sys
    import tempfile
    _block_network()
    req = json.loads(sys.stdin.read())
    rows = [json.loads(x) for x in Path(req["corpus"]).read_text().splitlines() if x.strip()]
    snap = json.loads(Path(req["snapshot"]).read_text())
    _, _, _, config_loader = _modules()
    answer = {}
    with tempfile.TemporaryDirectory(prefix="corpus-") as tmp:
        for name, run in req["runs"].items():
            if run.get("music_yaml") is not None:
                data, lines = config_loader.parse_yaml(run["music_yaml"], config_loader.MUSIC_FILE)
                music = config_loader.validate(config_loader.Music, data, lines, config_loader.MUSIC_FILE)
            else:
                music = config_loader.Music.model_validate(run["music"])
            answer[name] = asyncio.run(run_rows(rows, snap, music, run.get("said") or {}, Path(tmp) / name))
    sys.stdout.write(json.dumps(answer))
    return 0


if __name__ == "__main__":
    import os
    import sys
    import tempfile
    # Before any tool_service module is imported: no telemetry export, dry
    # run, and the taste store in a temporary directory (never the
    # service's /data).
    # -I (isolated, implies -P on Python 3.11+) leaves this directory off
    # sys.path; the service's modules are beside this file.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    _scratch = tempfile.mkdtemp(prefix="corpus-taste-")
    os.environ.update({"TELEMETRY_ENABLED": "false", "MUSIC_DRY_RUN": "1", "MUSIC_TASTE_ENABLED": "0",
                       "NEWS_ENABLED": "0", "SOLAR_POLL_ENABLED": "0",
                       "MUSIC_TASTE_FILE": os.path.join(_scratch, "taste.yaml"),
                       "MUSIC_TASTE_DB": os.path.join(_scratch, "taste.db")})
    try:
        code = main()
    finally:
        import shutil
        shutil.rmtree(_scratch, ignore_errors=True)
    sys.exit(code)
