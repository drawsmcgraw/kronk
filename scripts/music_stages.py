#!/usr/bin/env python3
"""Music requests, measured per stage (work item M42).

Two modes, one row shape (docs/features/music-measurement.md):

    python3 scripts/music_stages.py report --since 2026-11-17 [--until 2026-11-28] \\
        [--service prod|dev] --out docs/bench/music_stages_<date>_prod-baseline.json [--summary <md>]
    python3 scripts/music_stages.py bench --out docs/bench/music_stages_<date>_dev-baseline.json \\
        [--summary <md>] [--id ROW ...] [--tag TAG ...] [--limit N] [--no-area-room ROOM]

report: every voice run in the range, read from Tempo only (voice.run traces
from the voice tracer, the blueprint run and the Kronk trace each joins to).
A music run is a voice run the blueprint took or handed off, or a Kronk run
whose trace has tool.play_music (M42 rulings, "Music run"). Each gets its
stages in time order, offsets from end of speech (the end of
voice.stt.listen), end of speech to `playing` with its source, and the
played-against-asked verdict (from the tracer for runs it measured live;
for older runs the proxy: was the run corrected, voice.corrected_by).
Hand-offs are joined here with the same rule the tracer uses live
(voice_tracer/convert.py select_handoff), so runs recorded before the
change are joined too.

bench: each corpus row whose expect.tool is play_music goes to the dev
Kronk's /dev/voice/api/chat, one at a time, under music dry run, as a
stand-in for the text the blueprint hand-off sends (the row's text, plus
" in the <origin.area>" when the area is set and the sentence names no
player or room; with --no-area-room, a row with no area that names no player
or room gets " in the <ROOM>" instead of going bare). Its stages come from the dev trace; its verdict from the
music.dry_run span's resolved item. Gates before every row: dry run on
(voice_replay.require_dry_run), no assist satellite busy, no production
Kronk pipeline span in Tempo in the last five minutes (the two
orchestrators share one llama.cpp server). Music Assistant players that are
playing do not close the gate: the bench is a dry run and sends nothing to a
speaker (Drew, 2026-12-04); the players playing at the start are recorded
in the result's meta. A
row that overlapped a production span is flagged afterwards, not retried.
Never pipeline_bench.sh; clears no history.

Accept sets (work item M61-step2): a row with expect.accept is graded
against it: the item the dry run would have played (name, artist, type), or
nothing played (a not-found, an undecided ending, a question back), is
`accepted` when it is in the set (or the set holds "not_found" and nothing
played), `wrong` when another item would have played, `not_found` when
nothing played and the set wants an item. Rows tagged m61-graded are sent
with their history as earlier messages (other history rows are still
skipped: voice_replay --history covers them). --tag selects rows by tag.

Read-only: Tempo, HA's state API (bench gates), the dev containers' logs
(voice_replay.kronk_evidence). Writes only --out and --summary.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import subprocess
import unicodedata
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Appended, not put first: voice_tracer/ holds a main.py, which at the front
# of sys.path shadowed the orchestrator's `main` for every test imported
# after this module (found in M43).
sys.path.append(str(ROOT / "voice_tracer"))
sys.path.insert(0, str(ROOT / "scripts"))
import convert            # noqa: E402  the join, playing and verdict rules (shared with the tracer)
import voice_replay as vr  # noqa: E402  the dev target, dry-run gate, player snapshot, request evidence

TEMPO = os.environ.get("TEMPO_URL", "http://localhost:3200").rstrip("/")
SERVICES = {"prod": {"tracer": "kronk-voice-tracer", "kronk": "kronk-orchestrator"},
            "dev": {"tracer": "kronk-voice-tracer-dev", "kronk": "kronk-orchestrator-dev"}}
HANDOFF_SERVICE = "kronk-orchestrator"     # the blueprint always hands to production Kronk
VERIFY_TIMEOUT_S = 8.0                     # config/music.yaml verify.timeout_s (pre-M42 same-item hint)
DEVICE_SLACK_S = 5.0                       # the tracer's device-id join slack
# M11 shadow spans run after the reply; their MA commands are not the request's
SHADOW = ("music.decide", "music.shadow")
SEARCH_PARENTS = ("music.resolve", "music.pandora_station", "music.genre_plan")
MUSIC_INTERNALS = ("music.genre_plan", "music.resolve", "music.pandora_station")
QUIET_S = 300                              # bench: no production pipeline span this recently
BENCH_STAND_IN = ("Text is a stand-in for the blueprint hand-off: the row's text, plus ' in the "
                  "<origin.area>' when the area is set and the sentence names no player or room "
                  "(the blueprint picks its phrase from the live players). No device id is attached.")


# ── Tempo (read-only) ────────────────────────────────────────────────────────

def tempo_get(path: str, params: dict | None = None, timeout: float = 30):
    url = f"{TEMPO}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def tempo_search(q: str, start: float, end: float, limit: int = 500, spss: int = 3) -> dict:
    return tempo_get("/api/search", {"q": q, "start": int(start), "end": int(math.ceil(end)) + 1,
                                     "limit": limit, "spss": spss}) or {}


def tempo_trace(trace_id: str) -> dict | None:
    return tempo_get(f"/api/v2/traces/{trace_id}")


# ── stats ────────────────────────────────────────────────────────────────────

def pct(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100)."""
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = max(1, math.ceil(p / 100 * len(v)))
    return v[k - 1]


def dist(values: list[float]) -> dict:
    v = [x for x in values if x is not None]
    return {"n": len(v), "p50": pct(v, 50), "p90": pct(v, 90)}


# ── stages from spans ────────────────────────────────────────────────────────

def _stage(name: str, s0: float, s1: float, ref: float, **extra) -> dict:
    return {"stage": name, "start_ms": round((s0 - ref) * 1000), "ms": round((s1 - s0) * 1000),
            **{k: v for k, v in extra.items() if v is not None}}


def _ancestors(span: dict, by_id: dict) -> list[str]:
    out, seen = [], set()
    cur = by_id.get(span.get("parent_id"))
    while cur is not None and cur["span_id"] not in seen:
        seen.add(cur["span_id"])
        out.append(cur["name"])
        cur = by_id.get(cur.get("parent_id"))
    return out


LLM_FIGURES = ("llama.prompt_n", "llama.prompt_ms", "llama.cache_n", "llama.predicted_n",
               "llama.predicted_ms", "llama.draft_n", "llama.draft_n_accepted")


def _agent_of(span: dict, by_id: dict) -> str:
    """The agent an LLM call belongs to: its nearest agent.* ancestor."""
    return next((n.split(".", 1)[1] for n in _ancestors(span, by_id) if n.startswith("agent.")), "unknown")


def kronk_stages(ks: list[dict], ref: float) -> list[dict]:
    """Routing, each LLM round by agent (llm_<agent>_round_<n>, with
    llama.cpp's figures and its lock wait inside it), each tool, the tool
    service's music steps, MA searches, the play call, the verify (which
    contains the play call) and the verify lag (verify end minus the call's
    end), from one Kronk trace."""
    by_id = {s["span_id"]: s for s in ks if s.get("span_id")}
    out: list[dict] = []
    shadow = lambda s: s["name"] in SHADOW or any(a in SHADOW for a in _ancestors(s, by_id))  # noqa: E731
    for s in ks:
        n, a = s["name"], s["attrs"]
        if n == "routing.decide":
            out.append(_stage("routing", s["start_s"], s["end_s"], ref, rule=a.get("kronk.rule")))
        elif n.startswith("llm."):
            lock = next((c for c in ks if c.get("parent_id") == s["span_id"] and c["name"] == "lock.wait"), None)
            figs = {k.split(".", 1)[1]: a.get(k) for k in LLM_FIGURES if a.get(k) is not None}
            out.append(_stage(f"llm_{_agent_of(s, by_id)}_round_{a.get('kronk.round', '?')}",
                              s["start_s"], s["end_s"], ref,
                              model=a.get("gen_ai.request.model"), phase=a.get("kronk.phase"),
                              input_tokens=a.get("gen_ai.usage.input_tokens"),
                              cached_tokens=a.get("kronk.cached_tokens"),
                              output_tokens=a.get("gen_ai.usage.output_tokens"),
                              timings=figs or None,
                              timings_missing=a.get("kronk.timings_missing"),
                              lock_wait_ms=(a.get("kronk.wait_ms") if lock is None else
                                            lock["attrs"].get("kronk.wait_ms",
                                                              round((lock["end_s"] - lock["start_s"]) * 1000)))))
        elif n.startswith("tool."):
            out.append(_stage(n, s["start_s"], s["end_s"], ref))
        elif n in MUSIC_INTERNALS and not shadow(s):
            out.append(_stage(n, s["start_s"], s["end_s"], ref, outcome=a.get("music.outcome")))
    searches = [s for s in ks if s["name"] == "ma.command" and not shadow(s)
                and any(p in SEARCH_PARENTS for p in _ancestors(s, by_id))]
    if searches:
        s0, s1 = min(x["start_s"] for x in searches), max(x["end_s"] for x in searches)
        out.append(_stage("ma_searches", s0, s1, ref, n=len(searches),
                          longest_ms=round(max(x["end_s"] - x["start_s"] for x in searches) * 1000)))
    for s in ks:
        if s["name"] == "music.play_verified":
            call = next((c for c in ks if c.get("parent_id") == s["span_id"] and c["name"] == "ha.call_service"
                         and c["attrs"].get("ha.service") == "play_media"), None)
            if call:
                out.append(_stage("play_call", call["start_s"], call["end_s"], ref))
            out.append(_stage("verify", s["start_s"], s["end_s"], ref, outcome=s["attrs"].get("music.outcome"),
                              target=s["attrs"].get("music.entity")))
            if call:      # the poll's own time, after the call returned (M42 fix 1, S2)
                out.append(_stage("verify_lag", call["end_s"], s["end_s"], ref))
    return sorted(out, key=lambda x: x["start_ms"])


def _pipeline_span(ks: list[dict]) -> dict | None:
    return next((s for s in ks if s["name"].startswith("pipeline.")), None)


def _phrase(s: str | None) -> str:
    return " ".join(convert.norm_words(s))


def join_check(heard: str | None, heard_chars: int | None, ks: list[dict] | None) -> dict:
    """Criterion 1: the joined trace's kronk.input holds the heard sentence
    (normalized containment), or, before text recording, input_chars >= heard_chars."""
    p = _pipeline_span(ks or [])
    if p is None:
        return {"holds": None, "check": "no_trace"}
    inp = p["attrs"].get("kronk.input")
    if inp is not None and heard:
        return {"holds": _phrase(heard) in _phrase(inp), "check": "containment"}
    ic = p["attrs"].get("kronk.input_chars")
    if ic is not None and heard_chars is not None:
        return {"holds": ic >= heard_chars, "check": "chars", "input_chars": ic, "heard_chars": heard_chars}
    return {"holds": None, "check": "no_text"}


# ── report: one voice run ────────────────────────────────────────────────────

def find_handoff(bp_spans: list[dict]) -> tuple[list[str], dict | None]:
    root = next((s for s in bp_spans if s["name"] == "blueprint.run"), None)
    if root is None:
        return [], None
    payload = tempo_search(convert.handoff_query(HANDOFF_SERVICE), root["start_s"] - 1,
                           root["end_s"] + 1, limit=20, spss=10)
    return convert.select_handoff(convert.search_candidates(payload), root["start_s"], root["end_s"]), root


def find_by_device(device: str, intent: dict, service: str) -> list[str]:
    q = (f'{{ resource.service.name = "{service}" && name =~ "pipeline\\\\..*" '
         f'&& span.kronk.origin.device_id = "{device}" }}')
    s0, s1 = intent["start_s"] - DEVICE_SLACK_S, intent["end_s"] + DEVICE_SLACK_S
    out = []
    for tid, t0, _ in convert.search_candidates(tempo_search(q, s0, s1, limit=10)):
        if s0 <= t0 <= s1 and tid not in out:
            out.append(tid)
    return out


def measure_run(voice_payload: dict, service: str, fetch=tempo_trace, handoff=find_handoff,
                by_device=find_by_device) -> dict:
    """One voice run's row. The fetchers are seams for the tests."""
    vs = convert.flat_spans(voice_payload)
    root = next((s for s in vs if s["name"] == "voice.run"), None)
    if root is None:
        return {"error": "no voice.run span"}
    a = root["attrs"]
    handled = a.get("voice.handled_by")
    heard = a.get("voice.transcript")
    row: dict = {"run_id": a.get("ha.pipeline_run_id"), "voice_trace_id": None, "path": handled,
                 "pipeline": a.get("ha.pipeline_name"),
                 "start": dt.datetime.fromtimestamp(root["start_s"], dt.timezone.utc).isoformat(timespec="seconds"),
                 "heard_chars": a.get("voice.transcript_chars")}
    intent = next((s for s in vs if s["name"] == "voice.intent"), None)
    listen_end = convert.listen_end_s(vs)
    ref = listen_end if listen_end is not None else root["start_s"]
    if listen_end is None:
        row["ref"] = "voice.run start (no voice.stt.listen)"

    bp_spans = None
    if a.get("ha.blueprint_trace_id"):
        bp_payload = fetch(a["ha.blueprint_trace_id"])
        bp_spans = convert.flat_spans(bp_payload) if bp_payload else None

    kronk_ids: list[str] = []
    if handled == "blueprint_then_kronk":
        kronk_ids, _ = handoff(bp_spans or [])
        row["join"] = {"rule": "handoff", "matches": len(kronk_ids), "trace_ids": kronk_ids}
        if not bp_spans:
            row["join"]["reason"] = "no blueprint trace"
    elif handled == "kronk":
        if a.get("kronk.trace_id"):
            kronk_ids = [a["kronk.trace_id"]] + [t for t in (a.get("kronk.trace_ids") or []) if t != a["kronk.trace_id"]]
            row["join"] = {"rule": "device_id (recorded)", "matches": a.get("kronk.join_matches", len(kronk_ids)),
                           "trace_ids": kronk_ids}
        elif a.get("kronk.origin.device_id") and intent:
            kronk_ids = by_device(a["kronk.origin.device_id"], intent, service)
            row["join"] = {"rule": "device_id (searched)", "matches": len(kronk_ids), "trace_ids": kronk_ids}
    ks = None
    if kronk_ids:
        kp = fetch(kronk_ids[0])
        ks = convert.flat_spans(kp) if kp else None
    if row.get("join") is not None and len(kronk_ids) > 1:
        row["join"]["ambiguous"] = True

    tools = [s["name"][5:] for s in ks or [] if s["name"].startswith("tool.")]
    row["music_run"] = handled in ("blueprint", "blueprint_then_kronk") or \
        (handled == "kronk" and "play_music" in tools)
    if not row["music_run"]:
        return row
    if handled == "blueprint_then_kronk":
        row["join"].update(join_check(heard, a.get("voice.transcript_chars"), ks))

    # stages, in time order
    st: list[dict] = []
    for name in ("voice.stt.listen", "voice.stt.transcribe"):
        s = next((x for x in vs if x["name"] == name), None)
        if s:
            st.append(_stage(name.rsplit(".", 1)[1], s["start_s"], s["end_s"], ref))
    p = _pipeline_span(ks or [])
    bp_root = next((s for s in bp_spans or [] if s["name"] == "blueprint.run"), None)
    if bp_root is not None:
        row["bp_trigger"] = bp_root["attrs"].get("bp.trigger_id")
    if handled == "blueprint_then_kronk":
        row["handoff"] = handoff_kind(row.get("bp_trigger"), bp_spans or [])
    if handled == "blueprint" and bp_spans:
        if intent and bp_root:
            st.append(_stage("ha_intent_before_blueprint", intent["start_s"], bp_root["start_s"], ref))
        for s in bp_spans:
            if s["name"] == "ha.music_assistant.play_media":
                st.append(_stage("play_call", s["start_s"], s["end_s"], ref))
            elif s["name"] == "bp.wait":
                st.append(_stage("verify", s["start_s"], s["end_s"], ref, completed=s["attrs"].get("bp.wait_completed")))
    elif p is not None and intent is not None:
        attempt = None
        if handled == "blueprint_then_kronk" and bp_spans and bp_root:
            hand = next((s for s in bp_spans if s["name"] == "bp.handoff_kronk"), None)
            played_first = any(s["name"] == "ha.music_assistant.play_media" for s in bp_spans)
            if hand and played_first:      # album / radio trigger: the blueprint tried first
                attempt = _stage("blueprint_attempt", bp_root["start_s"], hand["start_s"], ref,
                                 trigger=bp_root["attrs"].get("bp.trigger_id"))
        before = _stage("ha_intent_before_handoff" if handled == "blueprint_then_kronk" else "ha_intent_before_kronk",
                        intent["start_s"], p["start_s"], ref)
        if attempt:
            before["ms"] -= attempt["ms"]
            before["excludes"] = "blueprint_attempt"
            st.append(attempt)
        st.append(before)
    if ks:
        st.extend(kronk_stages(ks, ref))
        roots = [s for s in ks if not s["parent_id"]] or [min(ks, key=lambda s: s["start_s"])]
        # a cross-check only (criterion 3), never a stage end: a root can run on long after the reply
        row["kronk_root_end_from_speech_ms"] = round((max(s["end_s"] for s in roots) - ref) * 1000)
    row["stages"] = sorted(st, key=lambda x: x["start_ms"])

    # end of speech to playing
    m = convert.blueprint_music(bp_spans or []) if handled == "blueprint" else \
        (convert.kronk_music(ks, VERIFY_TIMEOUT_S) if ks else {"path": "kronk", "reason": "no_kronk_trace"})
    row["media_type"] = m.get("media_type")
    row["target"] = m.get("target")
    fig: dict = {}
    if a.get("music.speech_to_playing_ms") is not None:      # measured live by the tracer (M42)
        fig = {"ms": a["music.speech_to_playing_ms"], "source": a.get("music.speech_to_playing_source")}
        if a.get("music.verifier_speech_to_playing_ms") is not None:
            fig["verifier_ms"] = a["music.verifier_speech_to_playing_ms"]
    elif listen_end is not None and m.get("verifier_end_s") is not None:
        ms = round((m["verifier_end_s"] - listen_end) * 1000)
        fig = {"ms": ms, "source": "bp_wait" if m["path"] == "blueprint" else "verifier", "verifier_ms": ms}
    else:
        fig = {"ms": None, "reason": a.get("music.no_playing") or m.get("reason") or
               ("no_listen_end" if listen_end is None else "unknown")}
    if m.get("suspect_same_item"):
        fig["suspect_same_item"] = True
    row["speech_to_playing"] = fig

    # played against asked
    if a.get("music.verdict"):
        row["verdict"] = {"verdict": a["music.verdict"], "source": "tracer"}
    else:
        row["verdict"] = {"verdict": None, "source": "proxy_corrected_by",
                          "corrected": bool(a.get("voice.corrected_by")),
                          "corrected_by": a.get("voice.corrected_by")}
    return row


# Blueprint change 16 (M43): trigger types the blueprint may hand straight to
# Kronk (kronk_plans_types). A planned hand-off has one of these triggers and
# neither a blueprint play_media nor change 13's playlist library lookup; any
# other hand-off (loose, catch-all, a failed play, an unowned playlist) is
# "other". They take different routes, so summarize reports them apart.
PLANNABLE = ("album", "track", "artist", "radio", "playlist")


def handoff_kind(trigger: str | None, bp_spans: list[dict]) -> str:
    names = {s["name"] for s in bp_spans}
    tried = names & {"ha.music_assistant.play_media", "ha.music_assistant.get_library"}
    return "planned" if trigger in PLANNABLE and not tried else "other"


def _utc(s: str) -> float:
    """YYYY-MM-DD (midnight UTC) or an ISO time (UTC when it names no zone)."""
    t = dt.datetime.fromisoformat(s + "T00:00:00" if len(s) == 10 else s)
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).timestamp()


def voice_traces(tracer_service: str, since: float, until: float, step_s: int = 6 * 3600) -> list[tuple[str, float]]:
    q = f'{{ resource.service.name = "{tracer_service}" && name = "voice.run" }}'
    found: dict[str, float] = {}
    t = since
    while t < until:
        end = min(t + step_s, until)
        for tr in tempo_search(q, t, end, limit=1000, spss=1).get("traces") or []:
            tid = str(tr["traceID"]).lower().zfill(32)
            found.setdefault(tid, int(tr.get("startTimeUnixNano", 0)) / 1e9)
        t = end
    return sorted(((tid, t0) for tid, t0 in found.items() if since <= t0 < until), key=lambda x: x[1])


def _is_llm_round(stage: str) -> bool:
    return stage.startswith("llm_") and "_round_" in stage


STAGE_NOTES = [
    "verify contains play_call on the Kronk path (music.play_verified wraps the play_media call); "
    "verify_lag is verify end minus the call's end, the poll's own time. Do not add verify and play_call.",
    "the blueprint's verify (bp.wait) reads 0 ms: music_assistant.play_media returns after the player "
    "has changed, so the blueprint's time is in play_call.",
    "llm_<agent>_round_<n>: LLM calls by agent (the agent.* parent), so a coordinator call and a "
    "delegated agent's call are separate stages; llm_round_any is every LLM call.",
]


SUMMARY_BUCKETS = (
    ("blueprint", lambda r: r.get("path") == "blueprint"),
    ("blueprint_then_kronk", lambda r: r.get("path") == "blueprint_then_kronk"),
    # M43: the hand-off split by planned (change 16) and other; see handoff_kind
    ("blueprint_then_kronk:planned", lambda r: r.get("path") == "blueprint_then_kronk"
     and r.get("handoff") == "planned"),
    ("blueprint_then_kronk:other", lambda r: r.get("path") == "blueprint_then_kronk"
     and r.get("handoff") != "planned"),
    ("kronk", lambda r: r.get("path") == "kronk"),
)


def summarize(runs: list[dict]) -> dict:
    out: dict = {}
    for path, keep in SUMMARY_BUCKETS:
        rs = [r for r in runs if r.get("music_run") and keep(r)]
        stages: dict[str, list] = {}
        llm: dict[str, list] = {"prompt_ms": [], "predicted_ms": [], "prompt_n": [], "cache_n": []}
        for r in rs:
            for s in r.get("stages") or []:
                stages.setdefault(s["stage"], []).append(s["ms"])
                if _is_llm_round(s["stage"]):
                    stages.setdefault("llm_round_any", []).append(s["ms"])
                    for k in llm:
                        if (s.get("timings") or {}).get(k) is not None:
                            llm[k].append(s["timings"][k])
                    if s.get("lock_wait_ms") is not None:
                        stages.setdefault("lock_wait (inside rounds)", []).append(s["lock_wait_ms"])
        figs = [r["speech_to_playing"] for r in rs if r.get("speech_to_playing", {}).get("ms") is not None]
        by_src: dict[str, list] = {}
        for f in figs:
            by_src.setdefault(f["source"], []).append(f["ms"])
        verdicts: dict[str, int] = {}
        proxy = {"music_runs": 0, "corrected": 0}
        wrong_track_album = 0
        for r in rs:
            v = r.get("verdict") or {}
            if v.get("source") == "tracer":
                verdicts[v["verdict"]] = verdicts.get(v["verdict"], 0) + 1
                if v["verdict"] == "none" and r.get("media_type") in ("track", "album"):
                    wrong_track_album += 1
            else:
                proxy["music_runs"] += 1
                proxy["corrected"] += bool(v.get("corrected"))
        no_fig: dict[str, int] = {}
        for r in rs:
            f = r.get("speech_to_playing") or {}
            if f.get("ms") is None:
                no_fig[f.get("reason") or "unknown"] = no_fig.get(f.get("reason") or "unknown", 0) + 1
        out[path] = {
            "runs": len(rs),
            "stages": {k: dist(v) for k, v in stages.items()},
            "llm_timings": {k: dist(v) for k, v in llm.items()},
            "speech_to_playing": {"all": dist([f["ms"] for f in figs]),
                                  **{f"source={k}": dist(v) for k, v in by_src.items()}},
            "no_playing_figure": no_fig,
            "verdicts": verdicts,
            "suspected_wrong_successes_track_album": wrong_track_album,
            "verdict_proxy (corrected runs among music runs)": proxy,
        }
    return out


def report(args) -> int:
    svc = SERVICES[args.service]
    since = _utc(args.since)
    until = (_utc(args.until) + (86400 if len(args.until) == 10 else 0)) if args.until else time.time()
    found = voice_traces(svc["tracer"], since, until)
    print(f"music_stages report: {len(found)} voice runs from {svc['tracer']} "
          f"{dt.datetime.fromtimestamp(since, dt.timezone.utc):%Y-%m-%d} .. "
          f"{dt.datetime.fromtimestamp(until, dt.timezone.utc):%Y-%m-%d %H:%M} UTC")
    runs, tiers = [], {}
    for i, (tid, _) in enumerate(found):
        payload = tempo_trace(tid)
        if not payload:
            runs.append({"voice_trace_id": tid, "error": "trace not found"})
            continue
        row = measure_run(payload, svc["kronk"])
        row["voice_trace_id"] = tid
        tiers[row.get("path")] = tiers.get(row.get("path"), 0) + 1
        runs.append(row)
        if (i + 1) % 20 == 0:
            print(f"  {i + 1}/{len(found)}")
    music = [r for r in runs if r.get("music_run")]
    result = {
        "meta": {"mode": "report", "service": args.service, "tracer_service": svc["tracer"],
                 "since": args.since, "until": args.until or "now",
                 "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                 "git_commit": _git_commit(), "tempo": TEMPO,
                 "voice_runs_by_tier": tiers,
                 "music_runs_by_path": {p: sum(1 for r in music if r["path"] == p)
                                        for p in ("blueprint", "blueprint_then_kronk", "kronk")},
                 "notes": ["offsets are from end of speech (end of voice.stt.listen)",
                           "percentiles are nearest-rank",
                           "verdict source 'tracer' is measured live (M42 tracer); "
                           "'proxy_corrected_by' is the stand-in for runs recorded before it",
                           "lock_wait is inside its LLM round, not added to it",
                           "MA searches are ma.command spans under music.resolve, music.pandora_station "
                           "or music.genre_plan; the M11 shadow's are excluded", *STAGE_NOTES]},
        "summary": summarize(runs),
        "runs": music,
        "not_music": [{"run_id": r.get("run_id"), "path": r.get("path"), "start": r.get("start")}
                      for r in runs if not r.get("music_run")],
    }
    _write(args, result)
    return 0


# ── bench (dev only, dry run) ────────────────────────────────────────────────

def bench_rows(corpus: Path, ids: list[str] | None = None,
               tags: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    rows = [json.loads(line) for line in corpus.read_text().splitlines() if line.strip()]
    rows = [r for r in rows if (r.get("expect") or {}).get("tool") == "play_music"]
    if ids:
        rows = [r for r in rows if r["id"] in set(ids)]
    if tags:
        rows = [r for r in rows if set(tags) & set(r.get("tags") or [])]
    keep, skipped = [], []
    for r in rows:
        rtags = set(r.get("tags") or [])
        graded = GRADED_TAG in rtags          # sent with its history (M61-step2)
        if r.get("history") and not graded:
            skipped.append({"id": r["id"], "reason": "has a history (voice_replay --history covers it)"})
        elif (rtags & {"needs-context", "url"}) and not (graded and r.get("history")):
            skipped.append({"id": r["id"], "reason": f"tagged {sorted(rtags & {'needs-context', 'url'})}"})
        else:
            keep.append(r)
    return keep, skipped


def bench_text(row: dict, places: list[str], no_area_room: str | None = None) -> str:
    """The stand-in for the blueprint hand-off's text (M42 rulings, "Bench").
    `no_area_room` (M43 scope 9) is the room a row with no origin.area is
    sent to; unset, such a row goes bare (M42's behaviour)."""
    text = row["text"]
    if row.get("history"):
        # A follow-up sent with its history (M61-step2): the earlier turns
        # name the speaker; a room appended to "Try that again." would not.
        return text
    area = (row.get("origin") or {}).get("area") or no_area_room
    said = _phrase(text)
    names_place = any(_phrase(p) and f" {_phrase(p)} " in f" {said} " for p in places)
    if area and not names_place:
        return text.rstrip() + f" in the {area}"
    return text


def known_places(corpus_rows: list[dict], states: list[dict]) -> list[str]:
    out = {(r.get("origin") or {}).get("area") for r in corpus_rows} - {None}
    out |= {a.split()[0] for a in list(out)}
    for s in states:
        if s["entity_id"].startswith("media_player."):
            fn = (s.get("attributes") or {}).get("friendly_name")
            if fn:
                out.add(fn)
    return sorted(out)


def ma_playing(states: list[dict]) -> list[str]:
    """Music Assistant queues that are playing (a TV app on a Shield is not music)."""
    return [s["entity_id"] for s in states if s["entity_id"].startswith("media_player.")
            and s.get("state") in vr.ACTIVE_STATES
            and (s.get("attributes") or {}).get("app_id") == "music_assistant"]


def busy_satellites(states: list[dict]) -> list[str]:
    return [s["entity_id"] for s in states if s["entity_id"].startswith("assist_satellite.")
            and s.get("state") not in ("idle", "unavailable", "unknown")]


def prod_pipeline_spans(start: float, end: float) -> list[tuple[float, float]]:
    q = f'{{ resource.service.name = "{HANDOFF_SERVICE}" && name =~ "pipeline\\\\..*" }}'
    out = []
    for tr in tempo_search(q, start, end, limit=200, spss=3).get("traces") or []:
        for ss in tr.get("spanSets") or ([tr["spanSet"]] if tr.get("spanSet") else []):
            for sp in ss.get("spans") or []:
                t0 = int(sp.get("startTimeUnixNano") or 0) / 1e9
                out.append((t0, t0 + int(sp.get("durationNanos") or 0) / 1e9))
    return sorted(set(out))


def gate(target: dict, token: str) -> list[str]:
    """Why a row may not be sent now; empty when it may."""
    vr.require_dry_run(target)                         # raises Refused
    states = vr.http_json(f"{vr.HA_REST}/api/states", token)
    why = []
    if busy_satellites(states):
        why.append(f"assist satellite busy: {busy_satellites(states)}")
    now = time.time()
    recent = prod_pipeline_spans(now - QUIET_S, now)
    if recent:
        why.append(f"production Kronk pipeline span {now - recent[-1][0]:.0f}s ago")
    return why


def wait_for_trace(trace_id: str, timeout: float = 30) -> list[dict] | None:
    deadline = time.monotonic() + timeout
    last = -1
    while time.monotonic() < deadline:
        payload = tempo_trace(trace_id)
        spans = convert.flat_spans(payload) if payload else []
        if _pipeline_span(spans) and len(spans) == last:
            return spans
        last = len(spans)
        time.sleep(1.5)
    return convert.flat_spans(tempo_trace(trace_id) or {}) or None


def bench_verdict(text: str, ks: list[dict], expect_pick: dict | None = None) -> dict:
    """The played-against-asked verdict from the dev trace. `expect_pick`
    (a corpus row's expect.pick, work item M46: {kind, provider}) is
    compared with the dry-run span's music.pick_kind / music.pick_provider:
    `pick_ok` true when every field it names matches."""
    dry = [s for s in ks if s["name"] == "music.dry_run"]
    if not dry:
        played = any(s["name"] == "tool.play_music" for s in ks)
        status = [s["attrs"].get("http.status_code") for s in ks if s["name"] == "POST /music"]
        why = (f" (POST /music answered {status[-1]})" if status and status[-1] != 200 else
               "" if played else " (no play_music call)")
        return {"verdict": None, "reason": "no music.dry_run span" + why}
    d = dry[-1]["attrs"]
    genre = d.get("music.pick_kind") is not None or any(
        s["name"] == "music.genre_plan" and s["attrs"].get("music.outcome") == "picks" for s in ks)
    station = d.get("music.station")
    mt = "genre" if genre else "radio" if station else (d.get("music.resolved_type") or d.get("music.would_media_type"))
    name, artist = d.get("music.resolved_name"), d.get("music.resolved_artist")
    out = {"media_type": mt, "resolved_name": name, "resolved_artist": artist, "station": station}
    if d.get("music.pick_kind") is not None:
        out["pick"] = {"kind": d.get("music.pick_kind"), "provider": d.get("music.pick_provider")}
    if expect_pick:
        got = out.get("pick") or {}
        out["pick_expected"] = dict(expect_pick)
        out["pick_ok"] = all(got.get(k) == v for k, v in expect_pick.items())
    if mt in convert.NAMED_VERDICT_TYPES:
        out["verdict"] = mt
    elif not name:
        out["verdict"] = "no_state"
        out["reason"] = "nothing resolved (MA's top hit would play)"
    else:
        out["verdict"] = convert.played_verdict(
            text, mt, title=name if mt not in ("album", "artist") else None,
            album=name if mt == "album" else None, artist=artist or (name if mt == "artist" else None))
    return {k: v for k, v in out.items() if v is not None}


# ── accept sets (work item M61-step2) ────────────────────────────────────────

GRADED_TAG = "m61-graded"
_NAME_KINDS = {"station": "radio", "artist": "artist", "playlist": "playlist"}   # taste.Pick.kind
_SUBTITLE_RE = re.compile(r"\s*(?:[(\[].*|\s-\s.*)$")
_PICK_LABEL_RE = re.compile(r"would play (?P<label>.+?)(?:, for .*?)? on .+?\. Nothing was sent")


def fold(s: str | None) -> str:
    """tool_service/music_resolve.fold, copied: this script runs on the
    system python, which cannot import tool_service (no ruamel).
    tests/test_m61s2_bench.py checks the two agree."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[4:] if s.startswith("the ") else s


def _credits(s: str | None) -> set[str]:
    return {p for p in fold(s).split(" and ") if p}


def accept_matches(item: dict, played: dict) -> bool:
    """One accept item against the item the dry run would have played
    ({name, artist, media_type}). Names fold equal (or equal once a subtitle
    MA's name carries is dropped); `contains` is a folded substring of the
    name; every credited artist the item names is credited on the played
    item (an artist played is its own credit); a type, when given, equal."""
    name, mt = played.get("name"), played.get("media_type")
    artist = played.get("artist") or (name if mt == "artist" else None)
    if item.get("media_type") and item["media_type"] != mt:
        return False
    if item.get("contains") and fold(item["contains"]) not in fold(name):
        return False
    if item.get("name") and fold(item["name"]) not in (fold(name), fold(_SUBTITLE_RE.sub("", name or ""))):
        return False
    if item.get("artist") and not (_credits(item["artist"]) <= _credits(artist)):
        return False
    return bool(name)


def grade(accept: list, played: dict | None) -> str:
    """accepted | wrong | not_found for a row's expect.accept."""
    if played is None:
        return "accepted" if "not_found" in accept else "not_found"
    items = [a for a in accept if isinstance(a, dict)]
    return "accepted" if any(accept_matches(a, played) for a in items) else "wrong"


def played_item(verdict: dict, dry_details: list[str]) -> dict | None:
    """The item the dry run would have played, from bench_verdict's fields
    (and, for a genre pick, its label in the dry-run sentence), or None when
    nothing would have played."""
    if not verdict or verdict.get("verdict") is None and "media_type" not in verdict:
        return None
    if verdict.get("pick"):
        m = _PICK_LABEL_RE.search(dry_details[-1]) if dry_details else None
        return {"name": m.group("label") if m else None, "artist": None,
                "media_type": _NAME_KINDS.get(verdict["pick"].get("kind"))}
    if verdict.get("station") and not verdict.get("resolved_name"):
        return {"name": verdict["station"], "artist": None, "media_type": "radio"}
    return {"name": verdict.get("resolved_name"), "artist": verdict.get("resolved_artist"),
            "media_type": verdict.get("media_type") if verdict.get("media_type") != "genre" else None}


def ending(ks: list[dict], played: dict | None) -> str:
    """How the run ended: played (a dry-run play), undecided (candidates were
    offered and nothing played), not_found (play_music ran, nothing played),
    no_play_call."""
    if played is not None:
        return "played"
    if any(s["name"] == "music.undecided" for s in ks):
        return "undecided"
    if any(s["name"] == "tool.play_music" for s in ks):
        return "not_found"
    return "no_play_call"


def bench(args) -> int:
    target = vr.history_target(args.kronk_url)
    ts = vr.require_dry_run(target)
    vr.require_text_logs(target)
    token = vr.ha_token()
    corpus = Path(args.corpus) if args.corpus else vr.CORPUS
    all_rows = [json.loads(line) for line in corpus.read_text().splitlines() if line.strip()]
    rows, skipped = bench_rows(corpus, args.id, args.tag)
    if args.limit:
        rows = rows[:args.limit]
    states = vr.http_json(f"{vr.HA_REST}/api/states", token)
    places = known_places(all_rows, states)
    if args.no_area_room:
        places = sorted(set(places) | {args.no_area_room})
    before = vr.player_snapshot(token)
    ma_before = {e: before[e] for e in before if e in {s["entity_id"] for s in states
                 if (s.get("attributes") or {}).get("app_id") == "music_assistant"}}
    started = time.time()
    result = {"meta": {"mode": "bench", "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                       "target": target, "tool_service_health": ts, "corpus": str(corpus),
                       "git_commit": _git_commit(), "rows": len(rows), "skipped": skipped,
                       "stand_in": BENCH_STAND_IN, "no_area_room": args.no_area_room,
                       "ma_playing_at_start": ma_playing(states),
                       "notes": ["offsets are from the start of the dev pipeline span",
                                 "no listen, transcribe, HA intent, play call, verify or playing: dry run",
                                 "percentiles are nearest-rank", STAGE_NOTES[2]]},
             "runs": []}
    print(f"music_stages bench: {target['kronk_url']}/voice/api/chat, dry run on, {len(rows)} rows "
          f"({len(skipped)} skipped)")
    code = 0
    try:
        for row in rows:
            waited = 0.0
            while (why := gate(target, token)):
                if waited >= args.gate_wait:
                    raise vr.Stopped(f"gate still closed before {row['id']} after {waited:.0f}s: {'; '.join(why)}")
                print(f"  waiting ({'; '.join(why)})")
                time.sleep(30)
                waited += 30
            text = bench_text(row, places, args.no_area_room)
            t_start = time.time()
            t0 = time.monotonic()
            try:
                history = ([{"role": m["role"], "content": m["content"]} for m in row["history"]]
                           if row.get("history") and GRADED_TAG in (row.get("tags") or []) else [])
                http, body = vr.post_json(target["kronk_url"] + "/voice/api/chat",
                                          {"model": "kronk",
                                           "messages": history + [{"role": "user", "content": text}],
                                           "stream": False}, timeout=args.timeout)
            except (OSError, ValueError) as e:
                http, body = 0, {"error": str(e)[:200]}
            latency = round(time.monotonic() - t0, 2)
            t_end = time.time()
            reply = ((body or {}).get("message") or {}).get("content") or ""
            kev = vr.kronk_evidence(target["orchestrator"], target["tool_service"], t_start, text)
            rec = {"id": row["id"], "text_sent": text, "stand_in": text != row["text"], "http": http,
                   "origin_area": (row.get("origin") or {}).get("area"),
                   "latency_s": latency, "reply": reply[:300], "trace_id": kev["trace_id"],
                   "rule": f"{kev['route']}/{kev['rule']}", "tools": kev["tools"],
                   "expect": {k: row["expect"].get(k) for k in ("media_type", "kind", "name", "pick")
                              if row["expect"].get(k)},
                   "window": [t_start, t_end]}
            ks = wait_for_trace(kev["trace_id"]) if kev["trace_id"] else None
            if ks:
                p = _pipeline_span(ks)
                rec["stages"] = kronk_stages(ks, p["start_s"])
                rec["verdict"] = bench_verdict(row["text"], ks, row["expect"].get("pick"))
                if row.get("history"):
                    rec["history_turns"] = len(row["history"])
                if "accept" in row["expect"]:
                    dry = [d.get("detail") or "" for d in kev.get("dry_run") or []]
                    played = played_item(rec["verdict"], dry)
                    rec["played"] = played
                    rec["ending"] = ending(ks, played)
                    rec["candidate_rounds"] = sum(1 for s in ks if s["name"] == "music.undecided")
                    rec["grade"] = grade(row["expect"]["accept"], played)
                    rec["then"] = (row.get("ref") or {}).get("then")
            else:
                rec["stages"] = []
                rec["verdict"] = {"verdict": None, "reason": "no trace" if not kev["trace_id"] else "trace not in Tempo"}
                if "accept" in row["expect"]:
                    rec["grade"], rec["then"] = None, (row.get("ref") or {}).get("then")
            result["runs"].append(rec)
            v = rec["verdict"].get("verdict") or rec["verdict"].get("reason")
            if "grade" in rec:
                v = f"{v}; {rec.get('ending')} -> {rec['grade']} (then {rec['then']})"
            if "pick_ok" in rec["verdict"]:
                v = f"{v}, pick {'ok' if rec['verdict']['pick_ok'] else 'WRONG'} {rec['verdict'].get('pick')}"
            print(f"  {row['id']:40s} {latency:5.1f}s  {rec['rule']:22s} verdict {v}")
            after = vr.player_snapshot(token)
            changed = vr.snapshot_diff(ma_before, {e: after.get(e) for e in ma_before})
            if changed:
                raise vr.Stopped(f"a Music Assistant player changed after {row['id']}: {changed}")
    except vr.Stopped as e:
        result["meta"]["stopped"] = str(e)
        print(f"music_stages bench: STOPPED: {e}")
        code = 3
    # flag rows that overlapped production work on the shared llama.cpp server
    if result["runs"]:
        prod = prod_pipeline_spans(started - 5, time.time())
        for rec in result["runs"]:
            a, b = rec.pop("window")
            hits = [p for p in prod if p[0] < b and p[1] > a]
            if hits:
                rec["overlapped_production"] = len(hits)
    result["meta"]["finished"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    result["summary"] = bench_summary(result["runs"])
    _write(args, result)
    return code


def bench_summary(runs: list[dict]) -> dict:
    stages: dict[str, list] = {}
    llm: dict[str, list] = {"prompt_ms": [], "predicted_ms": [], "prompt_n": [], "cache_n": []}
    verdicts: dict[str, int] = {}
    picks: dict[str, int] = {}          # rows with expect.pick: the pick matched or not (M46)
    for r in runs:
        for s in r.get("stages") or []:
            stages.setdefault(s["stage"], []).append(s["ms"])
            if _is_llm_round(s["stage"]):
                stages.setdefault("llm_round_any", []).append(s["ms"])
            for k in llm:
                if (s.get("timings") or {}).get(k) is not None:
                    llm[k].append(s["timings"][k])
        v = (r.get("verdict") or {}).get("verdict") or f"none: {(r.get('verdict') or {}).get('reason')}"
        verdicts[v] = verdicts.get(v, 0) + 1
        if "pick_ok" in (r.get("verdict") or {}):
            k = "ok" if r["verdict"]["pick_ok"] else "wrong"
            picks[k] = picks.get(k, 0) + 1
    # rows by the corpus row's own area, reported apart (M43 scope 9: office rows keep
    # satellite1, unavailable on dev; rows with no area take --no-area-room when given)
    by_area: dict[str, dict] = {}
    for r in runs:
        k = r.get("origin_area") or "(no area)"
        b = by_area.setdefault(k, {"rows": 0, "http": {}, "verdicts": {}, "_lat": []})
        b["rows"] += 1
        b["http"][str(r.get("http"))] = b["http"].get(str(r.get("http")), 0) + 1
        v = (r.get("verdict") or {}).get("verdict") or f"none: {(r.get('verdict') or {}).get('reason')}"
        b["verdicts"][v] = b["verdicts"].get(v, 0) + 1
        b["_lat"].append(r.get("latency_s"))
    for b in by_area.values():
        b["latency_s"] = dist(b.pop("_lat"))
    out = {"rows": len(runs), "latency_s": dist([r.get("latency_s") for r in runs]),
           "stages": {k: dist(v) for k, v in stages.items()},
           "llm_timings": {k: dist(v) for k, v in llm.items()}, "verdicts": verdicts, "expect_pick": picks,
           "by_origin_area": dict(sorted(by_area.items())),
           "overlapped_production": sum(1 for r in runs if r.get("overlapped_production"))}
    graded = [r for r in runs if "grade" in r]
    if graded:
        out["accept"] = accept_summary(graded)
    return out


def accept_summary(graded: list[dict]) -> dict:
    """Grades over the rows with an accept set (M61-step2): counts, the
    criteria's two groups by the production outcome ("then": W and X were
    failures; R and N were right), and latency apart for rows with and
    without a candidate round."""
    def count(rows):
        c: dict[str, int] = {}
        for r in rows:
            k = r.get("grade") or "error"
            c[k] = c.get(k, 0) + 1
        return c
    fails = [r for r in graded if r.get("then") in ("W", "X")]
    rights = [r for r in graded if r.get("then") in ("R", "N")]
    return {"rows": len(graded), "grades": count(graded),
            "then_failures": {"rows": len(fails), "grades": count(fails)},
            "then_right": {"rows": len(rights), "grades": count(rights)},
            "endings": count([{"grade": r.get("ending")} for r in graded]),
            "latency_s_no_candidate_round": dist([r.get("latency_s") for r in graded
                                                  if r.get("grade") and not r.get("candidate_rounds")]),
            "latency_s_candidate_round": dist([r.get("latency_s") for r in graded if r.get("candidate_rounds")])}


# ── output ───────────────────────────────────────────────────────────────────

def _git_commit() -> str:
    return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


def markdown(result: dict) -> str:
    m = result["meta"]
    lines = [f"# music_stages {m['mode']}: {m.get('since', m.get('started'))} .. {m.get('until', m.get('finished'))}",
             "", f"Generated by `scripts/music_stages.py {m['mode']}` at commit {m.get('git_commit')}. "
             "Times in ms; percentiles nearest-rank. JSON beside this file.", ""]
    if m["mode"] == "report":
        lines += [f"Voice runs by tier: {json.dumps(m['voice_runs_by_tier'])}. "
                  f"Music runs by path: {json.dumps(m['music_runs_by_path'])}.", ""]
        lines += [f"- {n}" for n in STAGE_NOTES] + [""]
        for path, s in result["summary"].items():
            lines += [f"## {path} ({s['runs']} runs)", "", "| stage | n | p50 | p90 |", "|---|---|---|---|"]
            for k, d in s["stages"].items():
                lines.append(f"| {k} | {d['n']} | {d['p50']} | {d['p90']} |")
            for k, d in s["speech_to_playing"].items():
                lines.append(f"| end of speech to playing ({k}) | {d['n']} | {d['p50']} | {d['p90']} |")
            for k, d in s["llm_timings"].items():
                if d["n"]:
                    lines.append(f"| llama.cpp {k} | {d['n']} | {d['p50']} | {d['p90']} |")
            lines += ["", f"No playing figure: {json.dumps(s['no_playing_figure'])}. "
                      f"Verdicts (tracer): {json.dumps(s['verdicts'])}. "
                      f"Suspected wrong successes on track and album requests: "
                      f"{s['suspected_wrong_successes_track_album']}. "
                      f"Proxy (corrected among music runs): {json.dumps(s['verdict_proxy (corrected runs among music runs)'])}.", ""]
    else:
        s = result["summary"]
        lines += [m["stand_in"], "", *[f"- {n}" for n in m.get("notes", [])], "", f"Rows {s['rows']}, skipped {len(m['skipped'])}, overlapped production "
                  f"{s['overlapped_production']}.", "", "| stage | n | p50 | p90 |", "|---|---|---|---|"]
        for k, d in s["stages"].items():
            lines.append(f"| {k} | {d['n']} | {d['p50']} | {d['p90']} |")
        for k, d in s["llm_timings"].items():
            if d["n"]:
                lines.append(f"| llama.cpp {k} | {d['n']} | {d['p50']} | {d['p90']} |")
        lines += ["", f"Verdicts: {json.dumps(s['verdicts'])}.", ""]
        if s.get("accept"):
            a = s["accept"]
            lines += [f"Accept sets ({a['rows']} rows): {json.dumps(a['grades'])}. Then W/X "
                      f"({a['then_failures']['rows']}): {json.dumps(a['then_failures']['grades'])}. Then R/N "
                      f"({a['then_right']['rows']}): {json.dumps(a['then_right']['grades'])}. Endings: "
                      f"{json.dumps(a['endings'])}. Latency s, no candidate round: "
                      f"{json.dumps(a['latency_s_no_candidate_round'])}; with one: "
                      f"{json.dumps(a['latency_s_candidate_round'])}.", "",
                      "| row | then | ending | grade | played | latency s | rounds |", "|---|---|---|---|---|---|---|"]
            for r in result["runs"]:
                if "grade" in r:
                    p = r.get("played") or {}
                    what = " / ".join(str(p.get(k)) for k in ("media_type", "name", "artist") if p.get(k)) or "-"
                    lines.append(f"| {r['id']} | {r.get('then')} | {r.get('ending')} | {r.get('grade')} | "
                                 f"{what} | {r.get('latency_s')} | {r.get('candidate_rounds', '-')} |")
            lines.append("")
        if s.get("by_origin_area"):
            if m.get("no_area_room"):
                lines += [f"Rows with no origin area were sent \"in the {m['no_area_room']}\" (--no-area-room).", ""]
            lines += ["| origin area | rows | http | latency p50 s | p90 s | verdicts |", "|---|---|---|---|---|---|"]
            for k, b in s["by_origin_area"].items():
                lines.append(f"| {k} | {b['rows']} | {json.dumps(b['http'])} | {b['latency_s']['p50']} | "
                             f"{b['latency_s']['p90']} | {json.dumps(b['verdicts'])} |")
            lines.append("")
    return "\n".join(lines)


def _write(args, result: dict) -> None:
    Path(args.out).write_text(json.dumps(result, indent=1, default=str) + "\n")
    print(f"wrote {args.out}")
    if args.summary:
        Path(args.summary).write_text(markdown(result) + "\n")
        print(f"wrote {args.summary}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("report", help="per-stage rows for voice runs in Tempo (read-only)")
    r.add_argument("--since", required=True, help="YYYY-MM-DD (UTC) or an ISO time")
    r.add_argument("--until", help="YYYY-MM-DD (UTC, inclusive); default now")
    r.add_argument("--service", choices=sorted(SERVICES), default="prod")
    b = sub.add_parser("bench", help="corpus play_music rows through the dev Kronk, dry run")
    b.add_argument("--kronk-url", default="http://localhost/dev")
    b.add_argument("--corpus")
    b.add_argument("--id", action="append")
    b.add_argument("--tag", action="append", help="rows carrying this tag (repeatable; any of them)")
    b.add_argument("--limit", type=int)
    b.add_argument("--timeout", type=float, default=90)
    b.add_argument("--gate-wait", type=float, default=600, help="seconds to wait for a closed gate before stopping")
    b.add_argument("--no-area-room", help="room appended (' in the <ROOM>') to a row with no origin.area "
                   "that names no player or room; default unset (such rows go bare)")
    for p in (r, b):
        p.add_argument("--out", required=True)
        p.add_argument("--summary", help="markdown summary path")
    args = ap.parse_args(argv)
    try:
        return report(args) if args.mode == "report" else bench(args)
    except vr.Refused as e:
        print(f"music_stages: REFUSED: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
