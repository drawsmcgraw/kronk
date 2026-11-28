"""voice_tracer — turns Home Assistant's voice-pipeline and blueprint runs
into OpenTelemetry traces (Telemetry v2, docs/plans/TELEMETRY_V2_PLAN.md).

HA emits no telemetry and we do not change HA (plan R5). This service
reads what HA already keeps, over its websocket with the existing
long-lived token, read-only:

  subscribe_events state_changed      → when an assist_satellite returns
                                        to idle, or the music blueprint's
                                        automation finishes, fetch:
  assist_pipeline/pipeline_debug/list+get → the voice run (STT, intent, TTS)
  trace/list + trace/get              → the blueprint run (play_media, wait,
                                        hand-off to Kronk)

Each run becomes one trace (convert.py). Runs that Kronk handled are
joined to Kronk's own trace by the satellite's device id and the intent
time window (Tempo search API): a span link plus `kronk.trace_id` on the
voice.intent span. A blueprint run that started inside a voice run's
intent window is linked to it the same way. A blueprint hand-off
(`conversation.process` carries no device id) joins to the production
Kronk voice-shim span that started inside the blueprint run (work item
M42, convert.select_handoff).

Music runs (M42, docs/features/music-measurement.md) get end of speech to
`playing` on their voice.run span: from the verifier (bp.wait, or Kronk's
music.play_verified), and, when the tracer's buffer of media_player
changes covers the play call, from the player's own state change; plus the
played-against-asked verdict. The transcript and media names stay in
memory; only the figures and the verdict go on the span.

Timing: Tempo makes a trace searchable once the live-store cuts its block
(~30–90 s after ingest), so the join is attempted at increasing delays and
the voice trace is emitted once, when the join resolves or gives up.
Expect voice traces in Grafana about two minutes after the utterance.

Trace and span ids derive from HA's run ids, so re-emitting a run (after a
restart, or the periodic backstop poll) is idempotent in Tempo. The set of
emitted run ids is also kept in /data/voice_tracer_state.json.

The wrong-action signal (sprint M12, marks.py): a satellite's voice run is
held back from export until its correction window (60 s, plus grace for a
run that started at the edge) has closed, so a correction from the same
satellite ("not that", a thumbs down, a stop, the same request again) is set
as attributes on the earlier run's voice.run span before it leaves. Expect
satellite voice traces in Grafana about three to four minutes after the
utterance.

A held run is never left waiting on something that may not come back
(sprint M12 fix 1): when the process is told to stop (SIGTERM, `docker
stop`) or HA's websocket drops, every held run is exported at once with
whatever mark it has, carries `voice.window_cut_short` = "shutdown" or
"ha_disconnected", and is recorded as emitted, so a restart never fetches
it again. Its facts (no transcript) stay in the state file for the rest of
the window, so a correction that arrives after it is logged and counted
(/health marks_late) like any late correction. Runs still waiting for the
Kronk join keep joining while HA is away (Tempo is all the join needs) and
are exported the moment it resolves; at a stop they get one last join
attempt. The only way left to lose a held run is a hard kill (SIGKILL, OOM)
or a host crash inside the window: the held ids are then in the state file,
fetched again from HA (up to HELD_RECOVERY_S old) and their marks
recomputed, and any HA no longer lists are logged and counted (/health
held_lost).

No span older than EXPORT_AGE_MAX_S (14 min, under Tempo's 15 min ingestion
slack) is ever exported: a run first seen, or still unexported, past that
age is recorded as seen, logged with its id and age, and counted (/health
too_old), not sent (docs/features/telemetry.md, the 2026-11-08 failure).

Env:
  HA_URL, HA_TOKEN             Home Assistant (host networking → host.docker.internal)
  TEMPO_URL                    http://tempo:3200 (search API for the join)
  TELEMETRY_ENABLED            "false" → connect and log, export nothing
  TELEMETRY_RECORD_TEXT        "true" → transcripts/answers on spans
  OTEL_EXPORTER_OTLP_ENDPOINT  http://tempo:4318
  VOICE_TRACER_AUTOMATIONS     comma-separated automation entity ids to trace
  VOICE_TRACER_POLL_S          backstop poll interval (default 60)
  VOICE_TRACER_STATE           state file (default /data/voice_tracer_state.json)
  VOICE_TRACER_HEALTH_PORT     /health listener (default 8010)
  VOICE_TRACER_DEV_PIPELINES   comma-separated HA pipeline names that are the dev
                               path (default kronk-dev; sprint item M17). Their runs
                               join to kronk-orchestrator-dev traces and are emitted
                               as service kronk-voice-tracer-dev, so a filter on
                               service name excludes them like the rest of dev.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import dataclasses
import json
import logging
import os
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode

import httpx
import websockets

try:
    from . import convert, marks
except ImportError:
    import convert
    import marks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("voice_tracer")
logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per Tempo query otherwise

HA_URL = os.getenv("HA_URL", "http://host.docker.internal:8123").rstrip("/")
HA_TOKEN = os.getenv("HA_TOKEN", "")
TEMPO_URL = os.getenv("TEMPO_URL", "http://tempo:3200").rstrip("/")
ENABLED = os.getenv("TELEMETRY_ENABLED", "true").lower() == "true"
RECORD_TEXT = os.getenv("TELEMETRY_RECORD_TEXT", "false").lower() == "true"
AUTOMATIONS = [a.strip() for a in os.getenv(
    "VOICE_TRACER_AUTOMATIONS", "automation.kronk_music_assistant_voice_device_first").split(",") if a.strip()]
POLL_S = float(os.getenv("VOICE_TRACER_POLL_S", "60"))
STATE_FILE = os.getenv("VOICE_TRACER_STATE", "/data/voice_tracer_state.json")
HEALTH_PORT = int(os.getenv("VOICE_TRACER_HEALTH_PORT", "8010"))
# Join attempts after a run ends: Tempo search lags ingest by one live-store
# block cut (max_block_duration 30 s) plus the orchestrator's export delay.
JOIN_DELAYS_S = [15, 30, 45, 60]
BACKFILL_S = 600         # at start, emit runs from the last 10 min not yet seen —
                         # older ones would land outside Tempo's ingestion slack
                         # (telemetry/tempo.yaml) and be invisible to ranged search
HELD_RECOVERY_S = 660   # after a restart, runs that were held (not yet emitted) are fetched
                        # again up to this age (11 min); marks.AGE_LIMIT_S (12 min) still
                        # leaves them a minute to be classified, inside Tempo's 15 m slack
EXPORT_AGE_MAX_S = 840  # never export a run whose first span is older than this (14 min):
                        # Tempo's ingestion slack is 15 min, the batch export waits up to
                        # 5 s and the exporter's deadline is 10 s
SHUTDOWN_JOIN_S = 2.0   # at a stop, the last Kronk join attempt gets this long (docker
                        # stop allows 10 s in all)
SEEN_KEEP = 2000
KRONK_SERVICE = "kronk-orchestrator"
DEV_PIPELINES = {p.strip() for p in os.getenv("VOICE_TRACER_DEV_PIPELINES", "kronk-dev").split(",") if p.strip()}
KRONK_DEV_SERVICE = "kronk-orchestrator-dev"
DEV_SERVICE_NAME = "kronk-voice-tracer-dev"


def is_dev_run(specs: list) -> bool:
    """A voice run on a dev pipeline (blueprint runs carry no pipeline name)."""
    return bool(specs) and specs[0].attrs.get("ha.pipeline_name") in DEV_PIPELINES

HEALTH = {"connected": False, "last_event": None, "emitted": 0, "joined": 0,
          "ambiguous": 0, "errors": 0, "started": time.time(),
          # wrong-action signal (M12): runs held for their window, marks set,
          # corrections that arrived after the earlier run was already
          # exported, held runs lost across a restart
          "held": 0, "marked": 0, "marks_late": 0, "held_lost": 0,
          # M12 fix 1: held runs exported with the window cut short (a stop or
          # an HA disconnect), runs not exported because they were too old
          "cut_short": 0, "too_old": 0}


# ── Emitter: SpanSpec trees → OTel spans with explicit timestamps ───────────

class Emitter:
    def __init__(self, exporter=None, batch: bool = True, service_name: str | None = None):
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
        from opentelemetry.sdk.trace.id_generator import IdGenerator

        class _Seeded(IdGenerator):
            """Ids come from convert.assign_ids (sha256 of HA's run id), set
            on the generator right before each start_span."""
            next_trace_id = 1
            next_span_id = 1

            def generate_trace_id(self) -> int:
                return self.next_trace_id

            def generate_span_id(self) -> int:
                return self.next_span_id

        if exporter is None:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            exporter = OTLPSpanExporter()
        self._ids = _Seeded()
        self._provider = TracerProvider(
            resource=Resource.create({"service.name": service_name
                                      or os.getenv("OTEL_SERVICE_NAME", "kronk-voice-tracer")}),
            id_generator=self._ids,
        )
        self._provider.add_span_processor(
            BatchSpanProcessor(exporter) if batch else SimpleSpanProcessor(exporter))
        self._trace = trace
        self._tracer = self._provider.get_tracer("kronk.voice_tracer")

    def emit(self, specs: list[convert.SpanSpec]) -> None:
        """Emit a tree whose ids were assigned by convert.assign_ids."""
        if not specs:
            return
        trace = self._trace
        by_key: dict[str, object] = {}
        # parents first: the root has parent None, children reference keys
        order = sorted(specs, key=lambda s: (s.parent is not None, s.start_ns))
        for s in order:
            parent_ctx = None
            if s.parent is not None and s.parent in by_key:
                parent_ctx = trace.set_span_in_context(by_key[s.parent])
            links = []
            for tid_hex in s.links:
                try:
                    links.append(trace.Link(trace.SpanContext(
                        trace_id=int(tid_hex, 16), span_id=1, is_remote=True,
                        trace_flags=trace.TraceFlags(trace.TraceFlags.SAMPLED))))
                except ValueError:
                    pass
            self._ids.next_trace_id = s.trace_id
            self._ids.next_span_id = s.span_id
            span = self._tracer.start_span(s.name, context=parent_ctx, start_time=s.start_ns,
                                           links=links, attributes=_otel_attrs(s.attrs))
            if s.status == convert.STATUS_ERROR:
                span.set_status(trace.Status(trace.StatusCode.ERROR, s.status_message))
            span.end(end_time=max(s.end_ns, s.start_ns))
            by_key[s.key] = span

    def flush(self, timeout_ms: int = 5000) -> None:
        self._provider.force_flush(timeout_ms)


def _otel_attrs(attrs: dict) -> dict:
    out = {}
    for k, v in attrs.items():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            out[k] = [x if isinstance(x, str) else json.dumps(x, default=str) for x in v]
        elif isinstance(v, (str, bool, int, float)):
            out[k] = v
        else:
            out[k] = json.dumps(v, default=str)[:500]
    return out


# ── Tempo join ──────────────────────────────────────────────────────────────

async def find_kronk_traces(client: httpx.AsyncClient, device_id: str, start_s: float, end_s: float,
                            slack_s: float = 5.0, service: str = KRONK_SERVICE) -> list[str]:
    """Trace ids of Kronk pipeline roots for this satellite device that
    started inside the intent window (± slack). `service` is the
    orchestrator that answered: production, or the dev one for a dev run."""
    q = (f'{{ resource.service.name = "{service}" && name =~ "pipeline\\\\..*" '
         f'&& span.kronk.origin.device_id = "{device_id}" }}')
    params = {"q": q, "start": int(start_s - slack_s), "end": int(end_s + slack_s) + 1, "limit": 10}
    r = await client.get(f"{TEMPO_URL}/api/search", params=params, timeout=20)
    r.raise_for_status()
    out = []
    for t in r.json().get("traces") or []:
        t0 = int(t.get("startTimeUnixNano", 0)) / 1e9
        if start_s - slack_s <= t0 <= end_s + slack_s:
            # Tempo drops leading zeros from ids in search results.
            out.append(t["traceID"].lower().zfill(32))
    return out


async def find_handoff_traces(client: httpx.AsyncClient, start_s: float, end_s: float,
                              service: str = KRONK_SERVICE) -> list[str]:
    """Trace ids of the Kronk voice-shim spans a blueprint hand-off started
    (convert.select_handoff over a Tempo search of the blueprint run's span)."""
    j = convert.HANDOFF_JITTER_S
    params = {"q": convert.handoff_query(service), "start": int(start_s - j) - 1,
              "end": int(end_s + j) + 2, "limit": 20, "spss": 10}
    r = await client.get(f"{TEMPO_URL}/api/search", params=params, timeout=20)
    r.raise_for_status()
    return convert.select_handoff(convert.search_candidates(r.json()), start_s, end_s)


# ── HA websocket client (read-only) ─────────────────────────────────────────

class HAClient:
    def __init__(self, url: str, token: str):
        self._ws_url = url.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/api/websocket"
        self._token = token
        self._ws = None
        self._n = 0
        self._pending: dict[int, asyncio.Future] = {}
        self.events: asyncio.Queue = asyncio.Queue()

    async def connect(self) -> None:
        self._ws = await websockets.connect(self._ws_url, open_timeout=20, max_size=None)
        hello = json.loads(await self._ws.recv())
        if hello.get("type") != "auth_required":
            raise RuntimeError(f"unexpected hello {hello.get('type')}")
        await self._ws.send(json.dumps({"type": "auth", "access_token": self._token}))
        auth = json.loads(await self._ws.recv())
        if auth.get("type") != "auth_ok":
            raise RuntimeError("Home Assistant rejected the token")

    async def call(self, **msg) -> dict:
        self._n += 1
        mid = self._n
        msg["id"] = mid
        fut = asyncio.get_event_loop().create_future()
        self._pending[mid] = fut
        await self._ws.send(json.dumps(msg))
        try:
            return await asyncio.wait_for(fut, 30)
        finally:
            self._pending.pop(mid, None)

    async def result(self, **msg):
        m = await self.call(**msg)
        if not m.get("success", False):
            raise RuntimeError(f"HA {msg.get('type')} failed: {m.get('error')}")
        return m.get("result")

    async def reader(self) -> None:
        """Dispatch replies to callers and events to the queue."""
        async for raw in self._ws:
            m = json.loads(raw)
            if m.get("type") == "event":
                await self.events.put(m.get("event") or {})
                continue
            fut = self._pending.get(m.get("id"))
            if fut and not fut.done():
                fut.set_result(m)

    async def close(self) -> None:
        if self._ws:
            await self._ws.close()


# ── The tracer ──────────────────────────────────────────────────────────────

def _verify_timeout_s() -> float | None:
    """The music verify timeout, to flag a pre-M42 same-item verify; unset
    is fine (the flag is a hint, the live figure does not need it)."""
    try:
        return float(os.getenv("VOICE_TRACER_VERIFY_TIMEOUT_S", "8"))
    except ValueError:
        return None


def music_figures(voice_spans: list[dict], bp_spans: list[dict] | None, kronk_spans: list[dict] | None,
                  handled_by: str | None, player_events: list[dict] | None, player_since_s: float | None,
                  heard: str | None) -> dict:
    """End of speech to `playing` and the verdict for one music run, as
    voice.run attributes (M42 rulings, "Playing" and "Verdicts"). Pure: the
    caller passes the joined traces, the media_player buffer and the time
    it has covered since, and the transcript (in memory)."""
    out: dict = {"music.run": True}
    if handled_by == "blueprint":
        m = convert.blueprint_music(bp_spans or [])
    elif kronk_spans:
        m = convert.kronk_music(kronk_spans, _verify_timeout_s())
    else:
        m = {"path": "kronk", "reason": "no_kronk_trace"}
    out["music.path"] = m["path"]
    out["music.media_type"] = m.get("media_type")
    out["music.target"] = m.get("target")
    listen_end = convert.listen_end_s(voice_spans)
    reasons = []
    if listen_end is None:
        reasons.append("no_listen_end")
    if m.get("reason"):
        reasons.append(m["reason"])
    verifier = None
    if listen_end is not None and m.get("verifier_end_s") is not None:
        verifier = round((m["verifier_end_s"] - listen_end) * 1000)
        out["music.verifier_speech_to_playing_ms"] = verifier
        out["music.verifier_source"] = "bp_wait" if m["path"] == "blueprint" else "verifier"
        if m.get("suspect_same_item"):
            out["music.suspect_same_item"] = True
    hit = None
    covered = (player_since_s is not None and m.get("play_start_s") is not None
               and m.get("target") and m["play_start_s"] >= player_since_s)
    if covered:
        hit = convert.first_playing(player_events or [], m["target"], m["play_start_s"])
    if m["path"] == "blueprint":
        if verifier is not None:                   # bp.wait ends on the same state change
            out["music.speech_to_playing_ms"] = verifier
            out["music.speech_to_playing_source"] = "bp_wait"
    else:
        if hit is not None and listen_end is not None and m.get("reason") is None:
            ps = round((hit["t"] - listen_end) * 1000)
            out["music.player_state_speech_to_playing_ms"] = ps
            out["music.speech_to_playing_ms"] = ps
            out["music.speech_to_playing_source"] = "player_state"
        elif verifier is not None:
            out["music.speech_to_playing_ms"] = verifier
            out["music.speech_to_playing_source"] = "verifier"
        if not covered and m.get("play_start_s") is not None and m.get("target"):
            out["music.player_state"] = "not_covered"
        elif covered and hit is None:
            out["music.player_state"] = "never_playing"
    if "music.speech_to_playing_ms" not in out and reasons:
        out["music.no_playing"] = reasons[0]
    if hit is not None:
        out["music.verdict"] = convert.played_verdict(heard, m.get("media_type"), hit.get("title"),
                                                      hit.get("album"), hit.get("artist"))
    elif m.get("media_type") in convert.NAMED_VERDICT_TYPES and heard:
        out["music.verdict"] = m["media_type"]
    else:
        out["music.verdict"] = "no_text" if not heard else "no_state"
    return {k: v for k, v in out.items() if v is not None}


def is_music_run(handled_by: str | None, tools: list[str] | None) -> bool:
    """M42 rulings, "Music run": the blueprint took it or handed it off, or
    Kronk answered with play_music."""
    return handled_by in ("blueprint", "blueprint_then_kronk") or \
        (handled_by == "kronk" and "play_music" in (tools or []))


class VoiceTracer:
    def __init__(self, emitter: Emitter | None, dev_emitter: Emitter | None = None):
        self.emitter = emitter
        self.dev_emitter = dev_emitter or emitter
        self.seen: set[str] = set()
        self.seen_order: list[str] = []
        self.pipelines: dict[str, str] = {}      # id → name
        self.pending_voice: dict[str, dict] = {}  # run_id → {"specs", "ends_at", "attempt"}
        self.recent_bp: dict[str, list[convert.SpanSpec]] = {}   # run_id → specs (for joins)
        self.recent_voice: dict[str, list[convert.SpanSpec]] = {}
        # wrong-action signal (M12)
        self.held: dict[str, dict] = {}           # run_id → {"specs", "key"}: finished, not yet emitted
        self.facts: dict[str, marks.RunFacts] = {}   # run_id → facts, every recent fetched run
        self.emitted_runs: set[str] = set()       # run ids exported this process (late-mark check)
        self.prev_held: set[str] = set()          # held at the last save, from the state file
        self.cut: set[str] = set()                # exported with the window cut short; facts kept
        # M42: media_player changes from the state_changed subscription, kept
        # PLAYER_BUFFER_S; player_since is when the current subscription began
        # (None while HA is away), so a play call before it is not covered.
        self.player_events: collections.deque = collections.deque()
        self.player_since: float | None = None
        self._load_state()

    # state
    def _load_state(self) -> None:
        try:
            with open(STATE_FILE) as f:
                state = json.load(f)
            ids = state.get("seen") or []
            self.seen, self.seen_order = set(ids), list(ids)
            self.prev_held = set(state.get("held") or [])
            for d in state.get("cut") or []:
                try:
                    f = marks.RunFacts(**d)
                except TypeError:
                    continue
                self.facts[f.run_id] = f
                self.cut.add(f.run_id)
                self.emitted_runs.add(f.run_id)
            logger.info("state: %d run ids loaded from %s (%d held for the wrong-action window, "
                        "%d cut short and still inside it)", len(ids), STATE_FILE, len(self.prev_held),
                        len(self.cut))
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.warning("state: could not load %s: %s", STATE_FILE, e)

    def _mark_seen(self, key: str) -> None:
        if key in self.seen:
            return
        self.seen.add(key)
        self.seen_order.append(key)
        if len(self.seen_order) > SEEN_KEEP:
            for old in self.seen_order[:-SEEN_KEEP]:
                self.seen.discard(old)
            self.seen_order = self.seen_order[-SEEN_KEEP:]
        self._save_state()

    def _unemitted_held_ids(self) -> list[str]:
        """Satellite runs fetched but not yet emitted (pending a join, or
        held for the wrong-action window): what a restart must fetch again."""
        out = [rid for rid, p in self.pending_voice.items() if p.get("holdable")]
        return out + [rid for rid in self.held if rid not in self.pending_voice]

    def _cut_facts(self) -> list[dict]:
        """Facts of runs exported with the window cut short, while a
        correction can still arrive for them. Never the transcript."""
        out = []
        for rid in sorted(self.cut):
            f = self.facts.get(rid)
            if f is not None:
                out.append({**dataclasses.asdict(f), "transcript": None})
        return out

    def _save_state(self) -> None:
        try:
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"seen": self.seen_order, "held": sorted(self._unemitted_held_ids()),
                           "cut": self._cut_facts()}, f)
            os.replace(tmp, STATE_FILE)
        except Exception as e:
            logger.debug("state: could not save: %s", e)

    # fetching
    async def refresh_pipelines(self, ha: HAClient) -> None:
        res = await ha.result(type="assist_pipeline/pipeline/list")
        self.pipelines = {p["id"]: p.get("name", p["id"]) for p in res.get("pipelines", [])}

    async def fetch_voice_runs(self, ha: HAClient, since_s: float, also: set[str] | frozenset = frozenset()) -> None:
        """New finished runs since since_s. `also`: run ids held before a
        restart, fetched again up to HELD_RECOVERY_S old."""
        for pid, pname in list(self.pipelines.items()):
            try:
                lst = await ha.result(type="assist_pipeline/pipeline_debug/list", pipeline_id=pid)
            except Exception as e:
                logger.warning("pipeline_debug/list %s failed: %s", pname, e)
                continue
            for r in lst.get("pipeline_runs") or []:
                rid = r.get("pipeline_run_id")
                key = f"pipeline:{rid}"
                if not rid or key in self.seen or rid in self.pending_voice or rid in self.held:
                    continue
                t_run = convert._ns(r.get("timestamp")) / 1e9
                if t_run < since_s and not (rid in also and t_run >= time.time() - HELD_RECOVERY_S):
                    continue
                try:
                    g = await ha.result(type="assist_pipeline/pipeline_debug/get",
                                        pipeline_id=pid, pipeline_run_id=rid)
                except Exception as e:
                    logger.warning("pipeline_debug/get %s failed: %s", rid, e)
                    continue
                specs = convert.pipeline_run_spans(g, rid, pname, record_text=RECORD_TEXT)
                if not specs:
                    self._mark_seen(key)
                    continue
                if not any(e.get("type") == "run-end" for e in g.get("events") or []) \
                        and time.time() - specs[0].end_ns / 1e9 < 120:
                    continue   # still running; pick it up next time
                convert.assign_ids("pipeline", rid, specs)
                facts = marks.facts_from_specs(specs, rid, pname in DEV_PIPELINES, RECORD_TEXT,
                                               fetched_at=time.time())
                self.facts[rid] = facts
                self.pending_voice[rid] = {"specs": specs, "ends_at": specs[0].end_ns / 1e9,
                                           "attempt": 0, "key": key,
                                           "holdable": facts.satellite is not None,
                                           # M42 verdict; in memory only, never on a span
                                           # unless TELEMETRY_RECORD_TEXT put it there
                                           "transcript": convert.transcript_of(g)}
                logger.info("voice run %s (%s): %s, handled_by=%s", rid, pname,
                            specs[0].attrs.get("voice.stages"), specs[0].attrs.get("voice.handled_by"))

    async def fetch_blueprint_runs(self, ha: HAClient, since_s: float) -> None:
        for entity in AUTOMATIONS:
            item_id = self._automation_ids.get(entity)
            if not item_id:
                continue
            try:
                runs = await ha.result(type="trace/list", domain="automation", item_id=item_id)
            except Exception as e:
                logger.warning("trace/list %s failed: %s", item_id, e)
                continue
            for r in runs or []:
                rid = r.get("run_id")
                key = f"automation:{rid}"
                if not rid or key in self.seen:
                    continue
                ts = (r.get("timestamp") or {})
                if not ts.get("finish"):
                    continue   # still running
                if convert._ns(ts.get("start")) / 1e9 < since_s:
                    continue
                try:
                    tr = await ha.result(type="trace/get", domain="automation", item_id=item_id, run_id=rid)
                except Exception as e:
                    logger.warning("trace/get %s failed: %s", rid, e)
                    continue
                specs = convert.automation_trace_spans(tr, record_text=RECORD_TEXT)
                if not specs:
                    self._mark_seen(key)
                    continue
                convert.assign_ids("automation", rid, specs)
                # join to a voice run already fetched (pending or emitted)
                for v in list(self.pending_voice.values()) + list(self.held.values()):
                    if convert.join_blueprint(v["specs"], specs):
                        break
                else:
                    for v_specs in self.recent_voice.values():
                        if convert.join_blueprint(v_specs, specs):
                            break
                self.recent_bp[rid] = specs
                self._emit(specs, key)
                logger.info("blueprint run %s: trigger=%s outcome=%s %.2fs", rid,
                            specs[0].attrs.get("bp.trigger_id"), specs[0].attrs.get("bp.outcome"),
                            (specs[0].end_ns - specs[0].start_ns) / 1e9)
        # prune
        for d in (self.recent_bp, self.recent_voice):
            for k in list(d)[:-50]:
                d.pop(k, None)

    async def resolve_joins(self, http: httpx.AsyncClient, final: bool = False) -> None:
        """Try the Kronk join for pending voice runs whose delay has elapsed;
        emit when resolved or out of attempts. final=True (a stop): one
        attempt now for every pending run, whatever its delay, then finish."""
        now = time.time()
        for rid, p in list(self.pending_voice.items()):
            specs = p["specs"]
            attempt = p["attempt"]
            # A blueprint run inside this intent window decides who answered
            # (blueprint, or blueprint_then_kronk for the catch-all hand-off)
            # — before deciding whether a Kronk trace must be looked up.
            for bp_specs in self.recent_bp.values():
                if convert.join_blueprint(specs, bp_specs):
                    break
            handled = specs[0].attrs.get("voice.handled_by")
            needs_join = handled in ("kronk", "blueprint_then_kronk", "unknown")
            if not needs_join:
                self._finish_voice(rid, p, [])
                continue
            if attempt >= len(JOIN_DELAYS_S):
                self._finish_voice(rid, p, [])
                continue
            if not final and now - p["ends_at"] < JOIN_DELAYS_S[attempt]:
                continue
            p["attempt"] = attempt + 1
            if handled == "blueprint_then_kronk":
                # M42: the hand-off's Kronk span has no device id. Always
                # production Kronk: the blueprint hands to HA's kronk_agent,
                # even for a run that came through the dev pipeline.
                bp_specs = self.recent_bp.get(specs[0].attrs.get("ha.blueprint_run_id") or "")
                win = convert.handoff_window(bp_specs)
                if not win:
                    specs[0].attrs["kronk.join"] = "no_blueprint_run"
                    self._finish_voice(rid, p, [])
                    continue
                try:
                    ids = await find_handoff_traces(http, *win)
                except Exception as ex:
                    logger.warning("tempo search failed (attempt %d): %s", p["attempt"], ex)
                    ids = []
            else:
                win = convert.intent_window(specs)
                if not win or not win[0]:
                    specs[0].attrs["kronk.join"] = "no_device_id"
                    self._finish_voice(rid, p, [])
                    continue
                dev, s, e = win
                try:
                    ids = await find_kronk_traces(http, dev, s, e, service=(
                        KRONK_DEV_SERVICE if is_dev_run(specs) else KRONK_SERVICE))
                except Exception as ex:
                    logger.warning("tempo search failed (attempt %d): %s", p["attempt"], ex)
                    ids = []
            if ids:
                p["kronk_ids"] = ids
                payload = await self.kronk_trace(http, ids[0])
                p["routing"] = marks.routing_from_trace(payload) if payload else {}
                if payload:
                    p["kronk_spans"] = convert.flat_spans(payload)
                self._finish_voice(rid, p, ids)
            elif final:
                self._finish_voice(rid, p, [])
        self.flush_held()

    async def kronk_trace(self, http: httpx.AsyncClient, trace_id: str) -> dict | None:
        """The joined Kronk trace, fetched once: its routing rule, direct
        choice and tools (marks.routing_from_trace, never text) and, for a
        music run, its play (M42). None when Tempo fails."""
        try:
            r = await http.get(f"{TEMPO_URL}/api/v2/traces/{trace_id}", timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            logger.warning("tempo trace %s for routing failed: %s", trace_id, e)
            return None

    async def kronk_routing(self, http: httpx.AsyncClient, trace_id: str) -> dict:
        """marks.routing_from_trace of the trace; {} when Tempo fails."""
        payload = await self.kronk_trace(http, trace_id)
        return marks.routing_from_trace(payload) if payload else {}

    # M42: media_player changes, for end of speech to `playing`
    def note_player_event(self, event: dict, now: float | None = None) -> None:
        pe = convert.player_event(event)
        if pe is None:
            return
        self.player_events.append(pe)
        cut = (time.time() if now is None else now) - convert.PLAYER_BUFFER_S
        while self.player_events and self.player_events[0]["t"] < cut:
            self.player_events.popleft()

    def _apply_music(self, rid: str, specs: list[convert.SpanSpec], p: dict) -> None:
        root = specs[0]
        handled = root.attrs.get("voice.handled_by")
        tools = (p.get("routing") or {}).get("tools") or []
        if not is_music_run(handled, tools):
            return
        bp_specs = self.recent_bp.get(root.attrs.get("ha.blueprint_run_id") or "")
        try:
            attrs = music_figures(convert.specs_as_spans(specs),
                                  convert.specs_as_spans(bp_specs) if bp_specs else None,
                                  p.get("kronk_spans"), handled, list(self.player_events), self.player_since,
                                  p.get("transcript"))
        except Exception as e:                 # a measurement never costs the run its export
            logger.warning("music figures for %s failed: %s", rid, e)
            return
        root.attrs.update(attrs)
        logger.info("voice run %s music: path=%s speech_to_playing=%s (%s) verdict=%s", rid,
                    attrs.get("music.path"), attrs.get("music.speech_to_playing_ms", "-"),
                    attrs.get("music.speech_to_playing_source") or attrs.get("music.no_playing"),
                    attrs.get("music.verdict"))

    def _finish_voice(self, rid: str, p: dict, kronk_ids: list[str]) -> None:
        specs = p["specs"]
        if specs[0].attrs.get("voice.handled_by") in ("kronk", "blueprint_then_kronk", "unknown"):
            convert.apply_kronk_join(specs, kronk_ids)
            if kronk_ids:
                HEALTH["joined"] += 1
            if len(kronk_ids) > 1:
                HEALTH["ambiguous"] += 1
                logger.warning("voice run %s matched %d Kronk traces: %s", rid, len(kronk_ids), kronk_ids)
            if not kronk_ids:
                specs[0].attrs.setdefault("kronk.join", "none")
        # a blueprint run that arrived before this voice run was fetched
        for bp_specs in self.recent_bp.values():
            if convert.join_blueprint(specs, bp_specs):
                break
        self.recent_voice[rid] = specs
        self._apply_routing(rid, specs, p.get("routing") or {})
        self._apply_music(rid, specs, p)
        self._mark_corrections(rid, specs)
        self.pending_voice.pop(rid, None)
        facts = self.facts.get(rid)
        if facts is not None and facts.satellite is not None:
            specs[0].attrs["voice.mark_basis"] = "rule_and_text" if RECORD_TEXT else "rule_only"
            if p.get("cut"):          # HA went away or a stop came while it was joining
                self._emit_cut(rid, specs, p["key"], p["cut"])
                return
            self.held[rid] = {"specs": specs, "key": p["key"]}
            HEALTH["held"] = len(self.held)
            self._save_state()
            logger.info("voice run %s held for the correction window: handled_by=%s kronk=%s trace=%032x",
                        rid, specs[0].attrs.get("voice.handled_by"), kronk_ids or "-", specs[0].trace_id)
        else:
            self._emit_run(rid, specs, p["key"])

    def _apply_routing(self, rid: str, specs: list[convert.SpanSpec], routing: dict) -> None:
        """Kronk's routing decision onto the voice run (for the transcript
        listing) and into its facts (for the mark)."""
        root = specs[0]
        for attr, k in (("kronk.rule", "rule"), ("kronk.direct_action", "direct_action")):
            if routing.get(k):
                root.attrs[attr] = routing[k]
        if routing.get("tools"):
            root.attrs["kronk.tools"] = list(routing["tools"])
        facts = self.facts.get(rid)
        if facts is not None:
            facts.kronk_rule = routing.get("rule")
            facts.kronk_action = routing.get("direct_action")

    def _mark_corrections(self, rid: str, specs: list[convert.SpanSpec]) -> None:
        """If this run corrects the run before it on the same satellite,
        mark both (marks.find_mark). The earlier run is still pending or
        held unless HOLD_MAX_S forced it out; then the mark is counted as
        late and logged, not lost silently."""
        later = self.facts.get(rid)
        if later is None:
            return
        mark = marks.find_mark(list(self.facts.values()), later, RECORD_TEXT)
        if mark is None:
            return
        target = self.pending_voice.get(mark.earlier_run_id) or self.held.get(mark.earlier_run_id)
        if target is None:
            HEALTH["marks_late"] += 1
            logger.warning("voice run %s corrects %s (%s after %.1fs), but %s was already exported; not marked",
                           rid, mark.earlier_run_id, mark.kind, mark.after_s, mark.earlier_run_id)
            return
        if "voice.corrected_by" in target["specs"][0].attrs:
            return                               # the first correction wins
        marks.apply_mark(target["specs"][0], specs[0], mark)
        HEALTH["marked"] += 1
        logger.info("voice run %s marked: %s by %s after %.1fs", mark.earlier_run_id, mark.kind, rid, mark.after_s)

    def flush_held(self, now: float | None = None) -> None:
        """Emit held runs whose correction window has closed."""
        now = time.time() if now is None else now
        unclassified = [self.facts[r] for r in self.pending_voice if r in self.facts]
        for rid in list(self.held):
            facts = self.facts.get(rid)
            if facts is None or marks.ready_to_emit(facts, now, unclassified):
                h = self.held.pop(rid)
                self._emit_run(rid, h["specs"], h["key"])
        HEALTH["held"] = len(self.held)
        # forget facts no run can still need
        for rid, f in list(self.facts.items()):
            if rid not in self.pending_voice and rid not in self.held \
                    and now - f.end_s > marks.AGE_LIMIT_S + marks.WINDOW_S:
                self.facts.pop(rid, None)
                self.cut.discard(rid)

    def account_for_prev_held(self) -> None:
        """After the first fetch following a start: runs held before the
        restart that were not fetched again are lost. Say so."""
        if not self.prev_held:
            return
        back = set(self.pending_voice) | set(self.held) | self.emitted_runs
        lost = sorted(r for r in self.prev_held if r not in back and f"pipeline:{r}" not in self.seen)
        if lost:
            HEALTH["held_lost"] += len(lost)
            logger.warning("%d voice run(s) held for the wrong-action window when the process last died "
                           "(a hard kill or crash: a stop exports them) are no longer available from HA "
                           "(HA restarted, it keeps the last 10 runs per pipeline, or older than %ds); "
                           "not emitted: %s", len(lost), HELD_RECOVERY_S, lost)
        else:
            logger.info("all %d held voice run(s) fetched again after the restart", len(self.prev_held))
        self.prev_held = set()
        self._save_state()

    def cut_short(self, reason: str) -> int:
        """Export every held run now, with whatever mark it has (a stop, or
        HA's websocket dropped: nothing more can be learned from HA in the
        meantime, and waiting would export it late or not at all). Runs
        still joining are flagged and exported the moment they finish."""
        for p in self.pending_voice.values():
            if p.get("holdable"):
                p.setdefault("cut", reason)
        n = 0
        for rid in list(self.held):
            h = self.held.pop(rid)
            self._emit_cut(rid, h["specs"], h["key"], reason)
            n += 1
        HEALTH["held"] = len(self.held)
        if n:
            logger.warning("%d held voice run(s) exported before their correction window closed (%s)", n, reason)
        return n

    def _emit_cut(self, rid: str, specs: list[convert.SpanSpec], key: str, reason: str) -> None:
        specs[0].attrs["voice.window_cut_short"] = reason
        HEALTH["cut_short"] += 1
        if rid in self.facts:
            self.cut.add(rid)
        self._emit_run(rid, specs, key)

    async def idle(self, http: httpx.AsyncClient, seconds: float, stop: asyncio.Event) -> None:
        """While HA is away (the reconnect wait): keep the Kronk join going
        for runs that need it. The join reads Tempo only."""
        end = time.time() + seconds
        while not stop.is_set() and time.time() < end:
            if self.pending_voice:
                await self.resolve_joins(http)
            await _pause(1.0)

    async def shutdown(self, http: httpx.AsyncClient | None) -> None:
        """A stop: one last join attempt for runs still joining, then every
        held run out, then the export queues flushed."""
        for p in self.pending_voice.values():
            if p.get("holdable"):
                p.setdefault("cut", "shutdown")
        if self.pending_voice and http is not None:
            try:
                await asyncio.wait_for(self.resolve_joins(http, final=True), SHUTDOWN_JOIN_S)
            except Exception as e:      # timeout, Tempo down: finish without the join
                logger.warning("last Kronk join at stop did not finish (%s)", type(e).__name__)
        for rid, p in list(self.pending_voice.items()):
            self._finish_voice(rid, p, p.get("kronk_ids") or [])
        self.cut_short("shutdown")
        self._save_state()
        for em in {id(e): e for e in (self.emitter, self.dev_emitter) if e is not None}.values():
            try:
                em.flush()
            except Exception as e:
                logger.warning("export flush at stop failed: %s", e)

    def _emit_run(self, rid: str, specs: list[convert.SpanSpec], key: str) -> None:
        self.emitted_runs.add(rid)
        if len(self.emitted_runs) > SEEN_KEEP:
            self.emitted_runs = set(list(self.emitted_runs)[-SEEN_KEEP // 2:])
        self._emit(specs, key)
        logger.info("voice run %s emitted: handled_by=%s corrected_by=%s trace=%032x", rid,
                    specs[0].attrs.get("voice.handled_by"), specs[0].attrs.get("voice.corrected_by", "-"),
                    specs[0].trace_id)

    def _emit(self, specs: list[convert.SpanSpec], key: str) -> None:
        age = time.time() - min(s.start_ns for s in specs) / 1e9 if specs else 0.0
        if age > EXPORT_AGE_MAX_S:
            # Past Tempo's ingestion slack a span breaks TraceQL metrics
            # (docs/features/telemetry.md). Recorded as seen so nothing tries
            # again; counted so the loss is visible.
            HEALTH["too_old"] += 1
            logger.warning("%s not exported: its first span is %.0fs old, past the %ds export limit "
                           "(Tempo's ingestion slack is 15 min)", key, age, EXPORT_AGE_MAX_S)
            self._mark_seen(key)
            return
        emitter = self.dev_emitter if is_dev_run(specs) else self.emitter
        if emitter is not None:
            try:
                emitter.emit(specs)
            except Exception as e:
                HEALTH["errors"] += 1
                logger.error("emit failed for %s: %s", key, e)
        HEALTH["emitted"] += 1
        self._mark_seen(key)

    _automation_ids: dict[str, str] = {}

    async def refresh_automation_ids(self, ha: HAClient) -> None:
        """automation entity → its `id` attribute (what trace/list wants)."""
        states = await ha.result(type="get_states")
        for st in states:
            if st.get("entity_id") in AUTOMATIONS:
                aid = (st.get("attributes") or {}).get("id")
                if aid:
                    self._automation_ids[st["entity_id"]] = aid
        missing = [a for a in AUTOMATIONS if a not in self._automation_ids]
        if missing:
            logger.warning("automation(s) not found in HA: %s", missing)

    # main loop
    async def run_once(self, http: httpx.AsyncClient | None = None) -> None:
        """One HA connection: backfill, then events and polls until it
        drops (always by raising). `http` is the Tempo client."""
        ha = HAClient(HA_URL, HA_TOKEN)
        await ha.connect()
        HEALTH["connected"] = True
        reader = asyncio.create_task(ha.reader())
        try:
            await self.refresh_pipelines(ha)
            await self.refresh_automation_ids(ha)
            await ha.result(type="subscribe_events", event_type="state_changed")
            self.player_since = time.time()
            logger.info("connected to HA; pipelines=%s automations=%s",
                        list(self.pipelines.values()), list(self._automation_ids))
            since = time.time() - BACKFILL_S
            await self.fetch_voice_runs(ha, since, also=self.prev_held)
            await self.fetch_blueprint_runs(ha, since)
            self.account_for_prev_held()
            fetch_voice_at: float | None = None
            fetch_bp_at: float | None = None
            last_poll = time.time()
            async with contextlib.AsyncExitStack() as stack:
                if http is None:
                    http = await stack.enter_async_context(httpx.AsyncClient())
                while True:
                    try:
                        ev = await asyncio.wait_for(ha.events.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        ev = None
                    if reader.done():
                        raise RuntimeError("HA websocket closed")
                    now = time.time()
                    if ev:
                        HEALTH["last_event"] = now
                        d = ev.get("data") or {}
                        eid = d.get("entity_id", "")
                        new = d.get("new_state") or {}
                        old = d.get("old_state") or {}
                        if eid.startswith("media_player."):
                            self.note_player_event(ev, now)
                        elif eid.startswith("assist_satellite.") and new.get("state") == "idle" \
                                and old.get("state") not in (None, "idle", "unavailable"):
                            fetch_voice_at = now + 2.0
                        elif eid in self._automation_ids:
                            cur_new = (new.get("attributes") or {}).get("current", 0)
                            if (new.get("attributes") or {}).get("last_triggered") != (old.get("attributes") or {}).get("last_triggered") \
                                    or cur_new == 0:
                                fetch_bp_at = now + 1.0
                    if fetch_voice_at and now >= fetch_voice_at:
                        fetch_voice_at = None
                        await self.fetch_voice_runs(ha, now - 600)
                    if fetch_bp_at and now >= fetch_bp_at:
                        fetch_bp_at = None
                        await self.fetch_blueprint_runs(ha, now - 600)
                    if now - last_poll >= POLL_S:
                        last_poll = now
                        await self.refresh_pipelines(ha)
                        await self.fetch_voice_runs(ha, now - 600)
                        await self.fetch_blueprint_runs(ha, now - 600)
                    if self.pending_voice:
                        await self.resolve_joins(http)
                    if self.held:
                        self.flush_held()
        finally:
            HEALTH["connected"] = False
            self.player_since = None          # changes while HA is away are not seen
            reader.cancel()
            await ha.close()


# ── /health ─────────────────────────────────────────────────────────────────

class _Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({**HEALTH, "enabled": ENABLED}).encode()
        self.send_response(200 if HEALTH["connected"] else 503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _serve_health() -> None:
    HTTPServer(("0.0.0.0", HEALTH_PORT), _Health).serve_forever()


async def main() -> None:
    if not HA_TOKEN:
        logger.error("HA_TOKEN not set — nothing to read; exiting")
        return
    threading.Thread(target=_serve_health, daemon=True).start()
    emitter = dev_emitter = None
    if ENABLED:
        try:
            emitter = Emitter()
            dev_emitter = Emitter(service_name=DEV_SERVICE_NAME)
            logger.info("exporting to %s", os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "(default)"))
        except Exception as e:
            logger.error("OpenTelemetry init failed — running without export: %s", e)
    else:
        logger.info("TELEMETRY_ENABLED=false — reading HA, exporting nothing")
    tracer = VoiceTracer(emitter, dev_emitter)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)   # PID 1 ignores SIGTERM unless handled
    await serve(tracer, stop)
    logger.info("stopped: %d held run(s) exported at the stop", HEALTH["cut_short"])


async def _pause(seconds: float) -> None:
    """The reconnect loop's wait (a seam for the tests' clock)."""
    await asyncio.sleep(seconds)


async def serve(tracer: VoiceTracer, stop: asyncio.Event, http: httpx.AsyncClient | None = None) -> None:
    """Connect to HA, and reconnect with backoff, until `stop` is set. When
    the connection drops, held runs are exported at once (cut_short) and
    the Kronk join goes on during the wait. Returns after shutdown()."""
    own_http = http is None
    if own_http:
        http = httpx.AsyncClient()
    backoff = 2
    try:
        while not stop.is_set():
            conn = asyncio.create_task(tracer.run_once(http))
            stopped = asyncio.create_task(stop.wait())
            try:
                done, _ = await asyncio.wait({conn, stopped}, return_when=asyncio.FIRST_COMPLETED)
            except asyncio.CancelledError:
                conn.cancel()
                stopped.cancel()
                raise
            if conn not in done:
                conn.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await conn
                break
            stopped.cancel()
            e = conn.exception()
            HEALTH["errors"] += 1
            logger.warning("HA connection lost (%s: %s); retrying in %ds", type(e).__name__, e, backoff)
            tracer.cut_short("ha_disconnected")
            await tracer.idle(http, backoff, stop)
            backoff = min(backoff * 2, 60)
        await tracer.shutdown(http)
    finally:
        if own_http:
            await http.aclose()


if __name__ == "__main__":
    asyncio.run(main())
