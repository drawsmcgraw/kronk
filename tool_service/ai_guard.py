"""The AI-artist guard (work item M58-step2; docs/features/ai-artist-review.md,
"The guard").

Off until Drew turns it on at /ai-artists. When on, it thumbs down and
skips a blocked artist's track when a Pandora station picked it, skips one
another station or autoplay picked, and never touches a track someone
asked for.

- guard_decision(): pure, no I/O. The four cases of the criteria (station,
  autoplay, asked for, cannot tell), the station named for the artist, the
  allow-list, the cap and the same-track key. Returns an Action that says
  what to do (thumb_skip, skip, nothing) and why, including why not when a
  blocked artist is left alone.
- The executors, chosen once at startup by choose_executor(): the live one
  only when SETTINGS_INSTANCE is the literal "production" and MUSIC_DRY_RUN
  is off; otherwise LogOnly, which holds nothing that can send (criteria
  B2). The live one calls main.thumb_down_and_skip and nothing else.
- Guard: the loop (criteria B3, R1, R6). Every GUARD_POLL_S, one HA template
  call over music.yaml guard.players; for a listed player playing whose
  title or artist differs from the last tick (the first tick it is seen
  playing included), one player_queues/get; then guard_decision, the store
  (ai_artists.db: the action log and the cap's counts) and a span. Nothing
  else is read. No loop runs while the switch is off.
- `python -m ai_guard feed <file | ->` (criteria R7): one recorded pair (HA's
  state and the player_queues/get result read at that moment) through one
  tick, with the same executor choice and store the loop uses. Refuses on
  production, writing nothing. No HTTP route feeds a pair.
"""
import asyncio
import json
import logging
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import unquote

try:
    from . import ai_artists
    from . import config_loader
    from . import music_resolve
    from . import telemetry
except ImportError:
    import ai_artists
    import config_loader
    import music_resolve
    import telemetry

logger = logging.getLogger("tool_service.ai_guard")

GUARD_POLL_S = 5
# The cap (criteria, "The cap accepted"): across all players, an action
# being one track thumbed down and skipped, or skipped. Six is the hourly
# skip allowance of a Pandora free listener (M58-review, "The thumbs-an-hour
# cap"); every action is one skip.
CAP_HOUR = 6
CAP_DAY = 30

THUMB_SKIP, SKIP, NOTHING = "thumb_skip", "skip", "nothing"

# Cases, as the page and the span name them.
STATION, AUTOPLAY, ASKED, CANNOT_TELL = "station", "autoplay", "asked", "cannot_tell"
NOT_LISTED, NOT_PLAYING, NO_ITEM, NOT_BLOCKED = "not_listed", "not_playing", "no_item", "not_blocked"

PRODUCTION = "production"
_ENTITY_RE = re.compile(r"^media_player\.[a-z0-9_]{1,100}$")
_RADIO_SUFFIX = re.compile(r"(?i)\s+radio$")            # taste.py's station-to-artist rule
_MIX_SUFFIX = re.compile(r"(?i)\s+endless mix$")       # MA's radio_playlist names "<seed> Endless Mix"
RADIO_PLAYLIST = "radio_playlist://playlist/"


# ── the decision ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Recent:
    """What the store says about the guard's recent actions: the cap's
    counts and the same-track keys (queue item id + track uri) already
    acted on."""
    hour: int = 0
    day: int = 0
    seen: frozenset = frozenset()


@dataclass(frozen=True)
class Action:
    act: str                         # thumb_skip | skip | nothing
    case: str                        # station | autoplay | asked | cannot_tell | not_listed | ...
    why: str                         # a sentence for the page
    would: str = NOTHING             # what the case calls for, before the switch, the key and the cap
    blocked: tuple = ()              # the blocked artists' keys this track matched
    artist: str | None = None        # the matched artist, as MA or HA spells it
    entity: str | None = None
    title: str | None = None
    uri: str | None = None           # current_item.media_item.uri (the thumb goes to it)
    queue_item_id: str | None = None

    @property
    def touches(self) -> bool:
        return bool(self.blocked)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["blocked"] = list(self.blocked)
        return d


def track_key(queue_item_id: str | None, uri: str | None) -> str:
    return f"{queue_item_id or ''}|{uri or ''}"


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def ha_shape(state: dict) -> dict:
    """HA's state of one player as {entity_id, state, attributes}: from
    /api/states (already that shape) or from the guard's template row
    (flat: state, media_title, … at the top level)."""
    state = _d(state)
    if isinstance(state.get("attributes"), dict):
        return state
    attrs = {k: state.get(k) for k in ("media_title", "media_artist", "media_content_id", "source",
                                       "active_queue", "device_key", "friendly_name") if k in state}
    return {"entity_id": state.get("entity_id"), "state": state.get("state"), "attributes": attrs}


def _is_dynamic_source(src: dict) -> bool:
    uri = str(src.get("uri") or "")
    return bool(src.get("is_dynamic")) or src.get("media_type") == "radio" or uri.startswith("radio_playlist://")


def _pandora(mi: dict) -> bool:
    uri = str(mi.get("uri") or "")
    if uri.startswith("pandora://"):
        return True
    return uri.startswith("library://") and any(
        _d(pm).get("provider_domain") == "pandora" for pm in mi.get("provider_mappings") or [])


def _artist_matches(mi: dict, ha_artist: str | None, blocked: set) -> dict:
    """{blocked key: the name as spelled} for every entry of
    media_item.artists, and HA's whole media_artist, whose fold key is
    blocked. HA's string is never split (criteria scope 1)."""
    out = {}
    for a in mi.get("artists") or []:
        name = _d(a).get("name")
        k = ai_artists.key_of(name)
        if k and k in blocked:
            out.setdefault(k, name)
    k = ai_artists.key_of(ha_artist)
    if k and k in blocked:
        out.setdefault(k, ha_artist)
    return out


def _station_artists(sources: list[dict], mi: dict, matched: dict) -> set:
    """The matched keys a station is named for (criteria scope 2): the
    source's name with a trailing " Radio" removed, folded, equals the
    artist's key; for a radio_playlist:// source, the seed uri's artist
    (an artist seed equal to one of the item's artists' uris; a track or
    album seed is the seed itself playing) or the seed's name before
    " Endless Mix"."""
    named = set()
    for src in sources:
        name = str(src.get("name") or "")
        uri = str(src.get("uri") or "")
        stripped = _RADIO_SUFFIX.sub("", name.strip())
        if uri.startswith("radio_playlist://"):
            stripped = _MIX_SUFFIX.sub("", stripped)
        k = music_resolve.fold(stripped)
        if k and k in matched:
            named.add(k)
        if uri.startswith(RADIO_PLAYLIST):
            seed = unquote(uri[len(RADIO_PLAYLIST):])
            if "://artist/" in seed:
                for a in mi.get("artists") or []:
                    a = _d(a)
                    if a.get("uri") == seed and ai_artists.key_of(a.get("name")) in matched:
                        named.add(ai_artists.key_of(a.get("name")))
            elif seed and (seed == mi.get("uri") or seed == _d(mi.get("album")).get("uri")):
                named.update(matched)
    return named


def _src_name(src: dict | None) -> str:
    name = str(_d(src).get("name") or "").strip()
    return f"“{name}”" if name else "its source"


def guard_decision(ha_state: dict, queue: dict, blocked: set, guard_on: bool, recent: Recent, *,
                   players: frozenset | set | list) -> Action:
    """What the guard does about the item a player plays now. Pure.

    ha_state: HA's state of the player (ha_shape), queue: the
    player_queues/get result read at that moment, blocked: the blocked
    artists' keys, guard_on: the switch, recent: the cap's counts and the
    same-track keys, players: music.yaml guard.players."""
    st = ha_shape(ha_state)
    attrs = _d(st.get("attributes"))
    entity = st.get("entity_id")
    queue = _d(queue)
    ci = _d(queue.get("current_item"))
    mi = _d(ci.get("media_item"))
    base = dict(entity=entity, title=mi.get("name") or attrs.get("media_title"), uri=mi.get("uri"),
                queue_item_id=ci.get("queue_item_id"))
    if not mi:
        return Action(NOTHING, NO_ITEM, "the queue has no item playing", **base)
    matched = _artist_matches(mi, attrs.get("media_artist"), set(blocked))
    if not matched:
        return Action(NOTHING, NOT_BLOCKED, "no blocked artist", **base)
    base.update(blocked=tuple(sorted(matched)), artist=next(iter(matched.values())))

    if entity not in set(players):
        return Action(NOTHING, NOT_LISTED, f"{entity} is not on the guard's speaker list", **base)
    if st.get("state") != "playing":
        return Action(NOTHING, NOT_PLAYING, "the speaker is not playing", **base)

    sources = [_d(s) for s in queue.get("sources") or [] if isinstance(s, dict)]
    source_uris = {s.get("uri") for s in sources if s.get("uri")}
    dynamic = [s for s in sources if _is_dynamic_source(s)]
    dynamic_uris = {s.get("uri") for s in dynamic if s.get("uri")}
    container = _d(_d(ci.get("origin")).get("container")) or None
    c_uri = (container or {}).get("uri")
    c_dynamic = container is not None and (c_uri in dynamic_uris or _is_dynamic_source(container))
    is_dynamic = bool(queue.get("is_dynamic"))

    if is_dynamic and (container is None or c_dynamic):
        case = STATION
        station_srcs = ([s for s in dynamic if s.get("uri") == c_uri] or [container]) if c_dynamic else dynamic
        protected = _station_artists(station_srcs, mi, matched)
        left = {k: v for k, v in matched.items() if k not in protected}
        if not left:
            return Action(NOTHING, case, f"the station {_src_name(station_srcs[0] if station_srcs else None)} "
                                         f"is named for {base['artist']}: asked for by name", **base)
        base.update(blocked=tuple(sorted(left)), artist=next(iter(left.values())))
        if _pandora(mi):
            would, why = THUMB_SKIP, f"a Pandora station ({_src_name(station_srcs[0] if station_srcs else None)}) picked it"
        else:
            would, why = SKIP, f"a station ({_src_name(station_srcs[0] if station_srcs else None)}) picked it"
    elif container is not None and c_uri in source_uris:
        return Action(NOTHING, ASKED, f"asked for: it plays from {_src_name(container)}, which someone played",
                      **base)
    elif not is_dynamic and sources:
        case, would = AUTOPLAY, SKIP
        why = f"autoplay picked it after {_src_name(sources[0])}"
    elif not is_dynamic:
        return Action(NOTHING, CANNOT_TELL, "a single track played on its own, or the autoplay after one: "
                                            "the guard cannot tell them apart and leaves both alone", **base)
    else:
        return Action(NOTHING, CANNOT_TELL, f"a station queue holding an item from {_src_name(container)}, "
                                            "which is not one of its sources: left alone", **base)

    if not guard_on:
        return Action(NOTHING, case, f"the guard is off ({why})", would=would, **base)
    if track_key(base["queue_item_id"], base["uri"]) in recent.seen:
        return Action(NOTHING, case, "already acted on this track", would=would, **base)
    if recent.hour >= CAP_HOUR:
        return Action(NOTHING, case, f"the cap is reached: {CAP_HOUR} actions in the last hour ({why})",
                      would=would, **base)
    if recent.day >= CAP_DAY:
        return Action(NOTHING, case, f"the cap is reached: {CAP_DAY} actions in the last 24 hours ({why})",
                      would=would, **base)
    return Action(would, case, why, would=would, **base)


# ── the executors (criteria B2) ─────────────────────────────────────────────

class LogOnly:
    """Logs what it would have done. Holds no reference to anything that
    sends: no ma_command, no ha_call_service, no thumb_down_and_skip."""
    live = False

    def __init__(self, reason: str):
        self.reason = reason

    async def act(self, entity: str, state: dict, uri: str, thumb: bool) -> dict:
        logger.info("ai guard (log only: %s): would have %s %s on %s", self.reason,
                    "thumbed down and skipped" if thumb else "skipped", telemetry.text(uri, 200), entity)
        return {"outcome": "would_have", "detail": f"log only: {self.reason}"}


class Live:
    """Sends, through main.thumb_down_and_skip only."""
    live = True

    def __init__(self, send):
        self._send = send

    async def act(self, entity: str, state: dict, uri: str, thumb: bool) -> dict:
        try:
            r = await self._send(entity, state, uri, thumb=thumb)
        except Exception as e:                      # a failed attempt is logged, never retried
            return {"outcome": "failed", "detail": f"{type(e).__name__}: {e}"[:300]}
        if r.get("dry_run"):
            return {"outcome": "would_have", "detail": "MUSIC_DRY_RUN"}
        if r.get("skipped"):
            return {"outcome": "did", "detail": ""}
        return {"outcome": "skip_failed", "detail": r.get("skip_error") or "the title did not change"}


def dry_run_from_env() -> bool:
    """MUSIC_DRY_RUN as main.py reads it."""
    return os.getenv("MUSIC_DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")


def choose_executor(instance: str | None, dry_run: bool, live_send_factory):
    """The live executor only when the instance is the literal "production"
    and dry run is off; otherwise LogOnly. live_send_factory is called only
    for the live one."""
    if instance == PRODUCTION and not dry_run:
        return Live(live_send_factory())
    if instance != PRODUCTION:
        return LogOnly(f"instance {instance!r}" if instance else "SETTINGS_INSTANCE unset")
    return LogOnly("MUSIC_DRY_RUN is on")


def mode(executor) -> dict:
    return {"live": bool(getattr(executor, "live", False)),
            "why": "" if getattr(executor, "live", False) else getattr(executor, "reason", "not started")}


# ── HA's state, one template call ───────────────────────────────────────────
# Per listed entity: state, title, artist, content id, source, active_queue
# and the MA device key the way main._PLAYERS_TEMPLATE reads it (the queue id
# when active_queue is absent: the Sonos plays with no active_queue).

_STATES_TEMPLATE = (
    "{% set ns = namespace(out=[]) %}"
    "{% for e in ENTITIES %}"
    "{% set d = device_id(e) %}"
    "{% set ids = (device_attr(d, 'identifiers') | list) if d else [] %}"
    "{% set key = ids | selectattr(0, 'eq', 'music_assistant') | map(attribute=1) | first | default('') %}"
    "{% set ns.out = ns.out + [{'entity_id': e, 'state': states(e), "
    "'friendly_name': state_attr(e, 'friendly_name'), "
    "'media_title': state_attr(e, 'media_title'), 'media_artist': state_attr(e, 'media_artist'), "
    "'media_content_id': state_attr(e, 'media_content_id'), 'source': state_attr(e, 'source'), "
    "'active_queue': state_attr(e, 'active_queue'), 'device_key': key}] %}"
    "{% endfor %}"
    "{{ ns.out | to_json }}"
)


def states_template(entities: list[str]) -> str:
    ok = [e for e in entities if _ENTITY_RE.match(e)]
    return _STATES_TEMPLATE.replace("ENTITIES", json.dumps(ok))


def parse_states(raw: str) -> list[dict]:
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("guard template answer is not a list")
    return [ha_shape(r) for r in data if isinstance(r, dict) and r.get("entity_id")]


# ── the loop ────────────────────────────────────────────────────────────────

def _blocked(con) -> set:
    return {r[0] for r in con.execute("SELECT key FROM decisions WHERE decision = 'blocked'")}


@dataclass
class Guard:
    executor: object
    read_states: object = None       # async (entities) -> [ha_shape states]; one HA template call
    read_queue: object = None        # async (queue id) -> player_queues/get result
    store: Path | None = None        # ai_artists.db; None: ai_artists.AI_ARTISTS_DB
    players: object = None           # () -> guard.players; None: the live music.yaml
    clock: object = time.time
    _last: dict = field(default_factory=dict)
    _err: str | None = None

    def listed(self) -> list[str]:
        if self.players is not None:
            return list(self.players())
        return list(config_loader.current().music.guard.players)

    async def tick(self) -> list[dict]:
        entities = self.listed()
        if not entities:
            return []
        out = []
        for st in await self.read_states(entities):
            e = st.get("entity_id")
            attrs = _d(st.get("attributes"))
            if st.get("state") != "playing":
                self._last.pop(e, None)
                continue
            sig = (attrs.get("media_title"), attrs.get("media_artist"))
            if self._last.get(e) == sig:
                continue
            self._last[e] = sig
            qid = attrs.get("active_queue") or attrs.get("device_key")
            if not qid:
                logger.warning("ai guard: %s plays but has no MA queue id; left alone", e)
                continue
            try:
                queue = await self.read_queue(qid)
            except Exception as ex:
                self._last.pop(e, None)                 # read again next tick
                logger.warning("ai guard: queue read for %s (%s) failed: %s", e, qid,
                               f"{type(ex).__name__}: {ex}"[:200])
                continue
            out.append(await self.handle(st, queue, entities))
        return out

    async def handle(self, state: dict, queue: dict, players: list[str] | None = None) -> dict:
        """One decision on one recorded pair, logged when it touches a
        blocked artist; an action through the executor, counted first."""
        st = ha_shape(state)
        players = self.listed() if players is None else players
        con = ai_artists.db(self.store)
        try:
            now = self.clock()
            mi = _d(_d(_d(queue).get("current_item")).get("media_item"))
            qiid = _d(_d(queue).get("current_item")).get("queue_item_id")
            hour, day = ai_artists.guard_counts(con, now)
            seen = frozenset({track_key(qiid, mi.get("uri"))}) if ai_artists.guard_seen(
                con, qiid or "", mi.get("uri") or "") else frozenset()
            action = guard_decision(st, queue, _blocked(con), ai_artists.guard_on(con), Recent(hour, day, seen),
                                    players=frozenset(players))
            out = action.as_dict()
            if not action.touches:
                out["outcome"] = "ignored"
                return out
            with telemetry.root_span("ai_guard.decision", **{
                    "ai_guard.entity": action.entity, "ai_guard.case": action.case,
                    "ai_guard.action": action.act, "ai_guard.would": action.would,
                    "ai_guard.live": bool(getattr(self.executor, "live", False)),
                    "ai_guard.artist": telemetry.text(action.artist, 200),
                    "ai_guard.title": telemetry.text(action.title, 200),
                    "ai_guard.queue_item_id": action.queue_item_id,
                    "ai_guard.why": telemetry.text(action.why, 300)}) as sp:
                outcome, detail = "why_not", ""
                if action.act != NOTHING:
                    ai_artists.guard_count_action(con, now, action.entity, action.queue_item_id or "",
                                                  action.uri or "", action.act)
                    r = await self.executor.act(action.entity, st, action.uri, thumb=action.act == THUMB_SKIP)
                    outcome, detail = r["outcome"], r.get("detail") or ""
                why = action.why + (f" ({detail})" if detail and outcome != "would_have" else "")
                speaker = _d(st.get("attributes")).get("friendly_name") or action.entity
                ai_artists.guard_log(con, now, action.entity, speaker, action.title, action.artist, action.uri,
                                     action.queue_item_id, action.case, action.would if action.act == NOTHING
                                     else action.act, outcome, why)
                sp.set(**{"ai_guard.outcome": outcome})
            logger.info("ai guard: %s on %s: %s (%s): %s", outcome, action.entity, action.case,
                        action.act, telemetry.text(why, 300))
            out.update(outcome=outcome, why=why)
            return out
        finally:
            con.close()

    async def run(self) -> None:
        logger.info("ai guard: on (%s), every %ss over %s", "live" if mode(self.executor)["live"]
                    else f"log only: {mode(self.executor)['why']}", GUARD_POLL_S, self.listed())
        while True:
            try:
                await self.tick()
                self._err = None
            except asyncio.CancelledError:
                raise
            except Exception as e:                      # the loop never dies on one bad tick
                err = f"{type(e).__name__}: {e}"[:200]
                if err != self._err:
                    logger.warning("ai guard: tick failed: %s", err)
                self._err = err
            await asyncio.sleep(GUARD_POLL_S)


def page_state(con, executor, players: list[str], loop_running: bool, now: float) -> dict:
    hour, day = ai_artists.guard_counts(con, now)
    reached = "hour" if hour >= CAP_HOUR else "day" if day >= CAP_DAY else None
    return {"on": ai_artists.guard_on(con), "since": ai_artists.guard_switch_at(con), "loop": loop_running,
            "players": players, "mode": mode(executor),
            "cap": {"hour": hour, "day": day, "hour_max": CAP_HOUR, "day_max": CAP_DAY, "reached": reached},
            "log": ai_artists.guard_log_rows(con)}


# ── one recorded pair, by hand (criteria R7) ────────────────────────────────

def _no_live():
    raise RuntimeError("the feed command never holds the live executor")


def feed(argv: list[str], stdin=None, out=None) -> int:
    """`python -m ai_guard feed <file | ->`: the file holds
    {"ha_state": …, "queue": …}. Refuses on production before reading
    anything or opening the store."""
    out = out or sys.stdout
    if len(argv) != 2 or argv[0] != "feed":
        print("usage: python -m ai_guard feed <pair.json | ->", file=out)
        return 2
    instance = os.getenv("SETTINGS_INSTANCE")
    if instance == PRODUCTION:
        print("refused: SETTINGS_INSTANCE is production; feed a recorded pair on dev", file=out)
        return 2
    executor = choose_executor(instance, dry_run_from_env(), _no_live)
    raw = (stdin or sys.stdin).read() if argv[1] == "-" else Path(argv[1]).read_text()
    pair = json.loads(raw)
    if not isinstance(pair, dict) or not isinstance(pair.get("ha_state"), dict) or \
            not isinstance(pair.get("queue"), dict):
        print("refused: the file must hold {\"ha_state\": {...}, \"queue\": {...}}", file=out)
        return 2
    result = asyncio.run(Guard(executor).handle(pair["ha_state"], pair["queue"]))
    print(json.dumps({"mode": mode(executor), **result}, indent=2), file=out)
    provider = getattr(telemetry, "_provider", None)
    if provider is not None:                    # a short process: send the decision's span before exiting
        provider.force_flush(timeout_millis=5000)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(feed(sys.argv[1:]))
