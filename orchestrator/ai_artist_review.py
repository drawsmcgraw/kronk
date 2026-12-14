"""The nightly AI-artist review (work item M58; docs/features/ai-artist-review.md).

kronk-ai-artist-review.timer starts it at 04:20 local with POST
/internal/ai_artists/run (ai_artists_api.py), reached by `docker exec` into
the orchestrator; nginx answers 404 for /internal/. The run:

1. asks tool_service for the night's artists (HA's history, skip rules,
   the queue of artists left from earlier nights);
2. per artist, until the deadline or the cap: the fact sheet from
   tool_service (MusicBrainz and one SearXNG query, paced), the signal test
   here in code, the artist_check agent only when there is a signal, the
   verdict check on what the agent recorded, and the verdict written to
   tool_service's store at once (a restart loses at most the artist in hand);
3. the last-run line, also updated after every artist.

The run sends nothing to Music Assistant or any player, and writes only the
store. Its model calls queue in the `batch` class (model_lock): every
waiting household request goes first. One trace: the `ai_artists.run` root
with one `ai_artists.artist` span per artist, the agent's spans under it.
"""
import asyncio
import logging
import re
import time
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

import agents
import config_loader
import errors
import model_lock
import telemetry
import tools
from events import emit

logger = logging.getLogger(__name__)


# ── the signal test (scope 3) ───────────────────────────────────────────────

def signals(facts: dict, cfg) -> list[str]:
    """What in a fact sheet sends the artist to the agent: a burst of album
    or EP release groups, a first appearance under new_artist_months ago,
    no MusicBrainz entry, a MusicBrainz tag "ai" or "ai-generated", or a
    search result naming the artist and AI generation. Empty: no signal,
    recorded by code with no model call."""
    out = []
    mb = facts.get("musicbrainz")
    if mb is None:
        out.append("no MusicBrainz entry")
    else:
        s = mb.get("stats") or {}
        if (s.get("burst") or 0) >= cfg.burst_releases:
            out.append(f"burst: {s['burst']} albums or EPs in {s.get('window_days', 60)} days")
        if s.get("first_months") is not None and s["first_months"] < cfg.new_artist_months:
            out.append(f"new: first album or EP {s['first_months']} months ago")
        if mb.get("ai_tags"):
            out.append("MusicBrainz tag: " + ", ".join(mb["ai_tags"]))
    named = sum(1 for r in (facts.get("web") or {}).get("results") or [] if r.get("ai"))
    if named:
        out.append(f"web: {named} search result{'s' if named != 1 else ''} name the artist and AI generation")
    return out


# ── the verdict check (scope 5; review B6) ──────────────────────────────────
# Stated limit: a small number can pass by coincidence; the check stops
# invented figures and links, not misread ones.

URL_RE = re.compile(r"https?://[^\s<>\"'()\[\]]+")
NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split(), start=1)}
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.IGNORECASE)


def _clean_url(u: str) -> str:
    return u.rstrip(".,;:!?")


def norm_url(u: str) -> str:
    """A URL for comparison: no scheme, no leading "www.", no trailing slash
    (the dev night's model cited https://www.musicbrainz.org/… for a sheet's
    https://musicbrainz.org/…, M58 fix round 1)."""
    u = re.sub(r"^https?://", "", _clean_url(u.strip()), flags=re.IGNORECASE)
    return re.sub(r"^www\.", "", u, flags=re.IGNORECASE).rstrip("/")


def _url_seen(u: str, seen: str, seen_urls: set[str]) -> bool:
    return u in seen or norm_url(u) in seen_urls


def numbers_in(text: str) -> set[int]:
    return {int(x) for x in re.findall(r"\d+", text)}


def reason_numbers(reasons: list[str]) -> list[int]:
    """Every number in the reasons, URLs left out, number words one to
    twenty as digits, a date split into its parts."""
    prose = URL_RE.sub(" ", " ".join(reasons))
    prose = _NUMBER_WORD_RE.sub(lambda m: str(NUMBER_WORDS[m.group(1).lower()]), prose)
    return [int(x) for x in re.findall(r"\d+", prose)]


# A search result the fact sheet marks as naming the artist and AI generation
# (tool_service ai_artists.render_sheet).
AI_MARKED_RE = re.compile(r"\]\((https?://\S+?)\) \[names AI generation\]$", re.MULTILINE)
SIGNALS_RE = re.compile(r"^Signals code found: (.*)$", re.MULTILINE)

NO_EVIDENCE = ("a likely_ai verdict needs positive evidence: a source URL from a search result the fact sheet "
               "marks [names AI generation], a URL from one of your own tool results, a MusicBrainz AI tag, or "
               "the burst figure in your reasons. An absence alone (no MusicBrainz entry, no label, no "
               "Wikipedia) is not evidence that an act is AI: answer unsure or human, or look further with "
               "your tools")


def positive_evidence(verdict: dict, sheet: str, results: list[str]) -> bool:
    """Whether a verdict rests on something that points to AI (M58 fix
    round 1): a source the sheet marks as an AI-naming search result, a
    source from one of the agent's tool results, a MusicBrainz AI tag (the
    signal code found, from the sheet's tags), or the burst figure the
    signal code found, quoted in the reasons. `sheet` is the agent's task
    text: the sheet and the "Signals code found" line."""
    sources = {norm_url(s) for s in verdict.get("sources") or [] if s.strip()}
    marked = {norm_url(u) for u in AI_MARKED_RE.findall(sheet)}
    from_tools = {norm_url(u) for r in results for u in URL_RE.findall(r)}
    if sources & (marked | from_tools):
        return True
    m = SIGNALS_RE.search(sheet)
    found = m.group(1) if m else ""
    if "MusicBrainz tag: " in found:
        return True
    burst = re.search(r"\bburst: (\d+) ", found)
    return bool(burst) and int(burst.group(1)) in reason_numbers(verdict.get("reasons") or [])


def evidence_problem(verdict: dict, sheet: str, results: list[str]) -> str | None:
    """record_verdict's hand-back for the nightly run (tools.verdict_rule):
    the sentence the model reads when a likely_ai verdict has no positive
    evidence, else None."""
    if verdict.get("verdict") == "likely_ai" and not positive_evidence(verdict, sheet, results):
        return NO_EVIDENCE
    return None


def check_verdict(verdict: dict, sheet: str, results: list[str]) -> tuple[bool, str | None]:
    """(passes, the offending token) for a recorded verdict against what the
    agent was shown: the fact sheet and the tool results of this artist's
    run. Every source is one http(s) URL; every source and every URL in the
    reasons appeared in them (exactly, or equal under norm_url); every
    number in the reasons appears as a number in them; a likely_ai verdict
    rests on positive evidence (positive_evidence). record_verdict hands
    the URL and evidence rules back to the model during the run; this is
    the last check before anything is written."""
    seen = "\n".join([sheet, *results])
    seen_urls = {norm_url(u) for u in URL_RE.findall(seen)}
    sources = [s.strip() for s in verdict.get("sources") or [] if s.strip()]
    for s in tools.not_urls(sources):
        return False, f"source is not a URL: {s[:200]}"
    for s in sources:
        if not _url_seen(s, seen, seen_urls):
            return False, f"source not seen: {s[:200]}"
    for u in URL_RE.findall(" ".join(verdict.get("reasons") or [])):
        if not _url_seen(_clean_url(u), seen, seen_urls):
            return False, f"URL not seen: {_clean_url(u)[:200]}"
    seen_numbers = numbers_in(seen)
    nums = reason_numbers(verdict.get("reasons") or [])
    for n in nums:
        if n not in seen_numbers:
            return False, f"number not seen: {n}"
    if verdict.get("verdict") == "likely_ai" and not positive_evidence(verdict, sheet, results):
        return False, "likely_ai with no positive evidence (no AI-naming source, AI tag or burst figure)"
    return True, None


# ── tool_service ────────────────────────────────────────────────────────────

class StoreError(RuntimeError):
    """A tool_service call of the review failed; str(e) names it."""


# Tests hand tool_service's app in here (httpx.ASGITransport): no socket.
TRANSPORT: httpx.AsyncBaseTransport | None = None


async def ts(method: str, path: str, timeout: float = 30, **kw) -> dict:
    """One call to tool_service's /ai_artists routes: the JSON, or
    StoreError with tool_service's detail."""
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=TRANSPORT) as client:
            resp = await client.request(method, f"{tools.TOOL_SERVICE_URL}{path}", **kw)
    except httpx.HTTPError as e:
        raise StoreError(f"tool_service unreachable ({type(e).__name__}: {e})"[:300])
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail") or resp.text[:200]
        except ValueError:
            detail = resp.text[:200]
        raise StoreError(f"HTTP {resp.status_code}: {detail}"[:300])
    return resp.json()


class Pacer:
    """At least `spacing_s` between one start and the next (the run's
    SearXNG queries, one per artist's facts)."""

    def __init__(self, spacing_s: float, sleep=asyncio.sleep, clock=time.monotonic):
        self.spacing_s, self._sleep, self._clock = spacing_s, sleep, clock
        self._last: float | None = None

    async def wait(self) -> None:
        if self._last is not None:
            gap = self._last + self.spacing_s - self._clock()
            if gap > 0:
                await self._sleep(gap)
        self._last = self._clock()


# ── one artist ──────────────────────────────────────────────────────────────

AGENT = "artist_check"
TASK_TEXT = ("Fact sheet, gathered by code:\n\n{sheet}\n\nSignals code found: {signals}.\n\n"
             "Decide whether this artist makes AI-generated music and call record_verdict.")


def tool_results(log: list[dict]) -> list[str]:
    """The text of every tool result the agent read in this run, its
    record_verdict calls left out."""
    return [e["result"] for e in log if e["tool"] != "record_verdict" and isinstance(e["result"], str)]


async def run_agent(sheet: str, sig: list[str]) -> tuple[dict | None, list[dict]]:
    """The artist_check agent on one fact sheet: (record_verdict's arguments
    or None, every tool call of the run)."""
    log: list[dict] = []
    task = TASK_TEXT.format(sheet=sheet, signals="; ".join(sig))
    token = agents.tool_log.set(log)
    # record_verdict hands a likely_ai verdict with no positive evidence back
    # to the model, judged on this task and the tool results so far.
    rule = tools.verdict_rule.set(lambda v: evidence_problem(v, task, tool_results(log)))
    try:
        async with aclosing(agents.run_stream(agents.AGENTS[AGENT], task, [],
                                              error_style=errors.DEBUG)) as run:
            async for _ in run:
                pass
    finally:
        tools.verdict_rule.reset(rule)
        agents.tool_log.reset(token)
    recorded = [e for e in log if e["tool"] == "record_verdict" and not e["failed"]]
    return (recorded[-1]["args"] if recorded else None), log


@dataclass
class Outcome:
    name: str
    outcome: str                  # no_signal | likely_ai | unsure | human | discarded | error | split
    signal: list
    reasons: list | None = None
    sources: list | None = None
    detail: str | None = None     # the discard's offending token, the error's cause
    facts_ms: int = 0
    model_ms: int = 0
    parts: list | None = None
    tool_calls: int = 0
    summary: str | None = None    # the figures, for calibration and the log
    gave_up: bool = False         # discarded max_attempts times: written unsure
    handed_back: int = 0          # record_verdict calls refused and handed back to the model


async def _discarded(name: str, cfg, detail: str, sig: list, stored: dict, write: bool) -> bool:
    """Note a discarded (or never recorded) verdict as an attempt. When the
    artist's attempts reach max_attempts (queue.attempts, which also counts
    nights its facts failed), it is written `unsure` so it reaches Drew's
    page instead of costing a model call every night (coordinator's
    ruling). Only a discard gets here: a failed source never writes a
    verdict. True when it gave up."""
    if not write:
        return False
    r = await ts("POST", "/ai_artists/attempt", json={"name": name, "outcome": f"discarded: {detail}"[:300]})
    if (r.get("attempts") or 0) < cfg.max_attempts:
        return False
    await ts("POST", "/ai_artists/verdict", json={
        "name": name, "verdict": "unsure", "reasons": [f"no checked verdict after {cfg.max_attempts} tries"],
        "sources": [], "facts": stored, "signal": sig, "review_days": cfg.unsure_review_days})
    logger.warning("ai_artists: %s written unsure after %s tries with no checked verdict", name, cfg.max_attempts)
    return True


async def review_one(name: str, cfg, pacer: Pacer | None = None, write: bool = True,
                     force_agent: bool = False) -> Outcome:
    """Facts, signal, agent and verdict check for one artist. write=False
    (calibration) writes nothing to the store; force_agent runs the agent
    even with no signal (calibration only)."""
    with telemetry.span("ai_artists.artist", **{"ai.artist": name}) as sp:
        out = await _review_one(name, cfg, pacer, write, force_agent)
        sp.set(**{"ai.outcome": out.outcome, "ai.signal": "; ".join(out.signal) or None,
                  "ai.detail": out.detail, "ai.facts_ms": out.facts_ms, "ai.model_ms": out.model_ms,
                  "ai.tool_calls": out.tool_calls})
        emit("ai_artist_reviewed", artist=name, outcome=out.outcome, signal=out.signal,
             detail=out.detail, facts_ms=out.facts_ms, model_ms=out.model_ms)
        return out


async def _review_one(name, cfg, pacer, write, force_agent) -> Outcome:
    if pacer is not None:
        await pacer.wait()
    t0 = time.monotonic()
    try:
        facts = await ts("GET", "/ai_artists/facts", timeout=180, params={"name": name})
    except StoreError as e:
        if write:
            await ts("POST", "/ai_artists/attempt", json={"name": name, "outcome": f"error: {e}"[:300]})
        return Outcome(name, "error", [], detail=f"facts: {e}", facts_ms=round((time.monotonic() - t0) * 1000))
    facts_ms = round((time.monotonic() - t0) * 1000)
    if facts.get("split"):
        if write:
            await ts("POST", "/ai_artists/verdict", json={
                "name": name, "verdict": "split", "reasons": [f"joins {', '.join(facts['split'])}"],
                "review_days": cfg.review_days})
        return Outcome(name, "split", [], facts_ms=facts_ms, parts=facts["split"])
    failed = [x for x in (f"MusicBrainz: {facts['mb_error']}" if facts.get("mb_error") else None,
                          f"SearXNG: {facts['web_error']}" if facts.get("web_error") else None) if x]
    if failed:
        if write:
            await ts("POST", "/ai_artists/attempt", json={"name": name, "outcome": "; ".join(failed)[:300]})
        return Outcome(name, "error", [], detail="; ".join(failed), facts_ms=facts_ms)
    sig = signals(facts, cfg)
    stored = _stored_facts(facts)
    summary = "; ".join([stored["summary"], *stored["absences"]])
    if not sig and not force_agent:
        if write:
            await ts("POST", "/ai_artists/verdict", json={
                "name": name, "verdict": "no_signal", "facts": stored, "review_days": cfg.review_days})
        return Outcome(name, "no_signal", [], facts_ms=facts_ms, summary=summary)
    t1 = time.monotonic()
    task_sig = sig or ["none (calibration run)"]
    verdict, log = await run_agent(facts["sheet"], task_sig)
    model_ms = round((time.monotonic() - t1) * 1000)
    tool_calls = len(log)
    handed_back = sum(1 for e in log if e["tool"] == "record_verdict" and e["failed"])
    if verdict is None:
        detail = "the agent ended without record_verdict"
        logger.warning("ai_artists: %s discarded: %s", name, detail)
        gave_up = await _discarded(name, cfg, detail, sig, stored, write)
        return Outcome(name, "discarded", sig, detail=detail, facts_ms=facts_ms, model_ms=model_ms, tool_calls=tool_calls,
                       summary=summary, gave_up=gave_up, handed_back=handed_back)
    ok, bad = check_verdict(verdict, TASK_TEXT.format(sheet=facts["sheet"], signals="; ".join(task_sig)),
                            tool_results(log))
    reasons, sources = list(verdict.get("reasons") or []), list(verdict.get("sources") or [])
    if not ok:
        logger.warning("ai_artists: %s verdict %s discarded by the verdict check: %s",
                       name, verdict.get("verdict"), bad)
        emit("ai_artist_verdict_discarded", artist=name, verdict=verdict.get("verdict"), token=bad)
        gave_up = await _discarded(name, cfg, bad, sig, stored, write)
        return Outcome(name, "discarded", sig, reasons, sources, detail=bad, facts_ms=facts_ms,
                       model_ms=model_ms, tool_calls=tool_calls, summary=summary, gave_up=gave_up,
                       handed_back=handed_back)
    v = verdict["verdict"]
    if write:
        await ts("POST", "/ai_artists/verdict", json={
            "name": name, "verdict": v, "reasons": reasons, "sources": sources, "facts": stored,
            "signal": sig, "review_days": cfg.unsure_review_days if v == "unsure" else cfg.review_days})
    return Outcome(name, v, sig, reasons, sources, facts_ms=facts_ms, model_ms=model_ms, tool_calls=tool_calls,
                   summary=summary, handed_back=handed_back)


def _stored_facts(f: dict) -> dict:
    """What the store keeps of a sheet (tool_service's ai_artists.stored_facts
    shape, built here from the facts answer)."""
    mb = f.get("musicbrainz") or {}
    s = mb.get("stats") or {}
    summary = ""
    if mb:
        summary = (f"{s.get('total', 0)} albums and EPs on MusicBrainz; first {s.get('first') or 'unknown'}; "
                   f"{s.get('recent', 0)} in the last {s.get('recent_days', 90)} days; "
                   f"most in any {s.get('window_days', 60)} days {s.get('burst', 0)}")
    else:
        summary = "no MusicBrainz entry"
    return {"mbid": mb.get("mbid"), "mb_matches": f.get("mb_matches"), "stats": s,
            "release_groups": (mb.get("release_groups") or [])[:40], "links": mb.get("links") or [],
            "labels": mb.get("labels") or [], "absences": f.get("absences") or [],
            "web": [{"title": r.get("title"), "url": r.get("url"), "ai": r.get("ai")}
                    for r in (f.get("web") or {}).get("results") or []],
            "summary": summary, "sheet": f.get("sheet", "")}


# ── the night ───────────────────────────────────────────────────────────────

def next_deadline(start: datetime, hhmm: str) -> datetime:
    """The first `hhmm` (house time) after `start` (aware)."""
    zone = agents.house_zone()
    local = start.astimezone(zone)
    h, m = (int(x) for x in hhmm.split(":"))
    at = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if at <= local:
        at = (local + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
    return at


def last_run_line(st: dict) -> str:
    """The page's last-run line, in plain words (scope 6)."""
    parts = []
    if st.get("read") is not None:
        sk = st.get("skipped") or {}
        n_sk = sum(sk.values())
        parts.append(f"Read {st['read']} artists from the speakers' history"
                     + (" (first run: all 10 days)" if st.get("first_run") else "")
                     + (f"; skipped {n_sk} ({sk.get('loved', 0)} loved, {sk.get('decided', 0)} blocked or "
                        f"dismissed, {sk.get('reviewed', 0)} reviewed lately)" if n_sk else "") + ".")
    parts.append(f"Looked at {st.get('started', 0)}: {st.get('no_signal', 0)} with no signal, "
                 f"{st.get('agent', 0)} reviewed by the agent ({st.get('likely_ai', 0)} likely AI, "
                 f"{st.get('unsure', 0)} unsure, {st.get('human', 0)} human), "
                 f"{st.get('discarded', 0)} discarded, {st.get('split', 0)} split into names, "
                 f"{st.get('errors', 0)} errors.")
    parts.append(f"Flagged {st.get('likely_ai', 0) + st.get('unsure', 0)}"
                 + (f" ({st['gave_up']} unsure after {st['max_attempts']} tries with no checked verdict)"
                    if st.get("gave_up") else "") + ".")
    parts.append(f"{st.get('left', 0)} left for tomorrow"
                 + ({"deadline": " (deadline reached)", "cap": " (artist cap reached)",
                     "failures": " (stopped after failures in a row)"}.get(st.get("stopped"), "")) + ".")
    if st.get("failures"):
        parts.append("Failures: " + "; ".join(st["failures"][:5])
                     + (f"; and {len(st['failures']) - 5} more" if len(st["failures"]) > 5 else "") + ".")
    if st.get("duration_s") is not None:
        parts.append(f"Took {round(st['duration_s'] / 60, 1)} min.")
    return " ".join(parts)


_task: asyncio.Task | None = None


def running() -> bool:
    return _task is not None and not _task.done()


def start(cap: int | None = None) -> bool:
    """Start a run as a background task; False when one is running."""
    global _task
    if running():
        return False
    _task = asyncio.create_task(run_night(cap))
    return True


async def run_night(cap: int | None = None, now=None) -> dict:
    """One night's review. `cap` overrides max_artists for this run (the
    dev test's 60). Returns the stats it recorded."""
    model_lock.batch.set(True)          # this task's generations queue behind the household's
    cfg = config_loader.current().tuning.ai_artist_review
    cap = cap or cfg.max_artists
    now = now or (lambda: datetime.now(agents.house_zone()))
    started_at = now()
    deadline = next_deadline(started_at, cfg.run_deadline)
    t0 = time.monotonic()
    st: dict = {"read": None, "started": 0, "no_signal": 0, "agent": 0, "likely_ai": 0, "unsure": 0,
                "human": 0, "discarded": 0, "gave_up": 0, "max_attempts": cfg.max_attempts,
                "split": 0, "errors": 0, "left": 0, "failures": [],
                "facts_ms": 0, "model_ms": 0, "cap": cap, "deadline": deadline.isoformat(),
                "stopped": None, "first_run": False}
    run_id = (await ts("POST", "/ai_artists/run/start"))["id"]
    root = telemetry.start_pipeline("ai_artists.run", "nightly AI-artist review", rid=f"ai-artists-{run_id}")
    status = "done"

    async def save(final: bool = False):
        st["duration_s"] = round(time.monotonic() - t0, 1)
        st["line"] = last_run_line(st)
        try:
            await ts("POST", f"/ai_artists/run/{run_id}",
                     json={"stats": st, "status": status if final else None, "finished": final})
        except StoreError as e:
            logger.error("ai_artists: run %s stats not saved: %s", run_id, e)

    try:
        try:
            cand = await ts("POST", "/ai_artists/candidates", timeout=120, json={"run_id": run_id})
        except StoreError as e:
            st["failures"].append(f"Home Assistant history: {e}")
            st["errors"] += 1
            status = "failed"
            return st
        st.update(read=cand["read"], skipped=cand["skipped"], first_run=cand["first_run"])
        work = list(cand["queue"])
        keys = {q["key"] for q in work}
        pacer = Pacer(cfg.searxng_spacing_s)
        i, fails_in_row = 0, 0
        while i < len(work):
            if st["started"] >= cap:
                st["stopped"] = "cap"
                break
            if now() >= deadline:
                st["stopped"] = "deadline"
                break
            if fails_in_row >= cfg.max_failures_in_a_row:
                st["stopped"] = "failures"
                break
            item = work[i]
            i += 1
            st["started"] += 1
            try:
                o = await review_one(item["name"], cfg, pacer)
            except StoreError as e:
                o = Outcome(item["name"], "error", [], detail=f"store: {e}")
            st["facts_ms"] += o.facts_ms
            st["model_ms"] += o.model_ms
            if o.outcome == "error":
                st["errors"] += 1
                fails_in_row += 1
                st["failures"].append(f"{item['name']}: {o.detail}"[:300])
            else:
                fails_in_row = 0
            if o.outcome == "no_signal":
                st["no_signal"] += 1
            elif o.outcome in ("likely_ai", "unsure", "human"):
                st["agent"] += 1
                st[o.outcome] += 1
            elif o.outcome == "discarded":
                st["agent"] += 1
                st["discarded"] += 1
                if o.gave_up:
                    st["unsure"] += 1
                    st["gave_up"] += 1
            elif o.outcome == "split":
                st["split"] += 1
                try:
                    parts = (await ts("POST", "/ai_artists/parts", json={"parts": o.parts}))["queue"]
                except StoreError as e:
                    parts = []
                    st["failures"].append(f"{item['name']}: queueing its parts: {e}"[:300])
                for q in parts:
                    if q["key"] not in keys:
                        keys.add(q["key"])
                        work.append(q)
            st["left"] = len(work) - i
            await save()
        st["left"] = len(work) - i
    except asyncio.CancelledError:
        status = "interrupted"
        raise
    except Exception as e:
        logger.exception("ai_artists: run %s failed", run_id)
        st["failures"].append(f"run: {type(e).__name__}: {e}"[:300])
        status = "failed"
    finally:
        await save(final=True)
        root.set(**{"ai.started": st["started"], "ai.agent": st["agent"], "ai.errors": st["errors"],
                    "ai.left": st["left"], "ai.stopped": st["stopped"]})
        telemetry.end_pipeline(root, output=st.get("line"), route="ai_artists",
                               level="ERROR" if status == "failed" else None,
                               status_message="; ".join(st["failures"][:3]) or None)
        logger.info("ai_artists: run %s %s: %s", run_id, status, st.get("line"))
    return st
