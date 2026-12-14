import asyncio
import json
import logging
import os
import re
import socket
import sqlite3
import ssl
import subprocess
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import List
from zoneinfo import ZoneInfo
import httpx
import websockets
import websockets.exceptions
import trafilatura
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# Dual-compat: flat layout in the container (import x), package import in
# tests (from . import x). The relative form also avoids the repo-root ops/
# registry dir shadowing the ops module on the test sys.path.
try:
    from . import ai_artists
    from . import ai_guard
    from . import config_loader
    from . import music_resolve
    from . import netguard
    from . import news
    from . import ops
    from . import settings_info
    from . import solar
    from . import taste
    from . import telemetry
except ImportError:
    import ai_artists
    import ai_guard
    import config_loader
    import music_resolve
    import netguard
    import news
    import ops
    import settings_info
    import solar
    import taste
    import telemetry

# Without this, INFO logs are silently dropped under uvicorn (only WARNING+
# escapes via the last-resort handler) — the /music "full error body goes to
# the log" story never actually logged. Matches health/finance services.
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tool_service")

# ── home-location weather cache ──────────────────────────────────────────────
# Refreshed hourly by a background task so the orchestrator can inject fresh
# forecast data straight into the home agent's prompt — answering weather
# questions in ONE LLM round with zero tool calls. Part of the 2026-06
# response-time program (docs/REPORT_2026-06_response_time_program.md).
HOME_LOCATION = os.getenv("HOME_LOCATION", "Laurel, MD")
WEATHER_REFRESH_SEC = int(os.getenv("WEATHER_REFRESH_SEC", "3600"))
WEATHER_CACHE_FILE = Path("/data/weather_cache.json")

_weather_cache: dict = {}  # {"fetched_at": epoch, "location": ..., "data": {...}}


async def _refresh_weather_cache() -> None:
    global _weather_cache
    data = await _fetch_weather(HOME_LOCATION)
    _weather_cache = {"fetched_at": time.time(), "location": HOME_LOCATION, "data": data}
    try:
        WEATHER_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        WEATHER_CACHE_FILE.write_text(json.dumps(_weather_cache))
    except OSError as e:
        logger.warning("weather cache: could not persist: %s", e)


async def _weather_refresh_loop() -> None:
    while True:
        try:
            await _refresh_weather_cache()
            logger.info("weather cache refreshed for %s", HOME_LOCATION)
        except Exception as e:
            # Keep stale data; the cached endpoint reports its age and the
            # orchestrator falls back to the live tool past the staleness cap.
            logger.warning("weather cache refresh failed (keeping stale): %s", e)
        await asyncio.sleep(WEATHER_REFRESH_SEC)


_solar_last_total: dict = {}


async def _solar_poll_loop() -> None:
    """Poll the PVS every SOLAR_POLL_MIN minutes; record per-inverter
    readings and roll up + confirm multi-day failures
    (docs/plans/SOLAR_MONITOR_PLAN.md). Detection is sync/pure; this loop
    sends the HA alerts for the transitions it returns."""
    while True:
        try:
            inv = solar.parse_inverters(await solar._get_vars("inverter"))
            med = solar.array_median_power(inv)
            solar.record_poll(inv, med)
            live = await solar._get_vars("livedata")   # one fetch: power + energy
            _solar_last_total["kw"] = solar.parse_total_kw(live)
            # Snapshot ALL lifetime counters for past-period queries — the
            # PVS keeps no history of its own (site_load/net recorded as
            # baseline even while the install mirrors them; SOLAR_VIZ_PLAN).
            counters = solar.parse_counters(live)
            solar.record_energy(counters["pv_en"],
                                site_load_en=counters["site_load_en"],
                                net_en=counters["net_en"])
            for t in solar.rollup_and_confirm():
                if t["event"] == "confirmed_failing":
                    await solar.notify_ha_failing(t["sn"], t["days"], _solar_last_total.get("kw"))
                elif t["event"] == "recovered":
                    await solar.dismiss_ha(t["sn"])
        except solar.SolarError as e:
            logger.warning("solar poll failed (will retry): %s", e)
        except Exception as e:
            logger.error("solar poll loop error: %s", e)
        await asyncio.sleep(solar.POLL_MIN * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _weather_cache
    # config/ (sprint M21): load now, so a bad file is reported at startup
    # rather than on the first music request. Never raises.
    config_loader.start()
    # Warm-start from disk so a restart doesn't lose the cache.
    try:
        if WEATHER_CACHE_FILE.exists():
            _weather_cache = json.loads(WEATHER_CACHE_FILE.read_text())
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("weather cache: could not load persisted copy: %s", e)
    if MUSIC_DRY_RUN:
        logger.warning("MUSIC_DRY_RUN is on: music requests resolve but nothing is sent to a player or MA")
    task = asyncio.create_task(_weather_refresh_loop())
    # Solar monitoring is optional — only wire it up when a serial is
    # configured (keeps it out of the way in tests / unconfigured installs).
    # SOLAR_POLL_ENABLED=0 keeps the live endpoints (they read the PVS and the
    # DB) but runs no poller: the dev tool_service reads production's
    # solar.db read-only and must not write it or raise a second HA alert.
    solar_task = None
    if solar.SOLAR_SERIAL and os.getenv("SOLAR_POLL_ENABLED", "1") == "1":
        solar.init_db()
        solar_task = asyncio.create_task(_solar_poll_loop())
    # News editions (docs/plans/NEWS_BRIEF_PLAN.md) — gated the same way
    # tests expect: no loop unless explicitly enabled (default on in the
    # container via compose env).
    news_task = None
    if os.getenv("NEWS_ENABLED", "1") == "1":
        news_task = asyncio.create_task(news.refresh_loop())
    # Household taste, learned half (MUSIC_TASTE_AGENT_PLAN step 4): built
    # at startup when stale, then nightly. Needs MA's API token.
    taste_task = None
    if os.getenv("MUSIC_TASTE_ENABLED", "1") == "1" and MA_TOKEN:
        taste_task = asyncio.create_task(taste.refresh_loop(ma_command))
    # The AI-artist guard (M58-step2): its executor is chosen here, once;
    # its loop runs only when the switch in ai_artists.db reads on.
    guard_startup()
    yield
    guard_stop()
    if taste_task:
        taste_task.cancel()
    task.cancel()
    if solar_task:
        solar_task.cancel()
    if news_task:
        news_task.cancel()


app = FastAPI(title="Kronk Tool Service", lifespan=lifespan)
telemetry.instrument_app(app)   # server spans join the orchestrator's trace via traceparent
# Reload isolation (sprint M21 step 2): each request keeps the config it
# started with, whatever a POST /config/reload does meanwhile.
app.add_middleware(config_loader.PinConfig)

SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8080")
LIST_FILE = Path("/data/shopping_list.json")
GENERATED_DIR = Path("/data/generated")


def load_list() -> dict:
    if LIST_FILE.exists():
        return json.loads(LIST_FILE.read_text())
    return {"items": [], "updated_at": None}


def save_list(data: dict):
    LIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = time.time()
    LIST_FILE.write_text(json.dumps(data, indent=2))


class ItemsRequest(BaseModel):
    items: List[str]
FETCH_TOKEN_LIMIT = 4000  # ~16000 chars of page text passed to the model


def extract_page_text(html: str, token_limit: int = FETCH_TOKEN_LIMIT) -> str:
    """Extract the MAIN CONTENT from HTML, truncated to the token budget.

    Primary path is trafilatura (readability-style boilerplate removal):
    it scores DOM regions by link density / text density / semantic tags and
    keeps only the content subtree, with in-content links preserved as
    markdown. Replaces a keep-everything BeautifulSoup pass that spent 79%
    of the token budget on nav-link markdown and truncated an AllRecipes
    page before the ingredients (2026-06-12 incident).

    favor_recall: an LLM consumer tolerates extra noise far better than
    missing content, so bias toward keeping more.

    Fallback: if trafilatura returns nothing (unusual markup), fall back to
    the old whole-page text pass — degraded beats empty.
    """
    text = None
    try:
        text = trafilatura.extract(
            html,
            include_links=True,
            include_tables=True,
            favor_recall=True,
            output_format="markdown",
        )
    except Exception:
        text = None

    if not text or not text.strip():
        # Old subtractive pass — keeps everything except script/style/aside.
        soup = BeautifulSoup(html, "lxml")
        for tag in soup(["script", "style", "aside"]):
            tag.decompose()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            a_text = a.get_text(strip=True)
            if a_text and href:
                a.replace_with(f"[{a_text}]({href})")
            elif href:
                a.replace_with(href)
        text = soup.get_text(separator="\n", strip=True)

    text = re.sub(r'\n{3,}', '\n\n', text)
    # Truncate: ~4 chars per token
    max_chars = token_limit * 4
    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n[truncated]"
    return text.strip()

NWS_HEADERS = {"User-Agent": "Kronk/1.0 (home assistant)", "Accept": "application/geo+json"}


def clean_location(location: str) -> str:
    """Strip US state abbreviations that confuse the geocoder."""
    return re.sub(r',\s*[A-Z]{2}\s*$', '', location).strip()


def _hour_label(start: str) -> str:
    """An hourly period's label ("10 PM") in the offset the Weather Service
    wrote on it, which is the forecast place's own. Not converted to the
    container's zone: that is UTC, and labelled the house's forecast five
    hours off (work item M35). The raw string when it does not parse."""
    try:
        return datetime.fromisoformat(start).strftime("%-I %p")
    except (TypeError, ValueError):
        return start


def fmt_period(p: dict) -> str:
    name = p.get("name", "")
    temp = p.get("temperature", "?")
    unit = p.get("temperatureUnit", "F")
    wind = p.get("windSpeed", "")
    short = p.get("shortForecast", "")
    detail = p.get("detailedForecast", "")
    body = detail if detail else short
    return f"{name}: {temp}°{unit}, {wind} — {body}"


def _check_upstream(resp: httpx.Response, what: str) -> httpx.Response:
    """502 with the failing call named + body snippet, instead of a silent
    empty forecast or a generic 500 (both happened with NWS/Open-Meteo 500s)."""
    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"{what} failed (HTTP {resp.status_code}): {resp.text[:200]}",
        )
    return resp


async def _fetch_weather(location: str) -> dict:
    """Geocode + NWS forecast fetch. Shared by /weather and the hourly cache."""
    query = clean_location(location)
    async with httpx.AsyncClient(timeout=15, headers=NWS_HEADERS) as client:
        # Step 1: geocode via Open-Meteo (NWS has no geocoder)
        geo_resp = _check_upstream(await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": 1, "language": "en", "format": "json"},
        ), "Open-Meteo geocoding")
        geo = geo_resp.json()
        if not geo.get("results"):
            raise HTTPException(status_code=404, detail=f"Location not found: {location}")

        place = geo["results"][0]
        lat = round(place["latitude"], 4)
        lon = round(place["longitude"], 4)

        # Step 2: get NWS grid point for this lat/lon
        points_resp = await client.get(f"https://api.weather.gov/points/{lat},{lon}")
        if points_resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"NWS points lookup failed (HTTP {points_resp.status_code}) — "
                       f"location may be outside US coverage: {points_resp.text[:200]}",
            )
        points = points_resp.json()["properties"]

        nws_location = points.get("relativeLocation", {}).get("properties", {})
        city = nws_location.get("city", place["name"])
        state = nws_location.get("state", "")
        full_name = f"{city}, {state}" if state else city

        forecast_url = points["forecast"]
        hourly_url = points["forecastHourly"]
        alerts_url = f"https://api.weather.gov/alerts/active?point={lat},{lon}"

        # Step 3: fetch period forecast, hourly forecast, and alerts in parallel
        period_resp, hourly_resp, alerts_resp = await asyncio.gather(
            client.get(forecast_url),
            client.get(hourly_url),
            client.get(alerts_url),
        )

    # NWS grid endpoints 500 routinely; unchecked, an error body parsed as
    # empty periods and the route returned 200 with no forecast.
    _check_upstream(period_resp, "NWS forecast fetch")
    _check_upstream(hourly_resp, "NWS hourly forecast fetch")
    _check_upstream(alerts_resp, "NWS alerts fetch")
    periods = period_resp.json().get("properties", {}).get("periods", [])
    hourly_periods = hourly_resp.json().get("properties", {}).get("periods", [])
    alerts = alerts_resp.json().get("features", [])

    # Current conditions = first hourly period
    current = hourly_periods[0] if hourly_periods else {}
    current_str = (
        f"{current.get('temperature', '?')}°F, "
        f"{current.get('shortForecast', '')}, "
        f"wind {current.get('windSpeed', '?')} {current.get('windDirection', '')}"
    ) if current else "unavailable"

    # Next 12 hourly periods
    upcoming_hourly = [
        f"{_hour_label(p.get('startTime', ''))}: {p['temperature']}°F, {p['shortForecast']}"
        for p in hourly_periods[:12]
    ]

    # Named periods (Today, Tonight, Tomorrow, etc.) — first 6
    # NWS supplies ~14 periods (7 days, day/night). Use them all — "what
    # about next Tuesday?" must be answerable from cached/injected data
    # (2026-06-12 incident: 6 periods covered only ~3 days).
    named_periods = [fmt_period(p) for p in periods[:14]]

    # Active alerts
    alert_strs = []
    for a in alerts[:3]:
        props = a.get("properties", {})
        alert_strs.append(f"{props.get('event', 'Alert')}: {props.get('headline', '')}")

    summary_parts = [
        f"Current conditions in {full_name}: {current_str}",
        "\nHourly forecast:",
        "\n".join(upcoming_hourly),
        "\nExtended forecast:",
        "\n".join(named_periods),
    ]
    if alert_strs:
        summary_parts += ["\nActive weather alerts:", "\n".join(alert_strs)]

    return {
        "location": full_name,
        "current": current_str,
        "summary": "\n".join(summary_parts),
        "alerts": alert_strs,
    }


@app.get("/weather")
async def weather(location: str = Query(..., description="City name or city, state/country")):
    return await _fetch_weather(location)


@app.get("/weather/cached")
async def weather_cached():
    """Hourly-refreshed forecast for the home location.

    Returns the cached data plus its age so callers can apply their own
    staleness policy. 404 only if no fetch has ever succeeded.
    """
    if not _weather_cache.get("data"):
        raise HTTPException(status_code=404, detail="weather cache not yet populated")
    return {
        "location": _weather_cache["location"],
        "fetched_at": _weather_cache["fetched_at"],
        "age_s": round(time.time() - _weather_cache["fetched_at"]),
        **_weather_cache["data"],
    }


@app.get("/search")
async def search(q: str = Query(..., description="Search query"), count: int = 5):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{SEARXNG_URL}/search",
                params={"q": q, "format": "json", "categories": "general", "language": "en"},
            )
    except httpx.RequestError as e:
        # Network-level failure (container down, DNS, timeout) — used to
        # surface as a generic 500 with no cause.
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach SearXNG: {type(e).__name__}: {e}",
        )
    if resp.status_code != 200:
        logger.error("SearXNG returned HTTP %s: %s", resp.status_code, resp.text[:300])
        raise HTTPException(
            status_code=502,
            detail=f"SearXNG returned HTTP {resp.status_code}: {resp.text[:200]}",
        )
    try:
        data = resp.json()
    except ValueError:
        logger.error("SearXNG returned non-JSON body: %s", resp.text[:300])
        raise HTTPException(
            status_code=502,
            detail=f"SearXNG returned a non-JSON response: {resp.text[:200]}",
        )

    results = []
    for r in data.get("results", [])[:count]:
        results.append({
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "snippet": r.get("content", ""),
            "engine": r.get("engine", ""),
        })
    # Which engines answered and which SearXNG benched (CAPTCHA, 429, 403) —
    # the 2026-10-05 Last Week Tonight incident ran seven "successful"
    # searches that were all first-word junk from the one engine left
    # standing. A result that names its engines makes that visible in the
    # trace and to the model (tenet 7).
    # SearXNG dedups identical URLs across engines: the merged row carries one
    # `engine` plus an `engines` list of everyone who returned it (2026-10-05:
    # yahoo "never answered" until this read the list).
    engines = sorted({e for r in data.get("results", []) for e in (r.get("engines") or [r.get("engine", "")]) if e})
    unresponsive = sorted({f"{u[0]}: {u[1]}" for u in data.get("unresponsive_engines", []) if u})

    if not results:
        why = f" (engines unavailable: {'; '.join(unresponsive)})" if unresponsive else ""
        raise HTTPException(status_code=404, detail=f"No results found{why}")

    return {"query": q, "results": results, "engines": engines, "unresponsive_engines": unresponsive}


_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
_BROWSER_HEADERS = {
    "User-Agent": _BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    # No "br": httpx only decompresses brotli with the optional brotli
    # package installed — advertising it without that yields mojibake
    # (community.frame.work served binary garbage, found 2026-06-12).
    "Accept-Encoding": "gzip, deflate",
    "Upgrade-Insecure-Requests": "1",
}


@app.get("/fetch")
async def fetch(url: str = Query(..., description="URL to fetch and extract text from")):
    """Fetch and extract text from a URL.

    Upstream failures (403, 404, timeouts, DNS) are returned as 200 with
    `{"ok": false, "error": "..."}` so the calling agent sees the failure as
    a normal tool result and can choose a different URL from its search hits.

    Public addresses only (sprint M5): every hop is checked by
    netguard.check_public_url before it is requested, and redirects are
    followed by hand (at most netguard.MAX_REDIRECTS) so a public page
    cannot bounce the fetch onto the LAN or a Docker service. A refusal
    uses the same {"ok": false} shape. Accepted limit: DNS rebinding
    between the check and httpx's own lookup (netguard docstring).
    """
    current = url
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        for hop in range(netguard.MAX_REDIRECTS + 1):
            where = "" if hop == 0 else f" (redirect {hop}, to {current})"
            try:
                target = await netguard.check_public_url(current)
            except netguard.Blocked as e:
                logger.warning("fetch refused%s: %s", where, e)
                return {"url": url, "ok": False, "error": f"blocked{where}: {e}"}
            try:
                resp = await client.get(target, headers=_BROWSER_HEADERS)
            except httpx.TimeoutException:
                return {"url": url, "ok": False, "error": f"request timed out{where}"}
            except httpx.RequestError as e:
                return {"url": url, "ok": False, "error": f"network error{where}: {type(e).__name__}"}
            nxt = netguard.redirect_target(resp, target)
            if nxt is None:
                break
            current = str(nxt)
        else:
            return {"url": url, "ok": False,
                    "error": f"too many redirects (more than {netguard.MAX_REDIRECTS})"}

    if resp.status_code >= 400:
        return {
            "url": url,
            "ok": False,
            "error": f"HTTP {resp.status_code} {resp.reason_phrase or ''}".strip(),
        }

    content_type = resp.headers.get("content-type", "")
    if "text/html" not in content_type and "text/plain" not in content_type:
        return {
            "url": url,
            "ok": False,
            "error": f"unsupported content type: {content_type or 'unknown'}",
        }

    text = extract_page_text(resp.text)
    return {"url": url, "ok": True, "text": text}


# ── http_check: is this reachable from Kronk? (sprint M5) ───────────────────
# The devops agent's reachability probe. Exempt from the /fetch address
# block: it may GET any http/https address the host can reach, LAN or
# public. No host allow-list (Drew, 2026-11-16, M5 change 1). Some LAN
# devices change state on a plain GET; that risk is accepted with the
# decision. One GET per hop, no custom headers, methods, bodies or
# credentials; the body is never read, returned or logged. Redirects are
# followed to any http/https URL without credentials, at most
# netguard.MAX_REDIRECTS, inside the same five-second budget. Every call
# goes to the ops audit log.

HTTP_CHECK_TIMEOUT_S = 5.0
HTTP_CHECK_HEADERS = ("server", "content-type", "content-length", "location")


def _http_check_cause(e: Exception) -> tuple[str, str]:
    """(cause, message) for a failed GET. Walks the exception chain so the
    OS-level reason under httpx's wrapper is named."""
    if isinstance(e, httpx.TimeoutException):
        return "timeout", f"timed out after {HTTP_CHECK_TIMEOUT_S:g}s ({type(e).__name__})"
    # anyio reports a failed connect as OSError("All connection attempts
    # failed") raised from an ExceptionGroup of the per-address errors.
    seen, stack = set(), [e]
    while stack:
        x = stack.pop()
        if x is None or id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, socket.gaierror):
            return "dns", f"DNS failure: {x.strerror or x}"
        if isinstance(x, ConnectionRefusedError):
            return "connection_refused", "connection refused"
        if isinstance(x, ssl.SSLError):
            return "tls", f"TLS error: {getattr(x, 'reason', None) or x}"
        if isinstance(x, BaseExceptionGroup):
            stack.extend(x.exceptions)
        stack.extend([x.__cause__, x.__context__])
    text = str(e)
    low = text.lower()
    if "name or service not known" in low or "name resolution" in low or "nodename nor servname" in low:
        return "dns", f"DNS failure: {text}"
    if "connection refused" in low:
        return "connection_refused", "connection refused"
    if "certificate" in low or "ssl" in low or "tls" in low:
        return "tls", f"TLS error: {text}"
    return "network", f"network error: {type(e).__name__}: {text}"[:300]


def _http_check_audit(host: str, url: str, status, allowed: bool, note: str) -> None:
    ops.audit_exec(host or "?", f"http_check GET {url}", status, 0,
                   allowed=allowed, note=note[:300])


@app.get("/http_check")
async def http_check(url: str = Query(..., description="URL to probe with one GET")):
    started = time.monotonic()

    def out(ok: bool, **kw) -> dict:
        return {"url": url, "ok": ok,
                "elapsed_ms": round((time.monotonic() - started) * 1000), **kw}

    try:
        u = netguard.parse_url(url)
    except netguard.Blocked as e:
        _http_check_audit("", url, None, False, f"refused: {e}")
        return out(False, cause="refused", error=str(e))
    host = u.host

    redirects: list[dict] = []
    current = u
    # final_url is always the last URL actually requested.
    last: httpx.URL | None = None
    # One budget for the whole check, redirects included.
    deadline = started + HTTP_CHECK_TIMEOUT_S
    async with httpx.AsyncClient(follow_redirects=False, verify=True) as client:
        for hop in range(netguard.MAX_REDIRECTS + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                note = (f"timeout: {HTTP_CHECK_TIMEOUT_S:g}s budget spent after "
                        f"{len(redirects)} redirect(s); {current} not requested")
                _http_check_audit(host, url, None, True, note)
                return out(False, cause="timeout", error=note, redirects=redirects,
                           final_url=str(last or current))
            last = current
            try:
                async with client.stream("GET", current, timeout=remaining) as resp:
                    status = resp.status_code
                    headers = {k: resp.headers[k] for k in HTTP_CHECK_HEADERS
                               if k in resp.headers}
                    # Closed without reading: the body never leaves the socket buffer.
            except httpx.HTTPError as e:
                cause, msg = _http_check_cause(e)
                _http_check_audit(host, url, None, True, f"{cause}: {msg}")
                return out(False, cause=cause, error=msg, redirects=redirects,
                           final_url=str(current))
            location = headers.get("location", "")
            try:
                nxt = netguard.redirect_target(resp, current)
            except (httpx.InvalidURL, ValueError) as e:
                nxt, why = None, f"invalid URL: {e}"
            else:
                why = None
                if nxt is not None:
                    try:
                        netguard.parse_url(str(nxt))
                    except netguard.Blocked as e:
                        why = str(e)
            if nxt is None and why is None:
                break
            redirects.append({"url": str(current), "status": status, "location": location})
            if hop == netguard.MAX_REDIRECTS:
                note = f"too many redirects (more than {netguard.MAX_REDIRECTS})"
                _http_check_audit(host, url, None, True, note)
                return out(False, cause="too_many_redirects", error=note,
                           redirects=redirects, final_url=str(current))
            if why is not None:
                note = f"redirect to {nxt or location} not followed: {why}"
                _http_check_audit(host, url, status, True, note)
                return out(True, status=status, redirects=redirects, final_url=str(current),
                           headers=headers, note=note)
            current = nxt

    _http_check_audit(host, url, status, True, f"HTTP {status}")
    return out(True, status=status, redirects=redirects, final_url=str(current),
               headers=headers)


@app.get("/shopping_list")
async def get_shopping_list():
    return load_list()


@app.post("/shopping_list")
async def add_items(req: ItemsRequest):
    data = load_list()
    added = []
    for item in req.items:
        item = item.strip()
        if item and item.lower() not in [i.lower() for i in data["items"]]:
            data["items"].append(item)
            added.append(item)
    save_list(data)
    return {"added": added, "items": data["items"]}


@app.delete("/shopping_list/clear")
async def clear_shopping_list():
    data = {"items": [], "updated_at": None}
    save_list(data)
    return {"status": "cleared"}


@app.delete("/shopping_list/{item}")
async def remove_item(item: str):
    data = load_list()
    lower = item.lower()
    before = len(data["items"])
    data["items"] = [i for i in data["items"] if i.lower() != lower]
    if len(data["items"]) == before:
        raise HTTPException(status_code=404, detail=f"Item not found: {item}")
    save_list(data)
    return {"removed": item, "items": data["items"]}


class DiagramRequest(BaseModel):
    dot: str


@app.post("/diagram")
async def generate_diagram(req: DiagramRequest):
    """Render a Graphviz DOT string to PNG and return its URL path."""
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"diagram-{uuid.uuid4().hex[:8]}.png"
    output_path = GENERATED_DIR / filename

    try:
        result = subprocess.run(
            ["dot", "-Tpng", "-o", str(output_path)],
            input=req.dot.encode(),
            capture_output=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Diagram generation timed out")
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="graphviz 'dot' binary not found")

    if result.returncode != 0:
        raise HTTPException(status_code=500, detail=f"dot error: {result.stderr.decode()[:300]}")

    return {"url": f"/static/generated/{filename}"}


HOTTUB_STATUS_FILE = Path("/data/hottub/status.json")


@app.get("/solar/status")
async def solar_status():
    """Live snapshot for the solar_status skill. Detection is deterministic;
    the orchestrator's tool/agent narrates the summary."""
    try:
        return await solar.fetch_snapshot()
    except solar.SolarError as e:
        raise HTTPException(status_code=502, detail=f"Could not reach the solar system: {e}")


@app.get("/solar/detail")
async def solar_detail():
    """Per-inverter breakdown + short history for analytical questions
    ("which inverters, why did the count change, is one getting worse")."""
    try:
        return await solar.fetch_detail()
    except solar.SolarError as e:
        raise HTTPException(status_code=502, detail=f"Could not reach the solar system: {e}")


@app.get("/solar/energy")
async def solar_energy(period: str = "lifetime"):
    """Energy produced. period='lifetime' (live counter, system + per-inverter)
    or a past period ('today', 'yesterday', 'week', 'month', 'since:YYYY-MM-DD')
    computed by diffing stored counter snapshots."""
    try:
        if period.strip().lower() == "lifetime":
            return await solar.fetch_lifetime()
        return await solar.energy_for_period(period)
    except solar.SolarError as e:
        raise HTTPException(status_code=502, detail=f"Could not reach the solar system: {e}")


@app.get("/solar/series")
async def solar_series(days: int = 7, inverter: str | None = None):
    """Aggregated history for the /solar dashboard (SOLAR_VIZ_PLAN).
    Read-only; heavy lifting is SQL-side so the payload stays small."""
    days = max(1, min(days, 365))
    payload = {
        "window_days":      days,
        "power":            solar.power_series(days, inverter),
        "daily":            solar.daily_energy(days),
        "consumption_real": solar.consumption_data_real(),
    }
    if inverter:
        payload["inverter"] = inverter
    else:
        payload["heatmap"] = solar.heatmap(days)
    return payload


# ── News brief (docs/plans/NEWS_BRIEF_PLAN.md) ──────────────────────────────
# The cached edition, served verbatim by the coordinator's terminal
# news_brief tool. Generation happens in news.refresh_loop(); this endpoint
# never generates — a request must stay a cache read (voice budget).

@app.get("/news/brief")
async def news_brief_get():
    rec = news.load_record()
    if not rec:
        raise HTTPException(
            status_code=503,
            detail="no news brief has been generated yet — "
                   "check tool_service logs for feed or LLM errors")
    return {**rec, "age_min": int((time.time() - rec["generated_ts"]) // 60)}


@app.post("/news/refresh")
async def news_refresh():
    """Force a regeneration (deploy verification, operator use)."""
    try:
        rec = await news.generate()
    except news.NewsError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"status": "ok", "edition": rec["edition"],
            "generated_at_local": rec["generated_at_local"]}


@app.get("/hottub")
async def hottub_status():
    if not HOTTUB_STATUS_FILE.exists():
        return {"online": None, "error": "no status file — monitor may not be running"}
    try:
        return json.loads(HOTTUB_STATUS_FILE.read_text())
    except Exception as e:
        return {"online": None, "error": str(e)}


# ── MagicMirror (Raspberry Pi over SSH) ──────────────────────────────────────
# Kronk's first cross-machine capability. Transport: `ssh` as user `kronk`
# with a forced-command key — the Pi runs /home/drew/kronk/mm-update.sh (as
# drew, via a sudoers grant pinned to that one script) no matter what the
# client sends; we pick an allowlisted verb via the SSH command field.
# Reference script + Pi-side setup: magicmirror/mm-update.sh. Design:
# docs/plans/MAGICMIRROR_PLAN.md.
#
# An update takes 1-5 min on a Pi (npm install), far past any voice budget,
# so POST /magicmirror/update does a fast preflight (status verb — proves
# reachability, auth, and the script itself), then runs the real update as
# a background task whose outcome lands in /data/mm_update_last.json and
# the log. GET /magicmirror/status reports live state + that last outcome.

MM_SSH_TARGET = os.getenv("MM_SSH_TARGET", "pi@mirror.local")
MM_SSH_KEY    = os.getenv("MM_SSH_KEY", "/keys/kronk-mm-update")
MM_SCRIPT     = os.getenv("MM_SCRIPT", "/magicmirror/mm-update.sh")
MM_REMOTE_DIR = os.getenv("MM_REMOTE_DIR", "kronk")  # ~/kronk on the Pi
MM_LAST_FILE  = Path("/data/mm_update_last.json")
MM_UPDATE_TIMEOUT_S = 600

# Proactive completion announcement via HA's assist_satellite.announce —
# the async half of the "walk away" flow (verified live 2026-07-11 against
# the kitchen Voice PE). Reusable primitive: timers/proactive alerts will
# call _ha_announce too (ROADMAP item 3). Non-fatal: the source of truth is
# always /magicmirror/status; a failed announce is a log line, nothing more.
ANNOUNCE_SATELLITE = os.getenv(
    "ANNOUNCE_SATELLITE",
    "assist_satellite.home_assistant_voice_0ac919_assist_satellite")


# ── HA service calls over the websocket ──────────────────────────────────────
# HA's REST API drops the reason a service call failed: a HomeAssistantError
# raised inside the integration is not caught by the API view, so aiohttp
# answers a bare "500 Internal Server Error" and the message ("Playback
# failed for Portishead Radio - no more tracks available") lives only in
# HA's log. The websocket `call_service` returns it (error code
# home_assistant_error + message). Tenet 7: the most specific cause must
# reach the user — so anything that can fail with a message goes this way;
# REST stays for state reads. docs/plans/ERROR_SURFACING_PLAN.md

HA_WS_TIMEOUT_S = 20


class HAServiceError(Exception):
    """A service call HA refused, carrying HA's own message."""


def _ha_ws_url() -> str:
    base = HA_URL.rstrip("/")
    return base.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/api/websocket"


async def ha_call_service(domain: str, service: str, service_data: dict | None = None,
                          target: dict | None = None) -> None:
    """Call an HA service and return on success; raise HAServiceError with
    HA's message on failure. Connection/auth problems raise HAServiceError
    too, with a transport-flavoured message."""
    import websockets  # local import: the test suite stubs this function

    with telemetry.span("ha.call_service", **{"ha.domain": domain, "ha.service": service,
                                              "ha.entity_id": (target or {}).get("entity_id")}):
        await _ha_call_service(websockets, domain, service, service_data, target)


async def _ha_call_service(websockets, domain: str, service: str, service_data: dict | None,
                           target: dict | None) -> None:
    msg_id = 1
    try:
        async with websockets.connect(_ha_ws_url(), open_timeout=HA_WS_TIMEOUT_S,
                                      close_timeout=5) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), HA_WS_TIMEOUT_S))
            if hello.get("type") != "auth_required":
                raise HAServiceError(f"Home Assistant websocket did not ask for auth ({hello.get('type')}).")
            await ws.send(json.dumps({"type": "auth", "access_token": HA_TOKEN}))
            auth = json.loads(await asyncio.wait_for(ws.recv(), HA_WS_TIMEOUT_S))
            if auth.get("type") != "auth_ok":
                raise HAServiceError("Home Assistant rejected the token.")
            req = {"id": msg_id, "type": "call_service", "domain": domain, "service": service,
                   "service_data": service_data or {}}
            if target:
                req["target"] = target
            await ws.send(json.dumps(req))
            while True:
                resp = json.loads(await asyncio.wait_for(ws.recv(), HA_WS_TIMEOUT_S))
                if resp.get("id") != msg_id or resp.get("type") != "result":
                    continue
                if resp.get("success"):
                    return
                err = resp.get("error") or {}
                message = (err.get("message") or "").strip() or f"{domain}.{service} failed ({err.get('code', 'unknown')})."
                logger.warning("HA %s.%s failed: code=%s kind=%s message=%s", domain, service, err.get("code"),
                               failure_kind(message), telemetry.text(message, 300))
                raise HAServiceError(message)
    except HAServiceError:
        raise
    except (OSError, asyncio.TimeoutError) as e:
        raise HAServiceError(f"Home Assistant is unreachable ({type(e).__name__}).") from e
    except Exception as e:  # websocket protocol errors etc.
        raise HAServiceError(f"Home Assistant websocket error ({type(e).__name__}).") from e


async def _ha_announce(message: str, satellite: str = ANNOUNCE_SATELLITE) -> bool:
    """Speak `message` on a satellite outside the conversation flow. Returns
    success; never raises — announcement is a notification layer, not truth."""
    if not HA_TOKEN:
        logger.warning("announce skipped: HA_TOKEN not configured")
        return False
    try:
        await ha_call_service("assist_satellite", "announce",
                              {"message": message}, target={"entity_id": satellite})
        return True
    except HAServiceError as e:
        logger.error("announce failed: %s", e)
        return False


def _mm_update_speech(ok: bool, fields: dict, detail: str) -> str:
    """One spoken sentence from the update result. Voice is the friendly
    register — clean wording; the gory detail stays in the status file/log.
    Decisions locked 2026-07-11: no auto-rollback; failure keeps the bad
    state and points at rollback-on-request."""
    if ok:
        # Prefer the friendly semver; the git rev (new=) is for the audit
        # trail, not for speaking aloud ("version 4b4a59534" is a hash).
        ver = fields.get("version") or fields.get("new") or "the latest version"
        n = fields.get("mods_ok")
        mods = f", {n} modules refreshed" if n and n != "0" else ""
        failed = fields.get("mods_failed")
        warn = (f" {failed} modules had trouble updating."
                if failed and failed != "0" else "")
        # Dirty-skipped modules are spoken by NAME — a bare skip count is how
        # a pinned active module stayed invisible for a month (RAIN-MAP,
        # INVESTIGATION_2026-08-14_mm_banner.md).
        dirty = fields.get("mods_dirty")
        if dirty:
            names = dirty.split(",")
            verb = "was" if len(names) == 1 else "were"
            warn += (f" {' and '.join(names)} {verb} skipped — "
                     "local changes need a look.")
        return f"The magic mirror updated to version {ver}{mods}.{warn}".strip()
    # Failure: name the step if the script gave one, keep the backup, wait
    # for an explicit rollback request.
    step = ""
    m = re.search(r"step=(\S+)", detail)
    # Preflight and backup run before anything changes: there is no backup
    # to keep and nothing to roll back. Saying so anyway sent the operator
    # looking for a rollback that didn't exist (2026-10-22, twice,
    # INVESTIGATION_2026-10-22_mm_core_lockfile.md).
    if m and m.group(1) in ("preflight", "backup"):
        if m.group(1) == "backup":
            why = "the backup failed"
        elif "local changes" in detail:
            why = "the mirror has local file changes that need a look first"
        else:
            why = "a pre-update check failed"
        return f"The magic mirror update didn't start: {why}. Nothing was changed."
    if m:
        step = f" at the {m.group(1).replace('-', ' ')} step"
    return (f"The magic mirror update failed{step}. I kept a backup and left "
            "it as it is — ask me to roll it back when you want.")

# The key is a general key now (no forced command — see MAGICMIRROR_PLAN
# "Direction pivot"), so we stage the canonical script and run it by path.
_SSH_OPTS = [
    "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "UserKnownHostsFile=/data/mm_known_hosts",
    "-i", MM_SSH_KEY,
]


def _parse_kronk_line(raw: str) -> tuple[bool, str, dict]:
    """Find the script's machine-readable last line.
    Returns (ok, line, fields) — fields are the key=value pairs."""
    for line in reversed(raw.strip().splitlines()):
        if line.startswith(("KRONK-OK", "KRONK-FAIL")):
            parts = line.split()
            fields = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
            return line.startswith("KRONK-OK"), line, fields
    return False, "no KRONK status line in output", {}


async def _run(cmd: list, timeout_s: int) -> tuple[int | None, str]:
    """Run a subprocess, return (returncode, combined output)."""
    with telemetry.span("ssh.exec", **{"ssh.program": cmd[0] if cmd else None,
                                      "ssh.target": next((a for a in cmd[1:] if "@" in a), None)}) as sp:
        rc, out = await _run_inner(cmd, timeout_s)
        sp.set(**{"ssh.exit_code": rc if rc is not None else -1})
        return rc, out


async def _run_inner(cmd: list, timeout_s: int) -> tuple[int | None, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        raw, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        return None, f"timed out after {timeout_s}s"
    except OSError as e:
        return 255, f"could not exec: {e}"
    return proc.returncode, raw.decode(errors="replace")


async def _ssh_mm(verb: str, timeout_s: int) -> tuple[bool, str, dict]:
    """Stage the canonical mm-update.sh to the Pi (scp), then run it with
    the verb. (ok, detail_line, fields). The script is always the current
    repo copy — no manual drops, no version drift."""
    if not Path(MM_SSH_KEY).exists():
        return False, f"SSH key not found at {MM_SSH_KEY} — mount ./secrets/mm", {}
    if not Path(MM_SCRIPT).exists():
        return False, f"updater script not found at {MM_SCRIPT} — mount ./magicmirror", {}

    # 1. ensure ~/kronk exists and stage the script fresh.
    rc, out = await _run(
        ["ssh", *_SSH_OPTS, MM_SSH_TARGET, f"mkdir -p ~/{MM_REMOTE_DIR}"], 15)
    if rc == 255:
        logger.error("mm ssh transport failure: %s", out[:300])
        last = out.strip().splitlines()[-1] if out.strip() else "connection failed"
        return False, f"could not reach the mirror at {MM_SSH_TARGET}: {last}", {}
    remote = f"{MM_SSH_TARGET}:{MM_REMOTE_DIR}/mm-update.sh"
    rc, out = await _run(["scp", *_SSH_OPTS, MM_SCRIPT, remote], 20)
    if rc != 0:
        logger.error("mm scp failed: %s", out[:300])
        return False, f"could not stage the updater script: {out.strip()[:200]}", {}

    # 2. run it by path with the verb.
    rc, text = await _run(
        ["ssh", *_SSH_OPTS, MM_SSH_TARGET,
         f"chmod +x ~/{MM_REMOTE_DIR}/mm-update.sh && "
         f"~/{MM_REMOTE_DIR}/mm-update.sh {verb}"], timeout_s)
    if rc is None:
        return False, f"SSH to {MM_SSH_TARGET} timed out during '{verb}'", {}
    if rc == 255:
        logger.error("mm ssh transport failure: %s", text[:300])
        last = text.strip().splitlines()[-1] if text.strip() else "connection failed"
        return False, f"could not reach the mirror at {MM_SSH_TARGET}: {last}", {}
    ok, line, fields = _parse_kronk_line(text)
    if not ok:
        logger.error("mm verb %s failed (rc=%s): %s", verb, rc, text[-500:])
    return ok, line, fields


async def _run_mm_update() -> None:
    """Background task: the real update. Outcome → file + log (the voice
    reply already went out; this is where the truth lands — tenet 6 is
    served by GET /magicmirror/status reading it back)."""
    ok, line, fields = await _ssh_mm("update", MM_UPDATE_TIMEOUT_S)
    outcome = {"ok": ok, "detail": line, "fields": fields,
               "finished_at": time.time()}
    try:
        tmp = MM_LAST_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(outcome))
        os.replace(tmp, MM_LAST_FILE)
    except OSError as e:
        logger.error("could not persist mm update outcome: %s", e)
    (logger.info if ok else logger.error)("mm update finished: %s", line)
    # Close the loop: proactively announce the outcome on the Voice PE. The
    # synchronous "updating now" ack already went out at request time; this
    # is the walk-away completion notification.
    speech = _mm_update_speech(ok, fields, line)
    announced = await _ha_announce(speech)
    logger.info("mm update announce %s: %s",
                "sent" if announced else "FAILED", speech)


# ── General ops on managed hosts (Phase A: read-only) ───────────────────────
# The devops agent's remote_exec tool lands here. The classifier (ops.py) is
# the safety core — deterministic, server-side. Mutations are refused until
# phase B adds the confirmation gate. docs/plans/MAGICMIRROR_PLAN.md.

OPS_EXEC_TIMEOUT_S = 30     # local wait; the host stops the command sooner
                            # (ops.REMOTE_TIMEOUT_S), so nothing is left running


class OpsExecRequest(BaseModel):
    host: str
    command: str


@app.post("/ops/exec")
async def ops_exec(req: OpsExecRequest):
    entry = ops.get_host(req.host)
    if not entry:
        known = ", ".join(ops.load_registry()) or "(none configured)"
        raise HTTPException(status_code=404,
                            detail=f"unknown host {req.host!r} — known hosts: {known}")
    allowed, reason = ops.classify_readonly(req.command)
    if not allowed:
        ops.audit_exec(req.host, req.command, None, 0, allowed=False, note=reason)
        raise HTTPException(status_code=422,
                            detail=f"refused: {reason}")
    if not Path(entry["key"]).exists():
        raise HTTPException(status_code=500,
                            detail=f"SSH key not found at {entry['key']}")

    # The string classified is the string run: req.command goes to the host
    # whole, inside ops.remote_command()'s wrapper (bash under `timeout`).
    # -n gives the remote command an empty stdin whatever ours is.
    cmd = ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
           "-o", "StrictHostKeyChecking=accept-new",
           "-o", "UserKnownHostsFile=/data/mm_known_hosts",
           "-i", entry["key"], entry["ssh_target"],
           ops.remote_command(req.command)]
    rc, raw = await _run(cmd, OPS_EXEC_TIMEOUT_S)
    # Masked before anything else reads it (the log line and the 502 detail
    # below included), and before the cut, so a secret that straddles the
    # cap cannot show half unmasked (M48). out_len stays the raw length.
    text, masked = ops.mask_secrets(raw)
    ops.audit_exec(req.host, req.command, rc, len(raw), allowed=True, masked=masked)
    if rc is None:
        raise HTTPException(status_code=504,
                            detail=f"command timed out after {OPS_EXEC_TIMEOUT_S}s on {req.host}")
    if rc in ops.REMOTE_TIMEOUT_EXIT_CODES:
        # 124: `timeout` on the host stopped it with TERM. 137: it took KILL
        # (TERM ignored), or something else on the host killed it.
        how = ("ran past {0}s on {1} and was stopped there" if rc == 124 else
               "was killed on {1} (it ran past {0}s and ignored the stop "
               "signal, or the host killed it)").format(ops.REMOTE_TIMEOUT_S, req.host)
        raise HTTPException(status_code=504, detail=f"command {how} (exit {rc})")
    if rc == 255:
        logger.error("ops exec transport failure on %s: %s", req.host, text[:300])
        last = text.strip().splitlines()[-1] if text.strip() else "connection failed"
        raise HTTPException(status_code=502,
                            detail=f"could not reach {req.host}: {last}")
    output, _ = ops.cap_output(text)
    return {"host": req.host, "command": req.command, "exit_code": rc,
            "output": output}


@app.post("/magicmirror/update")
async def magicmirror_update():
    ok, line, fields = await _ssh_mm("status", 20)
    if not ok:
        raise HTTPException(status_code=502,
                            detail=f"Mirror preflight failed: {line}")
    asyncio.get_running_loop().create_task(_run_mm_update())
    return {
        "status": "started",
        "current_version": fields.get("version"),
        "current_rev": fields.get("rev"),
        "message": (f"updating from version {fields.get('version', '?')} — "
                    "a full backup is taken first; this takes a few minutes"),
    }


@app.get("/magicmirror/status")
async def magicmirror_status():
    ok, line, fields = await _ssh_mm("status", 20)
    last = None
    try:
        last = json.loads(MM_LAST_FILE.read_text())
    except (OSError, ValueError):
        pass
    if not ok:
        raise HTTPException(status_code=502, detail=f"Mirror unreachable: {line}")
    return {"live": fields, "last_update": last}


# ── Home Assistant REST config ───────────────────────────────────────────────
# Shared by /music playback and the MagicMirror completion announce. Timers
# were decommissioned 2026-07-12 — HA Assist handles them natively on the
# Voice PE (local intent, on-device countdown; never reached Kronk). See
# ROADMAP item 3 / docs/incidents.

HA_URL   = os.getenv("HA_URL",   "http://localhost:8123")
HA_TOKEN = os.getenv("HA_TOKEN", "")


# ── Music Assistant proxy ────────────────────────────────────────────────────
# Calls HA's `music_assistant.play_media` action. MA runs its own fuzzy search
# across providers for the media string, so `media_id` is free text ("pink
# floyd", "wish you were here").
#
# Players are discovered from HA at request time (docs/plans/
# MUSIC_PLAYERS_FROM_HA_PLAN.md): one template call lists every media_player
# the Music Assistant integration registered — exactly the set MA can drive
# (the native Sonos/Cast entities are not in it) — with friendly name, area
# and state. Resolution follows the MA voice blueprint's own order so the
# fast local tier and this tier agree: spoken player name → spoken area →
# origin area → MUSIC_DEFAULT_PLAYER. Membership is by integration, not by
# the `mass_player_type` attribute: an unavailable player drops its
# attributes (observed 2026-09-04). `area_name(entity)` resolves through the
# device when the entity has no area of its own — how the satellites are set.
#
# play_media returns 200 as soon as MA queues the request; provider failures
# (expired YouTube Music auth, etc.) happen asynchronously during stream
# start. So success here is defined as "a target actually reached
# `playing`", verified by polling — a 200 from HA alone is not success.

# The one preference discovery can't answer: where music goes when the
# request names no speaker/room and has no origin (the web UI).
MUSIC_DEFAULT_PLAYER = os.getenv("MUSIC_DEFAULT_PLAYER", "")

# How long to wait for a player to reach the state a command should produce:
# config/music.yaml verify.timeout_s, read at use (sprint M21).
def _verify_timeout_s() -> int | float:
    return config_loader.current().music.verify.timeout_s


# Music dry run (sprint M17, M10 step 5). On: every music request is
# resolved exactly as usual (players, search, scoring, genre picks, station
# lookup are all reads) and answered with what WOULD have happened; nothing
# that changes a player or MA's library is sent — no play_media, shuffle_set,
# transport command, favorite, or skip — and no taste feedback or pick is
# recorded. Results carry "dry_run": true and a "detail" sentence that says
# so, and a `music.dry_run` span marks the trace. Default off; the dev
# tool_service turns it on (.env.dev). Read at import, like the other knobs.
MUSIC_DRY_RUN = os.getenv("MUSIC_DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")


def _dry_run_result(action: str, label: str, entities: list[str], detail: str, **extra) -> dict:
    """The answer for a request MUSIC_DRY_RUN suppressed, with its trace mark.
    What would have played rides on the span too (work item M42: the dev
    bench's played-against-asked check reads it there, not from the
    sentence): the resolved item's name, artist and type, the station, the
    genre pick's kind and provider (M46: the bench compares them with a
    corpus row's expect.pick). Names are text (telemetry.text)."""
    resolved = extra.get("resolved") or {}
    station = extra.get("station") or {}
    pick = extra.get("pick") or {}
    with telemetry.span("music.dry_run", **{"music.dry_run": True, "music.action": action,
                                            "music.targets": entities,
                                            "music.media_id": telemetry.text(
                                                (extra.get("would_play") or {}).get("media_id"), 200),
                                            "music.would_media_type": (extra.get("would_play") or {}).get("media_type"),
                                            "music.resolved_name": telemetry.text(resolved.get("name"), 200),
                                            "music.resolved_artist": telemetry.text(resolved.get("artist"), 200),
                                            "music.resolved_type": resolved.get("media_type"),
                                            "music.station": telemetry.text(station.get("name"), 200),
                                            "music.pick_kind": pick.get("kind"),
                                            "music.pick_provider": pick.get("provider")}):
        logger.info("music dry run: %s on %s: %s", action, entities, telemetry.text(detail, 300))
    return {"status": "dry_run", "dry_run": True, "action": action, "player": label,
            "targets": entities, "detail": detail, **extra}
# HA's music_assistant integration found nothing by that name; raised before
# it calls MA, so no playback can follow (media_player.py, async_play_media).
_RESOLVE_MISS_RE = re.compile(r"Could not resolve .* to playable media item")


def failure_kind(message: str | None) -> str | None:
    """A fixed-vocabulary name for an HA / MA play failure, for spans and
    log lines with TELEMETRY_RECORD_TEXT off. HA's own message can quote the
    media id, which on a literal play is the spoken name, so the message is
    text; the kind is not (M12 fix 1, F4)."""
    if not message:
        return None
    if _RESOLVE_MISS_RE.search(message):
        return "resolve_miss"
    if message.startswith("Home Assistant is unreachable"):
        return "ha_unreachable"
    if message.startswith("Home Assistant websocket"):
        return "ha_websocket"
    if message.startswith("Home Assistant rejected the token"):
        return "ha_auth"
    return "ha_error"

# One template call answers everything the resolver needs: every MA player
# with name / area / state / player type / its MA device key ('up' + MAC —
# the identifier MA gives Sendspin players), plus the key of the ORIGIN
# device (the ESPHome satellite that heard the request: its MAC under
# `connections`, keyed the same way) so "own device" is a string compare.
# `ORIGIN` is substituted with a validated 32-hex HA device id or `none`.
# `areas` is every area HA has, players or not (sprint M22), so a spoken room
# that exists but holds no Music Assistant player gets that sentence rather
# than "I don't know a room called …"; same call, nothing else is read.
_PLAYERS_TEMPLATE = (
    "{% set ns = namespace(out=[]) %}"
    "{% for e in integration_entities('music_assistant') if e.startswith('media_player.') %}"
    "{% set d = device_id(e) %}"
    "{% set ids = (device_attr(d, 'identifiers') | list) if d else [] %}"
    "{% set key = ids | selectattr(0, 'eq', 'music_assistant') | map(attribute=1) | first | default('') %}"
    "{% set ns.out = ns.out + [{'entity_id': e, 'name': state_attr(e, 'friendly_name'), "
    "'area': area_name(e), 'state': states(e), 'type': state_attr(e, 'mass_player_type'), "
    "'device_key': key}] %}"
    "{% endfor %}"
    "{% set conns = device_attr(ORIGIN, 'connections') if ORIGIN else none %}"
    "{% set mac = (conns | selectattr(0, 'eq', 'mac') | map(attribute=1) | first | default('')) if conns else '' %}"
    "{{ {'players': ns.out, 'origin_key': ('up' ~ (mac | replace(':', ''))) if mac else '', "
    "'areas': areas() | map('area_name') | list} | to_json }}"
)
_DEVICE_ID_RE = re.compile(r"^[0-9a-f]{32}$")


class MusicPick(BaseModel):
    """One of the candidates an earlier /music answered `undecided` with
    (work item M43): played by URI, resolve skipped, verify kept. The
    orchestrator sends back what /music gave it, unchanged."""
    uri: str
    media_type: str
    name: str | None = None
    artist: str | None = None
    providers: list[str] = []


class MusicRequest(BaseModel):
    query: str
    media_type: str | None = None    # artist | album | track | playlist | radio
    artist: str | None = None        # "by Y", when the caller already split it (the blueprint)
    kind: str | None = None          # named | genre | another; None = decide (genre if the query is one)
    player: str | None = None        # spoken speaker OR room, as the user said it
    shuffle: bool = False            # "shuffle X" — set on the player after play, like the blueprint
    origin_area: str | None = None   # area of the satellite that heard the request
    origin_device: str | None = None  # HA device id of that satellite
    # The satellite's own player, by name, when a blueprint hand-off said
    # where it was heard as " on the <player>" (the orchestrator's
    # origin.handoff_clause, M56 fix round 1): the own-device rung by name.
    origin_player: str | None = None
    said: str | None = None          # the user's sentence, verbatim (orchestrator)
    # Work item M43, both opt-in and set only by the orchestrator's
    # play_music (the music agent's and home's): `candidates` > 0 answers a
    # named play that is not exact (music_resolve.exact_match, M61-step2)
    # with 200, status "undecided", up to that many ranked candidates (one
    # copy per item, no score floor, at most CANDIDATE_CAP) and the 502's
    # sentence as `not_found`, instead of the 502; `pick` plays one of
    # them. Direct dispatch never sets them: a play that is not exact is
    # the 502.
    candidates: int = Field(0, ge=0, le=8)
    pick: MusicPick | None = None
    # Work item M56, set only by the music agent's play_music when its run
    # was given the house's speaker list (GET /music/players): `player` is
    # then checked strictly against that list (resolve_players, strict).
    player_listed: bool = False


def _players_template(origin_device: str | None) -> str:
    dev = origin_device if origin_device and _DEVICE_ID_RE.match(origin_device) else None
    return _PLAYERS_TEMPLATE.replace("ORIGIN", f"'{dev}'" if dev else "none")


def _norm_player(p: dict) -> dict:
    return {
        "entity_id": p["entity_id"],
        "name": p.get("name") or p["entity_id"],
        "area": p.get("area") or None,
        "state": p.get("state") or "unknown",
        "type": p.get("type") or None,           # mass_player_type: player | group | …
        "device_key": p.get("device_key") or None,
    }


def parse_players(raw: str) -> list[dict]:
    """HA template output → [{entity_id, name, area, state, type, device_key}]
    (ValueError if not a list)."""
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("player list is not a JSON array")
    return [_norm_player(p) for p in data if isinstance(p, dict) and p.get("entity_id")]


def parse_player_payload(raw: str) -> tuple[list[dict], str | None]:
    """Full template payload → (players, origin_key). A bare list is accepted
    too (no origin)."""
    players, origin_key, _ = parse_player_payload_areas(raw)
    return players, origin_key


def parse_player_payload_areas(raw: str) -> tuple[list[dict], str | None, list[str]]:
    """Full template payload → (players, origin_key, every HA area name).
    The area list is empty when the payload has none (a bare list, or a
    payload from before sprint M22)."""
    data = json.loads(raw)
    if isinstance(data, list):
        return parse_players(raw), None, []
    if not isinstance(data, dict) or not isinstance(data.get("players"), list):
        raise ValueError("player payload is not {players: [...]}")
    players = [_norm_player(p) for p in data["players"] if isinstance(p, dict) and p.get("entity_id")]
    areas = data.get("areas")
    areas = [a for a in areas if isinstance(a, str) and a.strip()] if isinstance(areas, list) else []
    return players, (data.get("origin_key") or None), areas


def _norm(s: str | None) -> str:
    """Case/punctuation-insensitive key: 'the Office speaker' → 'office'.
    Shared with the M11 sentence parser (music_resolve.room_key)."""
    return music_resolve.room_key(s)


def strict_key(s: str | None) -> str:
    """The key the strict check compares (work item M56): case, a leading
    'the'/'my', a trailing 'speaker(s)'/'player(s)'/'room', punctuation
    (a trailing full stop included) and curly against straight apostrophes
    do not matter: 'the Sonos Move Derp speaker.' → 'sonos move derp',
    "Cameron's MacBook Pro" and 'Cameron’s MacBook Pro' → 'camerons macbook
    pro'. Its own function: room_key is shared with the M11 parser."""
    s = (s or "").casefold().replace("'", "").replace("\u2019", "").replace("\u2018", "")
    s = " ".join("".join(ch if ch.isalnum() else " " for ch in s).split())
    s = re.sub(r"^(the|my)\s+", "", s)
    s = re.sub(r"\s+(speakers?|players?|room)$", "", s)
    return s


class PlayerRefused(HTTPException):
    """The strict check's refusal (M56): the model's `player` is not a
    speaker or room on the house's list. Answered as a 400 with
    `player_refused: true` beside the detail (the handler below), so the
    orchestrator can send it back to the model once, and only this refusal."""

    def __init__(self, detail: str, spoken: str):
        super().__init__(status_code=400, detail=detail)
        self.spoken = spoken


@app.exception_handler(PlayerRefused)
async def _player_refused(request, exc: PlayerRefused):
    return JSONResponse({"detail": exc.detail, "player_refused": True}, status_code=400)


def _label(targets: list[dict], area: str | None) -> str:
    if area:
        return f"the {area} speaker{'s' if len(targets) > 1 else ''}"
    return f"the {targets[0]['name']} speaker"


def _by_area(players: list[dict], area: str) -> list[dict]:
    """Every MA player in `area` — but a room with a sync group targets the
    group only (the fork's rule; individual players would play unsynced)."""
    ps = [p for p in players if p["area"] and _norm(p["area"]) == _norm(area)]
    groups = [p for p in ps if p.get("type") == "group"]
    return groups or ps


def _no_player_room(spoken_key: str, ha_areas: list[str] | None, player_areas: list[str],
                    strict: bool = False) -> str | None:
    """The one HA area the spoken words name (exact, else a single substring
    hit, like rungs 2 and 4) when it holds no Music Assistant player.
    strict (M56): the exact match only, on strict_key; `spoken_key` is then
    a strict_key."""
    if not spoken_key:
        return None
    key = strict_key if strict else _norm
    have = {key(a) for a in player_areas}
    bare = sorted({a for a in (ha_areas or []) if key(a) and key(a) not in have}, key=str.lower)
    exact = [a for a in bare if key(a) == spoken_key]
    if exact:
        return exact[0]
    if strict:
        return None
    # The spoken words inside an area's name ("basement" in "basement
    # theater"), or the area's name as whole words inside what was spoken
    # ("bedroom" in "upstairs bedroom"). Not a bare substring the other way:
    # "den" inside "garden" names no room.
    words = f" {spoken_key} "
    sub = [a for a in bare if spoken_key in _norm(a) or f" {_norm(a)} " in words]
    return sub[0] if len(sub) == 1 else None


def _no_speaker(area: str, lead: str = "the") -> str:
    return f"{lead} {area} has no Music Assistant speaker"


_NO_SPEAKER_NOTE = " (no Music Assistant speaker in the {area})"
_NO_SPEAKER_NOTE_RE = re.compile(r" \(no Music Assistant speaker in the [^)]*\)$")


def _unavailable_sentence(targets: list[dict], label: str, tail: str = "") -> str:
    """"<names> is unavailable<tail>", keeping the label's own-room note
    (resolve_players) when the target is the default for a room with no
    player: otherwise a basement request hears only that the kitchen speaker
    is off (sprint M22)."""
    names = " and ".join(t["name"] for t in targets)
    note = m.group(0) if (m := _NO_SPEAKER_NOTE_RE.search(label or "")) else ""
    return f"{names} {'is' if len(targets) == 1 else 'are'} unavailable{note}{tail}"


def resolve_players(spoken: str | None, origin_area: str | None,
                    players: list[dict], default_entity: str,
                    origin_key: str | None = None,
                    ha_areas: list[str] | None = None,
                    strict: bool = False,
                    origin_player: str | None = None) -> tuple[list[dict], str]:
    """The Kronk blueprint fork's order (ha/blueprints/mass_assist_kronk.yaml):
    named player → named room (group-preferred) → substring name → substring
    room → OWN DEVICE (origin_key) → own room (group-preferred) → default.

    Returns (targets, speakable label). Raises HTTPException carrying the
    sentence the voice pipeline will speak.

    `ha_areas` (every area HA has, from the same template call) only changes
    what a failure or a fallback says, never which players are picked
    (sprint M22, INVESTIGATION_2026-11-19_basement_aerosmith.md fix 3): a
    spoken room HA has but with no Music Assistant player is refused with
    that cause, and an origin room with no player still plays on the
    default, with the label saying why: "the Kitchen speaker (no Music
    Assistant speaker in the Basement Theater)".

    `strict` (work item M56): the spoken words are the music agent's pick
    from the speaker list it was given. Only rung 1 (exact player name),
    rung 2 (exact room) and _no_player_room's exact match apply, on
    strict_key; the substring rungs do not, and anything else raises
    PlayerRefused. No spoken words: the unnamed rungs, as without it. A
    name pick of a player that is its room's one player is spoken as the
    room ("the Basement Theater speaker"; M56 fix round 1, F3): which
    player plays is the same.

    `origin_player` (M56 fix round 1): the satellite's own player by name,
    from a hand-off's " on the <player>"; rung 5 when there is no origin_key.
    """
    if not players:
        raise HTTPException(
            status_code=503,
            detail="Home Assistant lists no Music Assistant players — is Music Assistant running and connected?",
        )
    if spoken and spoken.strip():
        key = strict_key(spoken) if strict else _norm(spoken)
        name_key = strict_key if strict else _norm
        areas = sorted({p["area"] for p in players if p["area"]}, key=str.lower)

        def _pick_name(cands: list[dict]) -> tuple[list[dict], str] | None:
            if len(cands) > 1:
                names = ", ".join(p["name"] for p in cands)
                raise HTTPException(
                    status_code=400,
                    detail=f"'{spoken}' matches more than one speaker: {names}. Say which one.",
                )
            if not cands:
                return None
            room = cands[0]["area"]
            if strict and room and _by_area(players, room) == cands:
                return cands, _label(cands, room)      # the room's one player: say the room (F3)
            return cands, _label(cands, None)

        def _pick_area(hit: list[str]) -> tuple[list[dict], str] | None:
            if len(hit) > 1:
                raise HTTPException(
                    status_code=400,
                    detail=f"'{spoken}' matches more than one room: {', '.join(hit)}. Say which one.",
                )
            if not hit:
                return None
            targets = _by_area(players, hit[0])
            return targets, _label(targets, hit[0])

        # The blueprint matches exactly, name before area. Substring tolerance
        # ("the sonos", "sonos move speaker") comes AFTER both exact rungs so
        # a room name inside a device name ("kitchen" in "kitchen-voice-pe-ma")
        # never steals a room request from the area.
        if picked := _pick_name([p for p in players if name_key(p["name"]) == key]):
            return picked                                                   # 1. exact player name
        if picked := _pick_area([a for a in areas if name_key(a) == key]):
            return picked                                                   # 2. exact area
        if not strict and key and (picked := _pick_name([p for p in players
                                          if key in _norm(p["name"]) or _norm(p["name"]) in key])):
            return picked                                                   # 3. substring player name
        if not strict and key and (picked := _pick_area([a for a in areas
                                                         if key in _norm(a) or _norm(a) in key])):
            return picked                                                   # 4. substring area
        known_names = ", ".join(sorted(p["name"] for p in players))
        known_areas = ", ".join(areas) or "none assigned"
        if (bare := _no_player_room(key, ha_areas, areas, strict=strict)):
            raise HTTPException(
                status_code=400,
                detail=f"{_no_speaker(bare, 'The')}. Rooms with a speaker: {known_areas}.",
            )
        unknown = (f"I don't know a speaker or room called '{spoken}'. "
                   f"Speakers: {known_names}. Rooms with a speaker: {known_areas}.")
        if strict:
            raise PlayerRefused(unknown, spoken)
        raise HTTPException(status_code=400, detail=unknown)
    # 5. own device: the MA player on the satellite that heard the request
    if origin_key:
        own = [p for p in players if p.get("device_key") == origin_key]
        if own:
            return own, _label(own, own[0]["area"])
    elif own := _own_by_name(players, origin_player):
        return own, _label(own, own[0]["area"])
    # 6. own room (the satellite's area), group-preferred
    bare_origin = None
    if origin_area:
        targets = _by_area(players, origin_area)
        if targets:
            return targets, _label(targets, targets[0]["area"])
        bare_origin = origin_area   # the room that asked has no player: say so (M22)
    # 7. default
    if not default_entity:
        lead = f"{_no_speaker(bare_origin, 'The')} and" if bare_origin else "No speaker named and"
        raise HTTPException(status_code=400, detail=f"{lead} no default speaker is configured.")
    dflt = [p for p in players if p["entity_id"] == default_entity]
    if not dflt:
        raise HTTPException(
            status_code=503,
            detail=f"The default speaker '{default_entity}' is not registered with Music Assistant in Home Assistant.",
        )
    label = _label(dflt, dflt[0]["area"])
    # The cause rides in the label as a parenthesis, so every reply that names
    # the target says it and still reads as one sentence wherever the label
    # sits ("Now playing X on …", "… did not start on … within 10 s").
    return dflt, (label + _NO_SPEAKER_NOTE.format(area=bare_origin) if bare_origin else label)


# The music blueprint's hand-off writes the target into the words, because
# conversation.process can't carry the satellite's device id
# (ha/blueprints/mass_assist_kronk.yaml, kronk_text): "<sentence> in the
# <room>" or "<sentence> on the <player friendly name>". The model is asked
# to copy it into play_music's `player` and sometimes doesn't, and the play
# then fell to MUSIC_DEFAULT_PLAYER (work item M47: an office album played
# in the kitchen). Only that trailing clause is read, and only when its words
# are exactly a player's name or a room that holds a player, so a title such
# as "Spirit on the Water" or "Kitchen Sink" is never taken for a room.
_SAID_TARGET_RE = re.compile(r"(?:^|\s)(?:in|on)\s+the\s+", re.IGNORECASE)


def said_target(said: str | None, players: list[dict]) -> str | None:
    """The target words of a trailing "in the <room>" / "on the <player>"
    in the user's sentence when they exactly name a Music Assistant player
    or a room holding one (resolve_players' exact rungs), else None. Tried
    from the right-hand end, so the hand-off's own clause wins over one
    inside a title."""
    if not said or not players:
        return None
    names = {_norm(p["name"]) for p in players if p.get("name")}
    names |= {_norm(p["area"]) for p in players if p.get("area")}
    names.discard("")
    for m in reversed(list(_SAID_TARGET_RE.finditer(said))):
        target = said[m.end():].strip().rstrip(".!?,;: ").strip()
        if target and _norm(target) in names:
            return target
    return None


def _own_by_name(players: list[dict], origin_player: str | None) -> list[dict]:
    """The player a hand-off named as the satellite's own (" on the
    <player>"), by its exact name on the strict key; empty when none."""
    if not origin_player or not strict_key(origin_player):
        return []
    return [p for p in players if strict_key(p["name"]) == strict_key(origin_player)][:1]


def _fallback_source(players: list[dict], origin_area: str | None, origin_key: str | None,
                     origin_player: str | None = None) -> str:
    """Which of resolve_players' unnamed rungs picked the target: the
    satellite's own player or room ("origin"), or the default."""
    if origin_key and any(p.get("device_key") == origin_key for p in players):
        return "origin"
    if not origin_key and _own_by_name(players, origin_player):
        return "origin"
    if origin_area and _by_area(players, origin_area):
        return "origin"
    return "default"


def _said_names_room(said: str | None, players: list[dict], ha_areas: list[str] | None) -> str | None:
    """A room or player name the sentence holds as whole words, for the
    warning when a play fell to the default anyway."""
    if not said:
        return None
    words = f" {' '.join(re.sub(r'[^0-9a-z]+', ' ', said.lower()).split())} "
    cands = [p.get("name") for p in players] + [p.get("area") for p in players] + list(ha_areas or [])
    for c in cands:
        k = " ".join(re.sub(r"[^0-9a-z]+", " ", _norm(c)).split())
        if k and f" {k} " in words:
            return c
    return None


def resolve_play_target(req: "MusicRequest", players: list[dict], origin_key: str | None,
                        ha_areas: list[str] | None) -> tuple[list[dict], str, str]:
    """(targets, label, source) for a play: the model's `player`, else the
    hand-off's trailing room in `said` (said_target), else origin, else the
    default, through resolve_players. `source` is model | said | origin |
    default, recorded on the music.target span (work item M47)."""
    spoken, source = req.player, "model"
    said_hit = None
    if not (spoken and spoken.strip()):
        spoken, source = None, None
        if (said_hit := said_target(req.said, players)):
            try:
                targets, label = resolve_players(said_hit, None, players, MUSIC_DEFAULT_PLAYER,
                                                 origin_key=None, ha_areas=ha_areas)
                spoken, source = said_hit, "said"
            except HTTPException as e:
                logger.info("music: said target %r did not resolve (%s); falling through",
                            telemetry.text(said_hit, 80), telemetry.text(e.detail, 200))
                said_hit = None
    if source != "said":
        # The strict check applies to the model's own pick only (M56): a
        # missing player keeps the said / origin / default rungs.
        strict = req.player_listed and source == "model"
        try:
            targets, label = resolve_players(spoken, req.origin_area, players, MUSIC_DEFAULT_PLAYER,
                                             origin_key=origin_key, ha_areas=ha_areas, strict=strict,
                                             origin_player=req.origin_player)
        except PlayerRefused as e:
            # The model's words, gated as free text (telemetry.text).
            logger.info("music: player %r is not on the speaker list; refused",
                        telemetry.text(e.spoken, 80))
            with telemetry.span("music.target", **{"music.target_source": source,
                                                   "music.player_listed": req.player_listed,
                                                   "music.player_refused": telemetry.text(e.spoken, 120)}):
                pass
            raise
        if source is None:
            source = _fallback_source(players, req.origin_area, origin_key, req.origin_player)
    room = _said_names_room(req.said, players, ha_areas) if source == "default" else None
    if room:
        # A room or player name from HA's own list, not free text: logged as is.
        logger.warning("music: no player named and none read from the sentence, but it names %r; "
                       "playing on the default %s", room, [t["entity_id"] for t in targets])
    # said_hit is a name from the same list (said_target matches it exactly).
    with telemetry.span("music.target", **{"music.target_source": source,
                                           "music.targets": [t["entity_id"] for t in targets],
                                           "music.target_said": said_hit,
                                           "music.default_but_said_names": room,
                                           "music.player_listed": req.player_listed}):
        pass
    return targets, label, source


async def _fetch_players(client: httpx.AsyncClient, headers: dict,
                         origin_device: str | None = None) -> tuple[list[dict], str | None, list[str]]:
    """(players, origin_key, HA area names) from one HA template call."""
    try:
        resp = await client.post(f"{HA_URL}/api/template", headers=headers,
                                 json={"template": _players_template(origin_device)})
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Home Assistant is unreachable ({type(e).__name__}).")
    if resp.status_code >= 400:
        logger.warning("player list template failed (%s): %s", resp.status_code, resp.text[:300])
        raise HTTPException(
            status_code=502,
            detail=f"Home Assistant could not list the music players (HTTP {resp.status_code}).",
        )
    try:
        return parse_player_payload_areas(resp.text)
    except ValueError:
        logger.warning("player list template returned non-JSON: %s", resp.text[:300])
        raise HTTPException(status_code=502, detail="Home Assistant returned an unreadable player list.")


async def _get_state(client: httpx.AsyncClient, headers: dict, entity: str) -> dict:
    return (await client.get(f"{HA_URL}/api/states/{entity}", headers=headers)).json()


def _now_playing_key(state: dict) -> tuple:
    """What a player is doing, for before/after comparison around play_media."""
    attrs = state.get("attributes", {}) or {}
    return (state.get("state"), attrs.get("media_content_id"), attrs.get("media_title"))


def speaker_list(players: list[dict]) -> dict:
    """GET /music/players' answer from _fetch_players' list (work item M56):
    every Music Assistant player's name, room and whether it is a group,
    sorted by name; the rooms that hold a player, sorted; and the players
    whose strict_key equals a room's (`name_is_room`: rung 1, the name,
    wins over the room; the orchestrator warns). Names and rooms only: no
    state, entity id or volume, so the answer, and the text built from it,
    is the same from one request to the next."""
    listed = sorted(({"name": p["name"], "room": p["area"], "group": p.get("type") == "group"}
                     for p in players), key=lambda p: (p["name"].casefold(), p["name"]))
    rooms = sorted({p["area"] for p in players if p["area"]}, key=lambda a: (a.casefold(), a))
    room_keys = {strict_key(a) for a in rooms}
    clash = [p["name"] for p in listed if strict_key(p["name"]) in room_keys]
    # The streaming services a sentence can name ("on Pandora"), which are
    # not speakers: tool_service reads a named service from `said` itself
    # (taste.SERVICE_NAMES, M46). M56 fix round 1: with the hand-off's room
    # off the sentence, the model sent "Pandora" as the player.
    services = sorted(v for k, v in taste.SERVICE_NAMES.items() if k != "filesystem_local")
    return {"players": listed, "rooms": rooms, "name_is_room": clash, "services": services}


@app.get("/music/players")
async def music_players():
    """The house's speaker list for the music agent (work item M56): one
    read of the same HA template call /music resolves against, so the list
    the model picks from is the list the check uses."""
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=5) as client:
        players, _, _ = await _fetch_players(client, headers)
    if not players:
        raise HTTPException(
            status_code=503,
            detail="Home Assistant lists no Music Assistant players — is Music Assistant running and connected?",
        )
    return speaker_list(players)


@app.post("/music")
async def play_music(req: MusicRequest):
    """The live music path: the orchestrator's play_music. A separate
    `artist` is searched as if the query had said "X by Y" (M43 fix round 1,
    F2; music_resolve.normalize)."""
    return await _play_music_live(req)


async def _play_music_live(req: MusicRequest):
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    if not req.query.strip() and req.pick is None:
        raise HTTPException(status_code=400, detail="query must not be empty")

    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10) as client:
        players, origin_key, ha_areas = await _fetch_players(client, headers, req.origin_device)
        targets, label, source = resolve_play_target(req, players, origin_key, ha_areas)

        # The list carries live state, so a powered-off player is caught here
        # with a clear sentence instead of a misleading 200 from the service call.
        live = [t for t in targets if t["state"] != "unavailable"]
        if not live:
            raise HTTPException(
                status_code=503,
                detail=_unavailable_sentence(targets, label, " — it may be powered off or asleep."),
            )
        entities = [t["entity_id"] for t in live]
        logger.info("music request query=%r artist=%r media_type=%r player=%r shuffle=%r%s -> %s (target from %s)",
                    telemetry.text(req.query, 120), telemetry.text(req.artist, 120), req.media_type,
                    req.player, req.shuffle,
                    f" pick={req.pick.media_type} {telemetry.text(req.pick.uri, 120)!r}" if req.pick else "",
                    entities, source)
        if req.pick is not None:
            return await _play_pick(client, headers, entities, label, req)

        # A radio request names the Pandora station it will play, and whether
        # this play creates it; the play then goes by that station's URI so
        # the station named is the station played.
        # A provider hint ("… on YouTube Music", "… from Atlas") is not part
        # of the title — MA searched for it and found nothing — and a pasted
        # YouTube Music link plays by its URI (music_resolve.py).
        nq = music_resolve.normalize(req.query, req.artist, combine_artist=True)
        media_type = nq.uri_type or req.media_type
        kind = (req.kind or "").strip().lower()

        # "Radio" and the station name come from the user's own sentence,
        # not the model's arguments: on one request repeated ten times the
        # model dropped media_type 4 times and cut the name 3 times, and a
        # typeless "90s and 2000s" then played a YouTube album
        # (INVESTIGATION_2026-11-07_ma_pandora_and_ui.md, 2026-11-08 bench).
        # A sentence that names a station overrides the model's "genre" too:
        # it marked "… today's hits radio" genre and played a 90s playlist.
        said_q = None
        if not nq.uri and kind != "another":
            if (said_station := music_resolve.radio_name(req.said)):
                said_q = music_resolve.normalize(said_station)
                if (media_type or "").lower() != "radio" or kind == "genre":
                    logger.info("music: %r names a station; media_type %r kind %r -> radio",
                                telemetry.text(req.said, 120), media_type, kind)
                    media_type, kind = "radio", "named"

        # A genre or "not that" request: Kronk picks (MUSIC_TASTE_AGENT_PLAN
        # step 5). An undeclared request is a genre when the query is one
        # ("jazz", "some deep house") and nothing says it's a specific item.
        if kind == "another":
            return await _play_genre(client, headers, entities, label, req, _another_plan(entities))
        if kind == "genre" or (kind != "named" and not media_type and not nq.uri):
            # No phrase ("music") is "play some music": the top of the
            # profile. With music.yaml stripped_request.refuse on, not when
            # the user's own sentence holds no word for music at all: what
            # it named was lost on the way (sprint M23, taste.said_request).
            # Off by default, and the sentence is then not read: the guard
            # refused ordinary requests in both end-to-end tests
            # (docs/sprint/M23-fix2.md).
            if config_loader.current().music.stripped_request.refuse and not taste.genre_phrase(nq.text):
                generic, what = taste.said_request(req.said, players)
                if generic is False:
                    raise await _stripped_request(req, what, players)
            plan = await _genre_plan(nq, forced=(kind == "genre"), area=live[0].get("area"), said=req.said)
            if plan:
                return await _play_genre(client, headers, entities, label, req, plan)

        is_radio = (media_type or "").lower() == "radio"
        # A station MA names exactly plays at once (the model's query, the
        # radio rule: _pandora_station). The user's own sentence (said_q)
        # only adds candidates below.
        station = await _pandora_station(nq.text) if is_radio and not nq.uri else None
        # Every other named play: code plays only an exact match
        # (music_resolve.exact_match, work item M61-step2). Anything else is
        # the music agent's to decide, from the ranked candidates with no
        # score floor (`candidates`), or a not-found naming the closest.
        # There is no fuzzy play and no literal play by name: a play_media
        # by name runs MA's own search and plays its top hit ("Old Man
        # Sings" played "Late Night with Jimmy Fallon", 2026-10-21,
        # INVESTIGATION_2026-10-21_playlist_miss_wrong_music.md). A pasted
        # link plays by its URI. Radio searches the household's whole
        # station list too: Pandora names stations "<seed> Radio", and "90s,
        # 2000's and today's hits" missed "90s, 2000s, Today's Hits Radio"
        # (INVESTIGATION_2026-10-25_pandora_station_name_miss.md).
        resolved = None
        if not nq.uri and station is None:
            ranked: list = []
            ties: list = []
            resolved, best_guess, searched = await _resolve_named(
                nq, media_type, also=[said_q] if said_q else [], ranked=ranked, ties=ties)
            if not searched:
                raise HTTPException(status_code=503, detail=MA_SEARCH_FAILED_SENTENCE)
            if not resolved:
                not_found = (_same_name_sentence(ties) if ties
                             else _not_found_sentence(nq, media_type, best_guess))
                # A call the model marked genre, which the genre plan did not
                # read as one (row 9, "play some Asset Jazz."), gets no
                # candidate round: it plays an exact name or ends on the
                # not-found, never a named pick from search hits (M61-step2
                # fix round 1, F4). This fall-through to the named path is
                # older than the step (the resolver, 4394732; the candidate
                # round, M43): before it, the 0.70 floor offered row 9 two
                # candidates and the model picked none; with eight and no
                # floor it picked the playlist "Asset".
                if req.candidates and kind != "genre" and (
                        offer := _candidates(ranked, req.candidates, nq.provider)):
                    return _undecided(label, offer, not_found, same_name=bool(ties))
                raise HTTPException(status_code=502, detail=not_found)
            if is_radio and "pandora" in resolved.providers:
                station = {"name": resolved.name, "uri": resolved.uri, "created": False}
        if resolved:
            service_data = _named_play_data(resolved.uri, resolved.media_type)
        elif nq.uri:
            service_data = _named_play_data(nq.uri, media_type)
        else:
            service_data = _named_play_data(station["uri"], media_type)
        if nq.provider or nq.uri:
            logger.info("music query normalized %r -> %r (provider=%s)", telemetry.text(req.query, 120),
                        telemetry.text(service_data["media_id"], 120), nq.provider)
        return await _play_named(client, headers, entities, label, service_data, bool(req.shuffle),
                                 resolved, station)


# The most candidates a play that is not exact offers (M61 ruling 1.6; the
# orchestrator's tools.MAX_CANDIDATES).
CANDIDATE_CAP = 8
# MA answered no search at all (unreachable, or every search failed): a
# specific failure, never a play by name (M61-step2, scope 3; tenet 7).
MA_SEARCH_FAILED_SENTENCE = ("Music Assistant could not be searched: it did not answer, "
                             "so nothing was played.")


def _candidates(ranked: list, limit: int, provider: str | None = None) -> list[dict]:
    """The candidates a play that is not exact offers (M43; M61-step2): one
    copy per item (music_resolve.merged), best ranked first, at most
    `limit` and CANDIDATE_CAP. No floor: no candidate is dropped for its
    score. The scores stay, for the order."""
    return [{"name": c.name, "artist": c.artist, "media_type": c.media_type, "uri": c.uri,
             "providers": sorted(c.providers), "library": c.in_library, "score": round(c.score, 3)}
            for c in music_resolve.merged(ranked, provider)][:min(limit, CANDIDATE_CAP)]


def _undecided(label: str, offer: list[dict], not_found: str, same_name: bool = False) -> dict:
    """A search that found candidates and no winner, asked for candidates
    (M43): nothing is played; the music agent picks one, or answers none of
    them, which ends on `not_found` (the 502's sentence, M43 fix round 1),
    or says it could not tell. `library` on a candidate: the household's
    library holds it. `same_name` (fix round 1, F2): two or more items match
    the asked name exactly, and `not_found` names them (_same_name_sentence)
    rather than saying nothing was found."""
    with telemetry.span("music.undecided", **{"music.candidates_offered": len(offer),
                                              "music.same_name": same_name}):
        pass
    logger.info("music undecided: %d candidates offered: %s", len(offer),
                "; ".join(f"{c['media_type']} {telemetry.text(c['name'], 80)!r} ({c['score']:.2f})" for c in offer))
    return {"status": "undecided", "player": label, "candidates": offer, "not_found": not_found,
            "same_name": same_name}


async def _play_pick(client: httpx.AsyncClient, headers: dict, entities: list[str], label: str,
                     req: MusicRequest) -> dict:
    """Play a candidate the music agent picked (M43): its URI and type, no
    search, the same play, verify and dry run as a resolved item."""
    pk = req.pick
    if not pk.uri.strip() or pk.media_type not in RESOLVE_TYPES + ["radio"]:
        raise HTTPException(status_code=400, detail="pick needs a URI and a known media type")
    resolved = music_resolve.Candidate(uri=pk.uri, media_type=pk.media_type, name=pk.name or pk.uri,
                                       artists=[pk.artist] if pk.artist else [], providers=set(pk.providers))
    station = ({"name": resolved.name, "uri": resolved.uri, "created": False}
               if pk.media_type == "radio" and "pandora" in resolved.providers else None)
    return await _play_named(client, headers, entities, label, _named_play_data(pk.uri, pk.media_type),
                             bool(req.shuffle), resolved, station)


STRIPPED_SENTENCE = "I didn't catch what to play."


async def _stripped_request(req: MusicRequest, what: str, players: list[dict]) -> HTTPException:
    """The query reached /music with no terms ("music") but the sentence the
    user spoke named something: the subject was dropped on the way (the
    coordinator's rewrite kept "play music in the Kitchen" of "Play right
    here, right now, bud. That boy's slow."; INVESTIGATION_2026-11-21_cracker_radio.md,
    fix 2). Do not pick from the profile. Say so, and name the closest match
    the resolver finds for the sentence's words, when it finds one good
    enough to hint (resolver.hint_min_score, as "The closest I found was …"
    elsewhere). Nothing plays."""
    with telemetry.span("music.stripped_request") as sp:
        parsed = music_resolve.parse_sentence("play " + what, players)
        hint = None
        if parsed.music and (parsed.name or parsed.words):
            nq = music_resolve.normalize(parsed.name or parsed.words, parsed.artist)
            resolved, best, _ = await _resolve_named(nq, parsed.type)
            hint = resolved or best
        detail = STRIPPED_SENTENCE
        if hint and hint.score >= music_resolve.policy().hint_min_score:
            by = f" by {hint.artist}" if hint.artist else ""
            detail += f" The closest I found was {hint.name}{by}."
        else:
            hint = None
        sp.set(**{"music.outcome": "refused", "music.hint_score": round(hint.score, 3) if hint else None})
    logger.info("music: query %r has no terms but the sentence %r names something: refused (hint %s)",
                telemetry.text(req.query, 120), telemetry.text(req.said, 200),
                f"{hint.media_type} {telemetry.text(hint.name, 120)!r} {hint.score:.2f}" if hint else None)
    return HTTPException(status_code=422, detail=detail)


def _named_play_data(media_id: str, media_type: str | None) -> dict:
    """play_media service data for a named play: the item, its type when
    known, and enqueue replace (music_resolve.PLAY_ENQUEUE): "play X" means
    X, not X and then the rest of the old queue."""
    data = {"media_id": media_id}
    if media_type:
        data["media_type"] = media_type
    data["enqueue"] = music_resolve.PLAY_ENQUEUE
    return data


async def _play_named(client: httpx.AsyncClient, headers: dict, entities: list[str], label: str,
                      service_data: dict, want_shuffle: bool, resolved: "music_resolve.Candidate | None",
                      station: dict | None) -> dict:
    """Play one resolved item and verify it started: the tail of /music
    (a resolved item, a station, or a pick)."""
    if MUSIC_DRY_RUN:
        return _dry_run_play(label, entities, service_data, want_shuffle, resolved, station)
    # No blind retry without media_type: MA's untyped search always
    # returns *something* — "zzqx florbent nonexistent" played Akon
    # (2026-09-30, live test). The resolver above is the checked retry.
    await _shuffle_before_play(client, headers, entities, want_shuffle)
    started, failure = await _play_verified(client, headers, entities, service_data)
    if started is not None:
        entity, state = started
        attrs = state.get("attributes", {})
        # Shuffle is a player (queue) setting, not a play_media
        # option — set it explicitly every time, on or off, so a
        # previous "shuffle" never leaks into the next album. Set
        # before the play (above); this is the retry for a queue that
        # refused it then. Reported from the player's own attribute
        # afterwards, not from the request.
        shuffle = bool(attrs.get("shuffle"))
        if want_shuffle != shuffle:
            try:
                await ha_call_service("media_player", "shuffle_set",
                                      {"shuffle": want_shuffle},
                                      target={"entity_id": entities})
                state = (await client.get(f"{HA_URL}/api/states/{entity}", headers=headers)).json()
                shuffle = bool(state.get("attributes", {}).get("shuffle"))
            except HAServiceError as e:
                logger.warning("shuffle_set failed on %s: %s", entity, e)
        result = {
            "status": "playing",
            "player": label,
            "artist": attrs.get("media_artist"),
            "title":  attrs.get("media_title"),
            "shuffle": shuffle,
        }
        if station:
            result["station"] = {"name": station["name"], "created": station["created"]}
        if resolved:
            result["resolved"] = {"name": resolved.name, "artist": resolved.artist,
                                  "media_type": resolved.media_type}
        return result
    if failure:
        raise HTTPException(status_code=502, detail=_failure_sentence(failure))
    raise HTTPException(status_code=502, detail=_no_start_sentence(label))


def _dry_run_play(label: str, entities: list[str], service_data: dict, shuffle: bool,
                  resolved: "music_resolve.Candidate | None", station: dict | None) -> dict:
    """A named play under MUSIC_DRY_RUN: everything up to play_media, then stop."""
    extra: dict = {"would_play": service_data, "shuffle": shuffle}
    if resolved:
        what = " by ".join(x for x in (resolved.name, resolved.artist) if x)
        what = f"the {resolved.media_type} {what}" if resolved.media_type else what
        extra["resolved"] = {"name": resolved.name, "artist": resolved.artist,
                             "media_type": resolved.media_type}
    elif station:
        what = f"the Pandora station {station['name']}" + (", made new" if station["created"] else "")
    else:
        mt = service_data.get("media_type")
        what = f"the {mt} {service_data['media_id']}" if mt else f"Music Assistant's top hit for {service_data['media_id']}"
    if station:
        extra["station"] = {"name": station["name"], "created": station["created"]}
    shuffled = ", shuffled" if shuffle else ""
    return _dry_run_result("play", label, entities,
                           f"Dry run: would play {what} on {label}{shuffled}. Nothing was sent to the speaker.",
                           **extra)


def _same_name_sentence(ties: list["music_resolve.Candidate"]) -> str:
    """The ending when two or more items match the asked name exactly and
    none was chosen (M61-step2 fix round 1, F2): "I found The Division Bell
    by Pink Floyd and by Amiteve and couldn't tell which you meant." Never
    "couldn't find": the name was found, more than once. Up to three named."""
    shown = ties[:3]
    first = shown[0]
    if all(music_resolve.fold(c.name) == music_resolve.fold(first.name) and c.media_type == first.media_type
           and c.artist for c in shown):
        head, parts = f"{first.name} ", [f"by {c.artist}" for c in shown]
    else:
        head, parts = "", [f"the {c.media_type} {c.name}" + (f" by {c.artist}" if c.artist else "")
                           for c in shown]
    if len(ties) > 3:
        parts.append(f"{len(ties) - 3} more")
    what = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"I found {head}{what}, and couldn't tell which you meant."


def _not_found_sentence(nq: "music_resolve.Query", media_type: str | None,
                        best_guess: "music_resolve.Candidate | None") -> str:
    mt = (media_type or "").lower()
    mt = "station" if mt == "radio" else mt
    what = f"{'an' if mt[:1] in 'aeiou' else 'a'} {mt}" if mt else "anything"
    by = f" by {nq.artist}" if nq.artist else ""
    detail = f"I couldn't find {what} called {nq.name or nq.text}{by} in Music Assistant."
    if best_guess and best_guess.score >= music_resolve.policy().hint_min_score:
        gby = f" by {best_guess.artist}" if best_guess.artist else ""
        detail += f" The closest I found was {best_guess.name}{gby}."
    return detail


def _failure_sentence(failure: str) -> str:
    """HA's / MA's own sentence, spoken as-is ("Playback failed for
    Portishead Radio - no more tracks available"). Prefixed only when the
    message doesn't already say what failed. MA renders the unresolved query
    as a Python list — "['Zorblax Radio']" — which a TTS engine reads
    bracket by bracket; unwrap that one shape."""
    failure = re.sub(r"\['([^']*)'\]", r"\1", failure)
    return failure if failure.lower().startswith(("playback", "music", "home assistant")) \
        else f"Playback failed: {failure}"


def _no_start_sentence(label: str) -> str:
    return ("Music Assistant accepted the request but playback did not start "
            f"on {label} within {_verify_timeout_s()}s — the music "
            "provider may need re-authentication in Music Assistant.")


async def _shuffle_before_play(client: httpx.AsyncClient, headers: dict, entities: list[str],
                               on: bool) -> None:
    """Set the queue's shuffle before play_media, not after. MA shuffles
    only the items after the current one: set after the play, a shuffled
    playlist always opens on its track 1 ("Old Man Sings" opened on "Man
    About a Dog", kitchen 2026-10-21). Set before, MA shuffles as it
    enqueues — three of three random first tracks (basement, same day).
    Best effort: a queue in dynamic (radio) mode refuses it, and the
    caller's after-play set tries again."""
    try:
        state = await _get_state(client, headers, entities[0])
    except httpx.HTTPError as e:
        logger.warning("could not read %s before play: %s", entities[0], e)
        return
    if bool((state.get("attributes") or {}).get("shuffle")) == on:
        return
    try:
        await ha_call_service("media_player", "shuffle_set", {"shuffle": on},
                              target={"entity_id": entities})
    except HAServiceError as e:
        logger.info("shuffle_set before play refused on %s: %s", entities[0], e)


async def _play_verified(client: httpx.AsyncClient, headers: dict, entities: list[str],
                         service_data: dict) -> tuple[tuple[str, dict] | None, str | None]:
    """play_media, then poll until a target plays something new.
    Returns ((entity, state) or None, HA's failure message or None)."""
    with telemetry.span("music.play_verified", **{"music.media_type": service_data.get("media_type"),
                                                  "music.targets": len(entities)}) as sp:
        seen: dict = {}
        started, failure = await _play_verified_inner(client, headers, entities, service_data, seen)
        # music.entity: the target the verify saw start (work item M42: the
        # voice tracer times end of speech to that player's `playing`).
        # same_item: asked for what was already playing, accepted at the
        # deadline, so the span's end is the timeout, not the start.
        sp.set(**{"music.outcome": ("same_item" if started and seen.get("same_item") else
                                    "started" if started and not failure else
                                    "started_after_failure" if started else
                                    "resolve_miss" if failure and _RESOLVE_MISS_RE.search(failure) else
                                    "failed" if failure else "no_start"),
                  "music.entity": started[0] if started else None,
                  "music.failure_kind": failure_kind(failure),
                  "music.failure": telemetry.text(failure or None, 200)})
        return started, failure


async def _play_verified_inner(client, headers, entities, service_data, seen: dict | None = None):
    """The play and its verify. `seen` (optional) gets same_item=True when
    the result is a target accepted at the deadline on the same item."""
    # What each target is doing before the call. Success is the player
    # *changing* to something new, not merely being in `playing`: with
    # music already on, a failed call left the old track playing and the
    # old check reported it as the new one (2026-09-30, "deep house chill
    # music" → spoken "now playing Fountains of Wayne"). Tenet 6.
    before = {e: _now_playing_key(await _get_state(client, headers, e)) for e in entities}
    # Over the websocket so a failure carries HA's / MA's own message
    # (the REST API drops it — see ha_call_service). A failed call still
    # gets the verify poll below: MA has been seen to fail the call AND
    # start playing (2026-09-04, "put on some jazz").
    failure: str | None = None
    try:
        await ha_call_service("music_assistant", "play_media", service_data,
                              target={"entity_id": entities})
    except HAServiceError as e:
        failure = str(e)
    # Verify playback actually started (see header comment): a target
    # reaching `playing` with something other than what it had before.
    # A call that did not fail and a player that stays on the same item
    # (asked for what is already playing) is accepted at the deadline.
    # A resolve miss skips the poll: HA raises it before it calls MA's
    # play_media, so nothing can start, and the poll only added
    # the verify timeout to every "no such radio"
    # (INVESTIGATION_2026-10-21_radio_miss_latency.md).
    # Cadence (work item M44 step 2): the first read runs as soon as the
    # call returns, then one every verify.poll_s, the last at the deadline.
    # A fixed one-second sleep before every read made each verified play a
    # second slower than the player (production verify_lag p50 1,003 ms,
    # every play seen on the first read).
    clock = asyncio.get_event_loop()
    deadline = clock.time() + _verify_timeout_s()
    poll_s = config_loader.current().music.verify.poll_s
    same_item: dict | None = None
    while not (failure and _RESOLVE_MISS_RE.search(failure)):
        for entity in entities:
            state = await _get_state(client, headers, entity)
            if state.get("state") != "playing":
                continue
            if _now_playing_key(state) != before[entity]:
                if failure:
                    logger.warning("play_media reported failure but %s started playing: %s: %s", entity,
                                   failure_kind(failure), telemetry.text(failure, 300))
                return (entity, state), failure
            same_item = same_item or state
        now = clock.time()
        if now >= deadline:
            if same_item is not None and failure is None:
                if seen is not None:
                    seen["same_item"] = True
                return (entities[0], same_item), None
            break
        await asyncio.sleep(min(poll_s, deadline - now))
    return None, failure


# ── Genre requests: Kronk picks (MUSIC_TASTE_AGENT_PLAN steps 5–6) ──────────
# "Play some deep house" → the household's artists tagged deep house (as
# artist radio), our own stations for it, and YTM/Pandora genre playlists
# found by search — ranked by learned taste plus feedback, minus `never`.
# One of the top three plays (weighted random); the ranked list is kept per
# speaker so "not that" plays the next one instantly.
GENRE_SEARCH_TERMS = 2          # provider searches per request (latency)
GENRE_TRIES = 2                 # a pick that won't start → try the next one
PICK_MEMORY_S = 3 * 3600        # how long "not that" can refer back to a pick
_LAST_PICKS: dict[tuple, dict] = {}


def _taste_con(readonly: bool = False):
    try:
        return taste.db_readonly() if readonly else taste.db()
    except (OSError, sqlite3.Error) as e:
        logger.warning("taste db unavailable, picking without it: %s", e)
        return None


async def _genre_plan(nq: "music_resolve.Query", forced: bool, area: str | None,
                      readonly: bool = False, said: str | None = None) -> dict | None:
    """The ranked picks for a genre request, or None when the request isn't
    a genre (and wasn't declared one) or nothing fits — the caller then
    treats it as a named request. `readonly` opens the taste DB read-only
    and never creates the taste file (the offline tests read with it). `said` (the
    user's sentence) is read for a named service (taste.named_service).

    The span says why the pick is what it is (M46 scope 7, tenet 7): the
    phrase and its terms (text), the service named and whether it had
    anything, and the first pick's kind, provider and source."""
    with telemetry.span("music.genre_plan", **{"music.forced": forced}) as sp:
        plan = await _genre_plan_inner(nq, forced, area, readonly, said)
        first = plan["picks"][0] if plan else None
        sp.set(**{"music.picks": len(plan["picks"]) if plan else 0,
                  "music.outcome": "picks" if plan else "not_a_genre",
                  "music.phrase": telemetry.text(plan["phrase"] if plan else taste.genre_phrase(nq.text), 120),
                  "music.terms": telemetry.text(plan["terms"], 200) if plan else None,
                  "music.provider_named": plan["provider"] if plan else None,
                  "music.provider_miss": bool(plan["miss"]) if plan and plan["provider"] else None,
                  "music.provider_results": plan.get("provider_results") if plan and plan["provider"] else None,
                  "music.first_kind": first.kind if first else None,
                  "music.first_provider": first.provider if first else None,
                  "music.first_source": first.source if first else None})
        return plan


async def _genre_plan_inner(nq, forced, area, readonly=False, said=None):
    # The AI-artist review's blocked artists (M58) ride on a copy of the
    # doc: Kronk's picks leave them out, loved or not; a play by name never
    # comes here, so asking for one still plays it.
    taste_doc = {**taste.TASTE.load(create=not readonly), "blocked": ai_artists.blocked_keys()}
    phrase = taste.genre_phrase(nq.text)
    con = _taste_con(readonly)
    try:
        vocab = taste.vocabulary(con, taste_doc) if con else None
        if phrase and not forced:
            known = taste.is_genre(phrase, con, taste_doc, vocab) if con else phrase in taste.BUILTIN_GENRES
            if not known:
                return None
        rule = None
        if not phrase:          # "play some music": a standing rule, else the profile's top
            rule = taste.rule_for(taste_doc, datetime.now(ZoneInfo(taste.TASTE_TZ)), area)
        want = phrase or rule or ""
        terms = taste.genre_terms(want, taste_doc, vocab) if want else []
        local = taste.local_genre_picks(terms, con, taste_doc) if con else []
        remote, results = [], []
        if terms:
            # One search per type: MA 2.11 answers a combined playlist+radio
            # search with the radio only (measured 2026-10-21, "deep house").
            # The phrase is terms[0], so it is always searched (M46 ruling 1a).
            results = await asyncio.gather(*(_ma_search(t, [mt], RESOLVE_SEARCH_LIMIT)
                                             for t in terms[:GENRE_SEARCH_TERMS]
                                             for mt in ("playlist", "radio")))
            remote = taste.provider_genre_picks(terms, results, con, taste_doc)
        provider = taste.named_service(nq.provider, said, want) if want else nq.provider
        picks = taste.choose(local + remote, provider=provider)
    finally:
        if con:
            con.close()
    # A named service with nothing here: the best other pick plays and the
    # reply says so (ruling 2e: "Nothing on Spotify here; playing …").
    # "Nothing" means its searches returned no results at all. Results that
    # matched none of the terms are not nothing: the service has the genre
    # under other names, and the reply names what played without the miss
    # (M46 fix round 1, F1). The span's music.provider_miss is this value.
    found = taste.provider_results(results, provider) if provider and terms else 0
    miss = taste.SERVICE_NAMES.get(provider, provider) if provider and not found and not any(
        taste.serves(p, provider) for p in picks) else None
    # terms are parsed from the request (and rule is the household's stated
    # taste): text, like the request itself (M12 fix 1, F2)
    logger.info("genre request %r -> terms %s rule %r provider %s%s: %d picks, first %s",
                telemetry.text(nq.text, 120), telemetry.text(terms, 200), telemetry.text(rule, 120),
                provider, " (none of its own)" if miss else "", len(picks), picks[:4])
    if not picks:
        return None
    return {"phrase": want, "picks": picks, "start": 0, "terms": terms, "provider": provider, "miss": miss,
            "provider_results": found}


def _another_plan(entities: list[str]) -> dict:
    """'Not that': the next pick from the last genre list on this speaker."""
    last = _LAST_PICKS.get(tuple(sorted(entities)))
    if not last or time.time() - last["ts"] > PICK_MEMORY_S:
        raise HTTPException(status_code=409, detail=(
            "I didn't pick what's playing, so I've got nothing to swap in. Tell me what you'd like."))
    cur = last["picks"][last["i"]]
    if last.get("watch"):
        last["watch"].cancel()
    try:
        taste.set_pick_outcome(last["pick_id"], "rejected", FEEDBACK_REJECTED, cur.key)
    except (OSError, sqlite3.Error) as e:
        logger.warning("could not record the rejection of %s: %s", cur, e)
    nxt = last["i"] + 1
    if nxt >= len(last["picks"]):
        raise HTTPException(status_code=404, detail=(
            f"That's everything I had for {last['phrase'] or 'you'}. Try another genre."))
    return {"phrase": last["phrase"], "picks": last["picks"], "start": nxt}


async def _play_genre(client: httpx.AsyncClient, headers: dict, entities: list[str], label: str,
                      req: MusicRequest, plan: dict, dry_run: bool | None = None) -> dict:
    if MUSIC_DRY_RUN if dry_run is None else dry_run:
        # The pick that would play first; nothing recorded, so "not that"
        # has no list to advance under a dry run.
        pick = plan["picks"][plan["start"]]
        for_what = f", for {plan['phrase']}," if plan.get("phrase") else ""
        miss = f"Nothing on {plan['miss']} here; " if plan.get("miss") and plan["start"] == 0 else ""
        return _dry_run_result(
            "play", label, entities,
            f"Dry run: {miss}would play {pick.label}{for_what} on {label}. Nothing was sent to the speaker.",
            would_play=pick.play_data(),
            pick={"label": pick.label, "phrase": plan["phrase"], "kind": pick.kind, "provider": pick.provider,
                  "source": pick.source, "terms": plan.get("terms"), "named": plan.get("provider"),
                  **({"miss": plan["miss"]} if miss else {})})
    failures = []
    for i in range(plan["start"], min(len(plan["picks"]), plan["start"] + GENRE_TRIES)):
        pick = plan["picks"][i]
        if pick.kind == "artist" and not pick.radio_mode:
            await _shuffle_before_play(client, headers, entities, True)
        started, failure = await _play_verified(client, headers, entities, pick.play_data())
        if started is None:
            logger.warning("genre pick %s did not start: %s: %s", pick,
                           failure_kind(failure) or "no_start", telemetry.text(failure, 300))
            failures.append(_failure_sentence(failure) if failure else _no_start_sentence(label))
            continue
        entity, state = started
        attrs = state.get("attributes", {})
        shuffled = bool(attrs.get("shuffle"))
        if pick.kind == "artist" and not pick.radio_mode and not shuffled:
            # An artist's own tracks in album order is a discography, not a
            # mix. Set before the play; this retries a queue that refused.
            try:
                await ha_call_service("media_player", "shuffle_set", {"shuffle": True},
                                      target={"entity_id": entities})
                shuffled = True
                # Shuffling jumps to another track; the watcher must start
                # from that one or it reads our own jump as a skip (live
                # test 2026-10-21).
                await asyncio.sleep(1)
                state = await _get_state(client, headers, entity)
            except HAServiceError as e:
                logger.warning("shuffle_set for genre pick failed on %s: %s", entity, e)
        pick_id = None
        try:
            pick_id = taste.record_pick(entity, plan["phrase"], pick,
                                        queue=(state.get("attributes") or {}).get("active_queue"))
        except (OSError, sqlite3.Error) as e:
            logger.warning("could not record pick %s: %s", pick, e)
        key = tuple(sorted(entities))
        old = _LAST_PICKS.get(key)
        if old and old.get("watch") and old["pick_id"] != pick_id:
            old["watch"].cancel()
        _LAST_PICKS[key] = {"phrase": plan["phrase"], "picks": plan["picks"], "i": i,
                            "pick_id": pick_id, "ts": time.time(), "watch": None}
        if pick_id is not None:
            _LAST_PICKS[key]["watch"] = _watch_pick(entity, pick_id, pick, state)
        logger.info("genre pick %r on %s: %s (%s)", telemetry.text(plan["phrase"], 120), entities, pick, pick.uri)
        return {
            "status": "playing", "player": label,
            "artist": attrs.get("media_artist"), "title": attrs.get("media_title"),
            "shuffle": shuffled,
            "pick": {"label": pick.label, "phrase": plan["phrase"], "kind": pick.kind,
                     **({"miss": plan["miss"]} if plan.get("miss") and plan["start"] == 0 else {})},
        }
    raise HTTPException(status_code=502, detail=(
        f"I couldn't start anything for {plan['phrase'] or 'you'}. " + (failures[-1] if failures else "")).strip())


# ── Feedback on Kronk's own picks (MUSIC_TASTE_AGENT_PLAN step 6) ─────────
# Kronk learns from its guesses, not from requests by name. After a genre
# pick starts, a watcher polls the speaker: skipped within 30 s or stopped
# within 60 s counts against the pick, still playing at 10 minutes counts
# for it, "not that" (_another_plan) counts against it hardest. Replacing a
# pick with anything else inside the skip window reads as a skip — it is.
# Pandora thumbs feed the same artist scores (rate_music).
FEEDBACK_REJECTED = -1.0
FEEDBACK_SKIPPED  = -0.5
FEEDBACK_STOPPED  = -0.5
FEEDBACK_LISTENED = 0.3
FEEDBACK_THUMB    = 0.5
WATCH_POLL_S      = 10
WATCH_SKIP_S      = 30
WATCH_STOP_S      = 60
WATCH_LISTEN_S    = 600


def _taste_feedback(artist: str | None, delta: float, reason: str) -> None:
    if not artist:
        return
    try:
        taste.record_feedback(taste.artist_key(artist.split(",")[0].strip()), delta, reason)
    except (OSError, sqlite3.Error) as e:
        logger.warning("could not record taste feedback for %r: %s", artist, e)


def _watch_pick(entity: str, pick_id: int, pick, state: dict) -> asyncio.Task:
    return asyncio.get_event_loop().create_task(
        _watch_pick_loop(entity, pick_id, pick, (state.get("attributes") or {}).get("media_title")))


_clock = time.monotonic      # patched in tests


async def _watch_pick_loop(entity: str, pick_id: int, pick, first_title: str | None) -> None:
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    t0 = _clock()

    def done(outcome: str, delta: float) -> None:
        try:
            taste.set_pick_outcome(pick_id, outcome, delta, pick.key)
        except (OSError, sqlite3.Error) as e:
            logger.warning("could not record pick %d outcome %s: %s", pick_id, outcome, e)

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                await asyncio.sleep(WATCH_POLL_S)
                elapsed = _clock() - t0
                try:
                    st = await _get_state(client, headers, entity)
                except (httpx.HTTPError, ValueError):
                    continue
                playing = st.get("state") in ("playing", "buffering")
                title = (st.get("attributes") or {}).get("media_title")
                if not playing:
                    if elapsed <= WATCH_STOP_S:
                        done("stopped", FEEDBACK_STOPPED)
                    return                     # a later pause says nothing about the pick
                if elapsed <= WATCH_SKIP_S and title != first_title:
                    done("skipped", FEEDBACK_SKIPPED)
                    return
                if elapsed >= WATCH_LISTEN_S:
                    done("listened", FEEDBACK_LISTENED)
                    return
    except asyncio.CancelledError:             # "not that" or a newer pick took over
        raise
    except Exception as e:                     # a watcher must never take anything down
        logger.warning("pick watcher for %d stopped: %s", pick_id, e)


# ── Named-request resolution (MUSIC_TASTE_AGENT_PLAN step 2) ────────────────
# One literal play_media found nothing for "Destiny Waving by Ulrich
# Schnauss" (the album is "Destiny Waiving"). Search MA wide, score every
# candidate against the request (music_resolve.py), play the winner by URI.
# Stage 2 only on a miss: a "X by Y" request whose title search found
# nothing confident lists Y's albums and tracks — the misspelled title is
# usually there. Measured 2026-10-21: ~1–1.5 s per fresh search, ~0 cached.
RESOLVE_TYPES = ["artist", "album", "track", "playlist"]
RESOLVE_SEARCH_LIMIT = 10
RESOLVE_ARTIST_LIMIT = 50
RESOLVE_SEARCH_TIMEOUT_S = 8
# Below music.yaml resolver.hint_min_score a "closest I found" is noise.
# No score decides a play (M61-step2): music_resolve.exact_match does.


async def _ma_search(text: str, media_types: list[str], limit: int) -> dict | None:
    try:
        r = await ma_read("music/search", _timeout=RESOLVE_SEARCH_TIMEOUT_S,
                             search_query=text, media_types=media_types, limit=limit)
    except MAError as e:
        logger.warning("music search for %r failed: %s", telemetry.text(text, 120), e)
        return None
    return r if isinstance(r, dict) else None


async def _search_each(text: str, media_types: list[str], limit: int) -> dict | None:
    """One MA search per media type, merged. MA 2.11 shares one `limit`
    across every type of a combined search: "Ulrich Schnauss" as album+track
    with limit 50 answered 7 albums and 49 tracks and missed the album
    "Destiny Waiving" that an album-only search finds (measured 2026-10-21)."""
    parts = await asyncio.gather(*(_ma_search(text, [mt], limit) for mt in media_types))
    if all(p is None for p in parts):
        return None
    merged: dict = {}
    for part in parts:
        for k, v in (part or {}).items():
            if isinstance(v, list):
                merged.setdefault(k, []).extend(v)
    return merged


RESOLVE_RADIO_LIBRARY_LIMIT = 500


# Media types whose whole library is scored for a request of that type:
# MA command, and the search-result key the resolver reads.
_LIBRARY_SCORED = {
    "radio":    ("music/radios/library_items", "radio"),
    "playlist": ("music/playlists/library_items", "playlists"),
}


async def _library_items(media_type: str) -> dict | None:
    """Every library item of `media_type`, shaped like a search result.
    MA's search matches substrings, so "90s, 2000's and today's hits" finds
    nothing while "today's hits" finds "90s, 2000s, Today's Hits Radio"
    (measured 2026-10-25), and a misheard "Hotel Costas" never finds the
    household's "Hotel Costes" playlist (2026-11-08). The household owns a
    few dozen stations and playlists; scoring all of them is cheaper than
    guessing which words MA will match."""
    command, key = _LIBRARY_SCORED[media_type]
    try:
        items = await ma_read(command, limit=RESOLVE_RADIO_LIBRARY_LIMIT)
    except MAError as e:
        logger.warning("library %s listing failed: %s", media_type, e)
        return None
    if isinstance(items, dict):
        items = items.get("items")
    if not isinstance(items, list):
        return None
    return {key: [it for it in items if isinstance(it, dict)]}


async def _resolve_named(nq: "music_resolve.Query", media_type: str | None,
                         also: list["music_resolve.Query"] | None = None,
                         ranked: list | None = None, ties: list | None = None,
                         ) -> tuple["music_resolve.Candidate | None", "music_resolve.Candidate | None", bool]:
    """(exact match to play, top ranked candidate, searched). The match is
    None unless the model's query names exactly one item
    (music_resolve.exact_match, M61-step2); both are None when nothing was
    found; searched is False when Music Assistant answered no search.
    `ranked`, when given, is filled with every candidate scored, best first
    (the candidate answer); `ties`, with the items that match the query
    exactly when two or more do (music_resolve.Resolution.ties)."""
    with telemetry.span("music.resolve", **{"music.media_type": media_type}) as sp:
        winner, best, stage, n, order, searched, tied = await _resolve_named_inner(nq, media_type, also)
        if ranked is not None:
            ranked.extend(order)
        if ties is not None:
            ties.extend(tied)
        sp.set(**{"music.stage": stage, "music.candidates": n,
                  "music.best_score": round(best.score, 3) if best else None,
                  "music.outcome": ("unreachable" if not searched else "exact" if winner
                                    else "candidates" if best else "nothing")})
        return winner, best, searched


async def _resolve_named_inner(nq, media_type, also):
    r = await music_resolve.resolve_named(
        nq, media_type, also, search_each=_search_each, library_items=_library_items,
        library_scored=_LIBRARY_SCORED, all_types=RESOLVE_TYPES,
        search_limit=RESOLVE_SEARCH_LIMIT, artist_limit=RESOLVE_ARTIST_LIMIT)
    if not r.searched:
        return None, None, 1, 0, [], False, []
    best, winner = r.best, r.winner
    logger.info("music resolve %r [%s] stage %d, %d candidates -> %s",
                telemetry.text(nq.text, 120), media_type, r.stage, r.n,
                (f"EXACT {winner.media_type} {winner.name!r} by {winner.artist!r} {winner.uri}" if winner else
                 f"not exact; top {best.media_type} {best.name!r} by {best.artist!r} {best.uri} ({best.score:.2f})"
                 if best else "nothing"))
    return winner, best, r.stage, r.n, r.ranked, True, r.ties


# ── Household taste: the told half (MUSIC_TASTE_AGENT_PLAN step 3) ───────────
# One operator-editable file (/data/music_taste.yaml); "we love X" by voice
# or chat writes the same file. See taste.py.

class TasteRequest(BaseModel):
    action: str                      # love | never | forget | means
    value: str                       # an artist, album, or genre word
    meaning: list[str] | None = None  # for "means": the genres the word stands for


@app.get("/music/taste")
async def get_taste():
    t = taste.TASTE.load()
    return {**t, "error": taste.TASTE.error, "path": str(taste.TASTE.path)}


@app.post("/music/taste")
async def set_taste(req: TasteRequest):
    try:
        said = taste.TASTE.update(req.action, req.value, req.meaning)
    except taste.TasteError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"I couldn't save that — the taste file isn't writable ({e.strerror}).")
    return {"detail": said}


@app.get("/music/taste/profile")
async def get_taste_profile(limit: int = Query(30, ge=1, le=500)):
    """What Kronk has learned: top artists with scores and genres, stations."""
    return taste.profile(limit)


@app.post("/music/taste/rebuild")
async def rebuild_taste_profile():
    """Rebuild the learned profile now (the nightly job, on demand)."""
    try:
        return await taste.rebuild(ma_command)
    except MAError as e:
        raise HTTPException(status_code=502, detail=f"Couldn't read Music Assistant: {e}")


@app.get("/music/stations")
async def list_stations(provider: str = Query("pandora", pattern=r"^[a-z0-9_]{1,40}$")):
    """The library's radio stations that one provider serves (sprint M13:
    the Whisper vocabulary prompt, scripts/build_stt_prompt.py).

    Reads only: MA's library listing through ma_read, and play counts from
    the taste DB opened read-only (a missing DB means 0 plays). The taste
    DB's own `stations.provider` reads `library` for every row, so the
    provider comes from MA's provider_mappings. Ordered by plays, then name.
    """
    try:
        items = await taste._paged(ma_read, "music/radios/library_items")
    except MAError as e:
        raise HTTPException(status_code=502, detail=f"Couldn't read Music Assistant: {e}")
    plays: dict[str, float] = {}
    try:
        con = taste.db_readonly()
        try:
            plays = {r["uri"]: r["plays"] or 0.0 for r in con.execute("SELECT uri, plays FROM stations")}
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning("station plays unavailable (taste DB): %s", e)
    out = []
    for it in items:
        if not isinstance(it, dict) or not (it.get("name") or "").strip():
            continue
        domains = {it.get("provider")} | {m.get("provider_domain") for m in it.get("provider_mappings") or []
                                          if isinstance(m, dict)}
        if provider not in domains:
            continue
        out.append({"name": it["name"].strip(), "uri": it.get("uri"),
                    "plays": round(float(plays.get(it.get("uri"), 0.0)), 3)})
    out.sort(key=lambda s: (-s["plays"], s["name"].casefold(), s["name"]))
    return {"provider": provider, "stations": out}


# ── The music agent's facts (work item M61-step3) ───────────────────────────
# GET /music/facts: the house's music as five blocks, each with its own
# outcome (built, empty, failed), read live on every call (no cache). The
# orchestrator reads it once per music-agent run and puts stations,
# playlists and taste in the system text, recent plays and services in the
# time message. The reads run concurrently, each on its own MA websocket;
# a block whose read fails or has not answered when MUSIC_FACTS_TIMEOUT_S
# runs out is `failed` with its cause, and the others still answer. Reads
# only: the three commands added to MA_READ_COMMANDS for it are
# LIBRARY_READ, PROVIDERS_READ and CONFIG_PROVIDERS_READ, and config/
# providers is always asked without values.
MUSIC_FACTS_TIMEOUT_S = 0.8
MUSIC_FACTS_BLOCKS = ("stations", "playlists", "recent", "taste", "services")
MUSIC_FACTS_RECENT_LIMIT = 10
MUSIC_FACTS_TOP_ARTISTS = 15
# MA's default names for the provider domains a library item maps to, so a
# station or playlist names its provider the way the services block does.
# An unknown domain is shown as it is.
_PROVIDER_LABELS = {"pandora": "Pandora", "ytmusic": "YouTube Music", "spotify": "Spotify",
                    "filesystem_local": "Local files", "builtin": "Music Assistant",
                    "ambient_sounds": "Ambient Sounds"}


def _provider_label(provider: str) -> str:
    """A provider domain or instance id ("ytmusic--kGmHoQDn") as MA's
    default name for its domain; "library" and unknown ones as they are."""
    domain = provider.split("--", 1)[0]
    return _PROVIDER_LABELS.get(domain, provider)


def _item_provider(it: dict) -> str:
    """The provider a library item comes from: its provider_mappings'
    domains other than the library itself (as /music/stations reads them),
    the first by name when there are several."""
    domains = sorted({m.get("provider_domain") for m in it.get("provider_mappings") or []
                      if isinstance(m, dict) and m.get("provider_domain")} - {"library"})
    if not domains and it.get("provider") and it.get("provider") != "library":
        domains = [it["provider"]]
    return _provider_label(domains[0]) if domains else "library"


def _named_items(items) -> list[dict]:
    """[{name, provider}] sorted by folded name, then name, then provider."""
    out = [{"name": it["name"].strip(), "provider": _item_provider(it)}
           for it in items or [] if isinstance(it, dict) and str(it.get("name") or "").strip()]
    out.sort(key=lambda x: (music_resolve.fold(x["name"]), x["name"], x["provider"]))
    return out


async def _facts_stations() -> dict:
    items = _named_items(await taste._paged(ma_read, "music/radios/library_items"))
    return {"items": items, "count": len(items)}


async def _facts_playlists() -> dict:
    items = _named_items(await taste._paged(ma_read, "music/playlists/library_items"))
    return {"items": items, "count": len(items)}


async def _facts_recent() -> dict:
    """The household's own asks, newest first, as MA orders them: with
    user_initiated_only the answer is what was asked for (a station, an
    album), not every track a station played (M61-step3 criteria, gate 1.8)."""
    got = await ma_read("music/recently_played_items", limit=MUSIC_FACTS_RECENT_LIMIT,
                        user_initiated_only=True)
    items = [{"name": it["name"].strip(), "media_type": str(it.get("media_type") or ""),
              "provider": _provider_label(str(it.get("provider") or ""))}
             for it in got or [] if isinstance(it, dict) and str(it.get("name") or "").strip()]
    return {"items": items, "count": len(items)}


def _taste_facts() -> dict:
    doc = taste.TASTE.load(create=False)
    artists = taste.top_artists(MUSIC_FACTS_TOP_ARTISTS)
    love = sorted(doc.get("love") or [], key=lambda s: (music_resolve.fold(s), s))
    never = sorted(doc.get("never") or [], key=lambda s: (music_resolve.fold(s), s))
    genres = {w: list(m) for w, m in sorted((doc.get("genres") or {}).items())}
    return {"love": love, "never": never, "genres": genres, "artists": artists,
            "count": len(love) + len(never) + len(genres) + len(artists)}


async def _facts_taste() -> dict:
    # The yaml read never writes (create=False); the database is opened
    # read-only (taste.top_artists -> db_readonly). Off the event loop so
    # the route's bound holds it too.
    return await asyncio.to_thread(_taste_facts)


async def _facts_services() -> dict:
    """Each music provider MA has configured and enabled, up when MA has it
    loaded and available. A provider that failed to load is absent from
    `providers` (MA lists only initialized ones), so configured but not
    loaded reads down. config/providers is never asked for values."""
    configs, loaded = await asyncio.gather(
        ma_read("config/providers", provider_type="music", include_values=False),
        ma_read("providers", provider_type="music"))
    available = {p.get("instance_id"): bool(p.get("available")) for p in loaded or []
                 if isinstance(p, dict)}
    names = {p.get("instance_id"): p.get("name") for p in loaded or [] if isinstance(p, dict)}
    items = []
    for c in configs or []:
        if not isinstance(c, dict) or c.get("type", "music") != "music" or not c.get("enabled", True):
            continue
        iid = c.get("instance_id")
        name = names.get(iid) or c.get("name") or c.get("default_name") or c.get("domain") or str(iid)
        items.append({"name": str(name), "up": available.get(iid, False)})
    items.sort(key=lambda x: (music_resolve.fold(x["name"]), x["name"]))
    return {"items": items, "count": len(items)}


_FACTS_READS = {"stations": _facts_stations, "playlists": _facts_playlists, "recent": _facts_recent,
                "taste": _facts_taste, "services": _facts_services}


def _facts_cause(e: BaseException) -> str:
    return (f"{type(e).__name__}: {e}" if str(e) else type(e).__name__)[:200]


@app.get("/music/facts")
async def music_facts():
    """The music agent's facts (M61-step3): stations, playlists, recent
    plays, taste and services, each {"outcome", "count", ...} with its items,
    or {"outcome": "failed", "cause"}. Always 200: a failed block is one
    block's outcome, never the route's."""
    t0 = time.monotonic()
    tasks = {name: asyncio.create_task(_FACTS_READS[name]()) for name in MUSIC_FACTS_BLOCKS}
    await asyncio.wait(tasks.values(), timeout=MUSIC_FACTS_TIMEOUT_S)
    out: dict = {}
    for name, task in tasks.items():
        if not task.done():
            task.cancel()
            out[name] = {"outcome": "failed", "count": 0,
                         "cause": f"no answer within {round(MUSIC_FACTS_TIMEOUT_S * 1000)} ms"}
        elif task.exception() is not None:
            out[name] = {"outcome": "failed", "count": 0, "cause": _facts_cause(task.exception())}
        else:
            block = task.result()
            out[name] = {"outcome": "built" if block["count"] else "empty", **block}
        if out[name]["outcome"] == "failed":
            logger.warning("music facts: %s failed: %s", name, out[name]["cause"])
    pending = [t for t in tasks.values() if t.cancelled() or not t.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    out["ms"] = round((time.monotonic() - t0) * 1000)
    return out


# ── Refreshing the stations and playlists (work item M61-step4) ─────────────
# POST /music/refresh asks Music Assistant to re-read the radio stations and
# playlists the house's provider accounts hold (MA does it on its own every
# 12 hours), waits for it, bounded, and answers what was added. It is the
# only Kronk route that writes to MA's library, and the write is narrow:
# music/sync, sent only by _send_music_sync, for the providers in
# MUSIC_REFRESH_TARGETS by domain, never filesystem_local (a sync of it
# rescans the whole NAS; M61 ruling 6). MA syncs every listed media type for
# every listed provider, skipping a pair the provider does not support
# (LIBRARY_RADIOS, LIBRARY_PLAYLISTS): Pandora supports radios only, YouTube
# Music and Spotify playlists only, so the cross product is the table.
#
# The cap, in this process's memory (tenet 4): one refresh at a time
# (capped_busy) and one per MUSIC_REFRESH_WINDOW_S, counted from the last
# call that sent a sync, or in dry run would have (capped_window). A
# restart clears it; MA's own 12-hour schedule bounds what that costs.
# Once per request is the orchestrator's (tools.Turn). Under MUSIC_DRY_RUN
# every read is made and no music/sync is sent.
MUSIC_REFRESH_TARGETS = {"pandora": "radio", "ytmusic": "playlist", "spotify": "playlist"}
MUSIC_REFRESH_WINDOW_S = 600
MUSIC_REFRESH_WAIT_S = 10.0
MUSIC_REFRESH_POLL_S = 0.25
# Each MA read's reply wait, so the route answers inside the orchestrator's
# tool timeout (tuning tool_timeouts.per_tool.refresh_music_library, 20 s).
MUSIC_REFRESH_READ_TIMEOUT_S = 2.0
_REFRESH_ACTIVE = ("pending", "running")


class _RefreshCap:
    """The refresh cap's state: when the last sync went (monotonic and wall
    clock) and whether a refresh is under way."""
    last_mono: float | None = None
    last_wall: float | None = None
    busy: bool = False


_refresh_cap = _RefreshCap()


def _refresh_window(now_mono: float) -> dict | None:
    """capped_window's answer when the last sync is under the window old, else None."""
    if _refresh_cap.last_mono is None or now_mono - _refresh_cap.last_mono >= MUSIC_REFRESH_WINDOW_S:
        return None
    since = now_mono - _refresh_cap.last_mono
    frees = datetime.fromtimestamp(_refresh_cap.last_wall + MUSIC_REFRESH_WINDOW_S, ZoneInfo(taste.TASTE_TZ))
    return {"outcome": "capped_window", "minutes_since": round(since / 60, 1),
            "frees_in_s": round(MUSIC_REFRESH_WINDOW_S - since),
            "frees_at": frees.strftime("%-I:%M %p"),
            "reason": (f"the last refresh was asked for {round(since / 60, 1)} minutes ago; "
                       f"one refresh per {MUSIC_REFRESH_WINDOW_S // 60} minutes, next at "
                       f"{frees.strftime('%-I:%M %p')}")}


def _refresh_targets(loaded) -> list[dict]:
    """Each loaded, available provider whose domain is in MUSIC_REFRESH_TARGETS,
    with its instance id, name and media type; nothing else, ever."""
    out = []
    for p in loaded or []:
        if not isinstance(p, dict) or not p.get("available"):
            continue
        media_type = MUSIC_REFRESH_TARGETS.get(p.get("domain"))
        iid = p.get("instance_id")
        if media_type and iid:
            out.append({"instance_id": str(iid), "provider": str(p.get("name") or _provider_label(str(iid))),
                        "media_type": media_type})
    out.sort(key=lambda t: (t["media_type"], t["instance_id"]))
    return out


def _sync_task_id(target: dict) -> str:
    """MA's deterministic id for a provider sync (music controller _get_sync_task_id)."""
    return f"music_sync_{target['instance_id']}_{target['media_type']}"


def _sync_args(targets: list[dict]) -> dict:
    return {"media_types": sorted({t["media_type"] for t in targets}),
            "providers": [t["instance_id"] for t in targets]}


async def _send_music_sync(targets: list[dict]) -> list:
    """The one place music/sync is sent: arguments from the table's targets
    only, never a provider outside MUSIC_REFRESH_TARGETS, never None (which
    MA reads as every provider and every media type)."""
    args = _sync_args(targets)
    if not args["providers"] or not set(args["media_types"]) <= set(MUSIC_REFRESH_TARGETS.values()):
        raise MAError(f"refused: music/sync with {args}")
    return await ma_command("music/sync", _timeout=MUSIC_REFRESH_READ_TIMEOUT_S, **args) or []


async def _task_status(task_id: str) -> str | None:
    """A task's status, lowercase; None when MA has no such task (it never ran)."""
    try:
        task = await ma_read("tasks/get", _timeout=MUSIC_REFRESH_READ_TIMEOUT_S, task_id=task_id)
    except MAError as e:
        if "not found" in str(e).lower():
            return None
        raise
    return str((task or {}).get("status") or "unknown").lower()


async def _refresh_lists() -> tuple[dict, dict]:
    stations, playlists = await asyncio.wait_for(
        asyncio.gather(_facts_stations(), _facts_playlists()), timeout=MUSIC_REFRESH_READ_TIMEOUT_S * 2)
    return stations, playlists


def _list_change(before: dict, after: dict) -> dict:
    """Count after, names added and removed, compared folded (as the facts sort)."""
    was = {music_resolve.fold(i["name"]) for i in before["items"]}
    now = {music_resolve.fold(i["name"]) for i in after["items"]}
    return {"count": after["count"],
            "added": [i["name"] for i in after["items"] if music_resolve.fold(i["name"]) not in was],
            "removed": [i["name"] for i in before["items"] if music_resolve.fold(i["name"]) not in now]}


async def _music_refresh() -> dict:
    if _refresh_cap.busy:
        return {"outcome": "capped_busy", "reason": "a refresh is already running"}
    if refused := _refresh_window(time.monotonic()):
        return refused
    _refresh_cap.busy = True
    try:
        targets = _refresh_targets(await ma_read("providers", _timeout=MUSIC_REFRESH_READ_TIMEOUT_S,
                                                 provider_type="music"))
        if not targets:
            return {"outcome": "no_provider", "targets": [],
                    "reason": "no Pandora, YouTube Music or Spotify provider is loaded in Music Assistant"}
        named = [{"provider": t["provider"], "media_type": t["media_type"]} for t in targets]
        status = await asyncio.gather(*(_task_status(_sync_task_id(t)) for t in targets))
        running = [_sync_task_id(t) for t, s in zip(targets, status) if s in _REFRESH_ACTIVE]
        if running:
            return {"outcome": "skipped_running", "targets": named, "running": running,
                    "reason": "Music Assistant is already syncing " + ", ".join(running)}
        before = await _refresh_lists()
        sync = _sync_args(targets)
        _refresh_cap.last_mono, _refresh_cap.last_wall = time.monotonic(), time.time()
        if MUSIC_DRY_RUN:
            logger.info("music refresh: dry run, would send music/sync media_types=%s providers=%s",
                        sync["media_types"], sync["providers"])
            return {"outcome": "dry_run", "targets": named, "sync": sync, "tasks": [],
                    "stations": _list_change(before[0], before[0]),
                    "playlists": _list_change(before[1], before[1])}
        started = await _send_music_sync(targets)
        final = {str(t.get("id")): str(t.get("status") or "unknown").lower()
                 for t in started if isinstance(t, dict) and t.get("id")}
        deadline = time.monotonic() + MUSIC_REFRESH_WAIT_S
        while any(s in _REFRESH_ACTIVE for s in final.values()) and time.monotonic() < deadline:
            await asyncio.sleep(MUSIC_REFRESH_POLL_S)
            active = [i for i, s in final.items() if s in _REFRESH_ACTIVE]
            for i, s in zip(active, await asyncio.gather(*(_task_status(i) for i in active))):
                final[i] = s or "unknown"
        timed_out = any(s in _REFRESH_ACTIVE for s in final.values())
        after = await _refresh_lists()
        return {"outcome": "timeout" if timed_out else "synced", "targets": named, "sync": sync,
                "tasks": [{"id": i, "status": s} for i, s in sorted(final.items())],
                "stations": _list_change(before[0], after[0]),
                "playlists": _list_change(before[1], after[1])}
    except (MAError, asyncio.TimeoutError) as e:
        cause = _facts_cause(e) if str(e) else f"no answer from Music Assistant ({type(e).__name__})"
        return {"outcome": "failed", "cause": cause}
    finally:
        _refresh_cap.busy = False


@app.post("/music/refresh")
async def music_refresh():
    """Refresh MA's stations and playlists from the house's provider accounts
    (M61-step4). Always 200: a refusal or failure is the answer's outcome,
    with `reason` or `cause`."""
    t0 = time.monotonic()
    with telemetry.span("music.refresh") as span:
        out = await _music_refresh()
        out["ms"] = round((time.monotonic() - t0) * 1000)
        span.set(**{"music.refresh.outcome": out["outcome"],
                    "music.refresh.targets": [f"{t['provider']}/{t['media_type']}" for t in out.get("targets", [])],
                    "music.refresh.ms": out["ms"],
                    "music.refresh.stations_added": len((out.get("stations") or {}).get("added", [])),
                    "music.refresh.playlists_added": len((out.get("playlists") or {}).get("added", []))})
    if out["outcome"] not in ("synced", "dry_run"):
        logger.warning("music refresh: %s: %s", out["outcome"],
                       out.get("reason") or out.get("cause") or
                       "tasks still running at the bound: " + ", ".join(
                           t["id"] for t in out.get("tasks", []) if t["status"] in _REFRESH_ACTIVE))
    return out


# ── Playback control ─────────────────────────────────────────────────────────
# action → (HA service, states that prove it worked, spoken word).
# "stop" is deliberately media_pause: pause keeps the queue so "resume"
# works; a real stop on an MA player clears it (operator decision
# 2026-09-10, PLAYBACK_CONTROL_PLAN). Volume has no target state — it is
# verified by the level moving (or already sitting at a bound).
_CONTROL_ACTIONS: dict[str, tuple[str, tuple[str, ...] | None, str]] = {
    "pause":       ("media_pause",      ("paused", "idle", "standby", "off"), "Paused"),
    "stop":        ("media_pause",      ("paused", "idle", "standby", "off"), "Paused"),
    "resume":      ("media_play",       ("playing", "buffering"),             "Resumed"),
    "next":        ("media_next_track", ("playing", "buffering"),             "Skipped"),
    "volume_up":   ("volume_up",        None,                                 "Turned up"),
    "volume_down": ("volume_down",      None,                                 "Turned down"),
}
_NEEDS_PLAYBACK = {"pause", "stop", "next", "volume_up", "volume_down"}


# ── Music Assistant API (for what HA's integration does not expose) ─────────
# MA's HTTP /api collapses every typed error into "Internal server error"
# (verified 2026-10-06); its websocket carries error_code + details, so the
# thumbs path talks to the websocket. Protocol: server greets with its
# info, client sends `auth` with the token, then command messages keyed by
# message_id. MA_TOKEN is a long-lived token (1-year expiry, no renew).
MA_URL   = os.getenv("MA_URL", "http://host.docker.internal:8095")
MA_TOKEN = os.getenv("MA_TOKEN", "")
# Operator-only alerts (failures the household shouldn't hear about), as
# "<domain>/<service>" — same default target as scripts/lib/notify.sh.
HA_NOTIFY_SERVICE = os.getenv("HA_NOTIFY_SERVICE", "notify/mobile_app_drew_pixel_11_pro")
# A like on a track not yet in MA's library awaits a full metadata scan
# before MA stores it or tells Pandora: measured 24.6–31.1 s on 2.11.0b5
# (INVESTIGATION_2026-10-16_ma_like_latency.md). Background likes wait this long.
MA_LIKE_TIMEOUT_S = float(os.getenv("MA_LIKE_TIMEOUT_S", "180"))


class MAError(Exception):
    """A Music Assistant command failed; str(e) is MA's own `details`."""


async def ma_command(command: str, _timeout: float = 20, **args) -> object:
    """Run one MA API command over its websocket and return the result.

    `_timeout` bounds the wait for MA's reply (not the connect/auth steps).
    """
    if not MA_TOKEN:
        raise MAError("MA_TOKEN not configured")
    with telemetry.span("ma.command", **{"ma.command": command}):
        return await _ma_command(command, _timeout, args)


# Music Assistant commands that only read (sprint M11). The resolver's search,
# library listings, station lookup and the queue read go through ma_read: a
# command outside this set is refused before anything is sent.
MA_READ_COMMANDS = frozenset({
    "music/search", "music/item_by_name",
    "music/radios/library_items", "music/playlists/library_items",
    "music/albums/library_items", "music/artists/library_items", "music/tracks/library_items",
    # One player's queue, for the station it was started from (work item M60).
    "player_queues/get",
    # The music agent's facts (work item M61-step3, GET /music/facts): the
    # household's recent asks (LIBRARY_READ), the loaded providers
    # (PROVIDERS_READ) and the configured ones (CONFIG_PROVIDERS_READ;
    # always asked with include_values false).
    "music/recently_played_items", "providers", "config/providers",
    # A sync task's status, for POST /music/refresh (work item M61-step4;
    # SYSTEM_READ). tasks/run, tasks/cancel and every other tasks/* write
    # stay out; music/sync is sent only by _send_music_sync.
    "tasks/get",
})


async def ma_read(command: str, _timeout: float = 20, **args) -> object:
    """ma_command for a read-only command; any other command raises MAError."""
    if command not in MA_READ_COMMANDS:
        raise MAError(f"refused: {command} is not a read command")
    if command == "config/providers" and args.get("include_values"):
        # Provider config values hold logins and tokens (M61-step3).
        raise MAError("refused: config/providers is read without values")
    return await ma_command(command, _timeout=_timeout, **args)


async def _ma_command(command: str, _timeout: float, args: dict) -> object:
    url = MA_URL.replace("http://", "ws://", 1).replace("https://", "wss://", 1).rstrip("/") + "/ws"
    try:
        async with websockets.connect(url, open_timeout=5, max_size=None) as ws:
            await asyncio.wait_for(ws.recv(), timeout=5)                  # server info greeting
            async def call(mid: str, cmd: str, a: dict) -> object:
                await ws.send(json.dumps({"message_id": mid, "command": cmd, "args": a}))
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=read_timeout))
                    if msg.get("message_id") != mid:
                        continue                                         # an event, not our reply
                    if "error_code" in msg:
                        raise MAError(str(msg.get("details") or msg["error_code"]))
                    return msg.get("result")
            read_timeout = 20
            await call("auth", "auth", {"token": MA_TOKEN})
            read_timeout = _timeout
            return await call(f"k-{command}", command, args)
    except MAError:
        raise
    except (OSError, asyncio.TimeoutError, websockets.exceptions.WebSocketException) as e:
        raise MAError(f"Music Assistant is unreachable ({type(e).__name__}).") from e


# Item id prefix of a Pandora station offered from the catalogue but not
# created yet (MA's Pandora provider, kronk.8+: PANDORA_CREATE_STATION_PLAN).
PANDORA_SEED_PREFIX = "seed:"
MA_STATION_LOOKUP_TIMEOUT_S = 10


async def _pandora_station(query: str) -> dict | None:
    """The Pandora station MA names exactly for a radio request, or None.

    Asks MA's own name resolution — the call HA's play_media makes. MA
    answers a library item whose name equals the query, else its first
    global search hit; only an answer whose name equals the query under the
    radio rule (music_resolve.radio_key: "Nujabes" is "Nujabes Radio") is
    kept (work item M61-step2: the search hit was a fuzzy play with no
    score). A `seed:` item is a station the account does not have: the
    provider creates it on the first play, and that play cannot start
    unless the create succeeded, so a verified play of it is a created
    station. None (an MA failure, no item, not Pandora, not exact) leaves
    the request to the resolver. Returns {"name", "uri", "created"}.
    """
    with telemetry.span("music.pandora_station") as sp:
        try:
            item = await ma_read("music/item_by_name", _timeout=MA_STATION_LOOKUP_TIMEOUT_S,
                                    name=query, media_type="radio")
        except MAError as e:
            logger.warning("station lookup for %r failed: %s", telemetry.text(query, 120), e)
            sp.set(outcome="ma_error")
            return None
        if not isinstance(item, dict) or not item.get("uri"):
            sp.set(outcome="no_item")
            return None
        domains = {item.get("provider")} | {m.get("provider_domain") for m in item.get("provider_mappings") or []}
        if "pandora" not in domains:
            sp.set(outcome="not_pandora")
            return None
        if music_resolve.radio_key(item.get("name")) != music_resolve.radio_key(query):
            logger.info("station lookup for %r answered %r: not exact, left to the resolver",
                        telemetry.text(query, 120), telemetry.text(item.get("name"), 120))
            sp.set(outcome="not_exact")
            return None
        created = str(item.get("item_id", "")).startswith(PANDORA_SEED_PREFIX)
        sp.set(outcome="created" if created else "owned")
        return {
            "name": item.get("name") or query,
            "uri": item["uri"],
            "created": created,
        }


class MusicControlRequest(BaseModel):
    action: str
    player: str | None = None         # spoken speaker OR room, as the user said it
    origin_area: str | None = None
    origin_device: str | None = None


@app.post("/music/control")
async def control_music(req: MusicControlRequest):
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    action = (req.action or "").strip().lower().replace(" ", "_")
    if action not in _CONTROL_ACTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"I can't '{req.action}'. I can pause, resume, stop, skip, or change the volume.",
        )
    service, expect_states, word = _CONTROL_ACTIONS[action]

    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10) as client:
        players, origin_key, ha_areas = await _fetch_players(client, headers, req.origin_device)
        targets, label = resolve_players(req.player, req.origin_area, players,
                                         MUSIC_DEFAULT_PLAYER, origin_key=origin_key, ha_areas=ha_areas)
        live = [t for t in targets if t["state"] != "unavailable"]
        if not live:
            raise HTTPException(status_code=503, detail=_unavailable_sentence(targets, label, "."))
        active = [t for t in live if t["state"] in ("playing", "buffering", "paused")]
        if action in _NEEDS_PLAYBACK and not any(t["state"] in ("playing", "buffering") for t in live):
            if action in ("pause", "stop"):
                # Idempotent: pausing a paused/idle speaker is a no-op, not a
                # failure (2026-09-14: a "pause" four seconds after a "stop"
                # was answered "I couldn't do that").
                return {"status": "noop", "player": label,
                        "detail": f"{label[0].upper()}{label[1:]} is already paused."}
            raise HTTPException(status_code=409, detail=f"Nothing is playing on {label}.")
        # No precondition for resume: MA reports an ESPHome/Sendspin player as
        # `idle` (not `paused`) after a pause while keeping its queue, and
        # media_play resumes that queue. The verify poll below is the guard —
        # if nothing resumes, the answer is an honest failure, not a claim.
        entities = [t["entity_id"] for t in (active or live)]
        if MUSIC_DRY_RUN:
            return _dry_run_result(action, label, entities,
                                   f"Dry run: would {action.replace('_', ' ')} on {label}. Nothing was sent.")

        async def _state(entity: str) -> dict:
            return (await client.get(f"{HA_URL}/api/states/{entity}", headers=headers)).json()

        before_vol = None
        if expect_states is None:
            levels = [(await _state(e)).get("attributes", {}).get("volume_level") for e in entities]
            levels = [v for v in levels if isinstance(v, (int, float))]
            before_vol = max(levels) if levels else None

        try:
            await ha_call_service("media_player", service, {}, target={"entity_id": entities})
        except HAServiceError as e:
            raise HTTPException(status_code=502, detail=str(e))

        # Verify the effect, not the status code (tenet 6).
        deadline = asyncio.get_event_loop().time() + _verify_timeout_s()
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(1)
            states = [await _state(e) for e in entities]
            if expect_states is not None:
                hit = next((s for s in states if s.get("state") in expect_states), None)
                if hit:
                    attrs = hit.get("attributes", {})
                    return {"status": action, "player": label, "detail": f"{word} on {label}.",
                            "artist": attrs.get("media_artist"), "title": attrs.get("media_title")}
            else:
                levels = [s.get("attributes", {}).get("volume_level") for s in states]
                levels = [v for v in levels if isinstance(v, (int, float))]
                after = max(levels) if levels else None
                if before_vol is None or after is None:
                    return {"status": action, "player": label, "detail": f"{word} on {label}."}
                moved = (after > before_vol) if action == "volume_up" else (after < before_vol)
                at_bound = (before_vol >= 0.999) if action == "volume_up" else (before_vol <= 0.001)
                if moved or at_bound:
                    pct = int(round(after * 100))
                    return {"status": action, "player": label,
                            "detail": f"{word} to {pct} percent on {label}." if moved
                            else f"{label} is already at {'full' if action == 'volume_up' else 'zero'} volume."}

    raise HTTPException(
        status_code=502,
        detail=f"Home Assistant accepted the request but {label} did not {action.replace('_', ' ')} "
               f"within {_verify_timeout_s()}s.",
    )


# ── Now playing ───────────────────────────────────────────────────────────────
# MA player entities carry title/artist/album and a content id whose scheme
# names the provider ("ytmusic--<id>://track/…", "pandora://radio/…",
# "library://radio/15"). The speaker is resolved exactly as for play.
_SOURCE_NAMES = {
    "ytmusic": "YouTube Music", "pandora": "Pandora", "spotify": "Spotify",
    "library": "your library", "filesystem_local": "the NAS", "filesystem_smb": "the NAS",
    "radiobrowser": "internet radio", "tunein": "TuneIn", "apple_music": "Apple Music",
}


class NowPlayingRequest(BaseModel):
    player: str | None = None
    origin_area: str | None = None
    origin_device: str | None = None


class MusicRateRequest(BaseModel):
    thumb: str                        # up | down
    player: str | None = None
    origin_area: str | None = None
    origin_device: str | None = None


_PANDORA_TRACK = "pandora://track/"
_BACKGROUND_TASKS: set[asyncio.Task] = set()   # strong refs until done (asyncio holds weak ones)


async def notify_operator(title: str, message: str, tag: str) -> None:
    """Push an alert to the operator's phone; a failure to notify is only logged."""
    domain, _, service = HA_NOTIFY_SERVICE.partition("/")
    try:
        await ha_call_service(domain, service, {"title": title, "message": message, "data": {"tag": tag}})
    except HAServiceError as e:
        logger.error("operator notification failed (%s): %s — was: %s: %s", HA_NOTIFY_SERVICE, e, title, message)


async def like_in_background(uri: str, what: str) -> None:
    """Send a like to MA and wait it out; tell the operator if it fails.

    The voice reply has already gone out. A like can block for half a minute
    in MA's metadata scan, so the household never waits on it; the operator
    gets a push with MA's own error text when it fails.
    """
    try:
        await ma_command("music/favorites/set_item", _timeout=MA_LIKE_TIMEOUT_S, item=uri, favorite=True)
        logger.info("thumbs up landed: %s (%s)", what, uri)
    except Exception as e:                                       # every failure must reach the operator
        detail = str(e) or type(e).__name__
        logger.error("thumbs up failed: %s (%s): %s", what, uri, detail)
        await notify_operator("Kronk: thumbs up failed", f"{what} ({uri}): {detail}", tag="kronk-music-rate")


def _spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


@app.post("/music/rate")
async def rate_music(req: MusicRateRequest):
    """Thumb the track playing on a Pandora station; thumbs down also skips.

    The rating is MA's own like/dislike (`music/favorites/set_item`) on the
    URI HA exposes as `media_content_id = pandora://track/<id>`; the Pandora
    provider forwards it to Pandora as thumbs up/down (`set_favorite`).
    Anything else playing is refused by name. Thumbs down then calls
    media_next_track and waits for the title to change (tenet 6).

    Thumbs up is fire-and-forget (operator, 2026-10-16): a like on a track
    new to MA's library blocks for ~25–30 s in MA's metadata scan, so the
    reply goes out at once and `like_in_background` pushes a phone alert to
    the operator if it fails. Thumbs down is fast and awaited; MA forwards
    the dislike to Pandora in its own background task, so a Pandora failure
    there only reaches MA's log.
    """
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    thumb = (req.thumb or "").strip().lower()
    if thumb not in ("up", "down"):
        raise HTTPException(status_code=400, detail="I can rate a track thumbs up or thumbs down.")

    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10) as client:
        players, origin_key, ha_areas = await _fetch_players(client, headers, req.origin_device)
        targets, label = resolve_players(req.player, req.origin_area, players,
                                         MUSIC_DEFAULT_PLAYER, origin_key=origin_key, ha_areas=ha_areas)

        async def _state(entity: str) -> dict:
            return (await client.get(f"{HA_URL}/api/states/{entity}", headers=headers)).json()

        playing = None
        for t in targets:
            st = await _state(t["entity_id"])
            if st.get("state") in ("playing", "buffering"):
                playing = (t["entity_id"], st); break
        if playing is None:
            raise HTTPException(status_code=409, detail=f"Nothing is playing on {label}.")
        entity, st = playing
        attrs = st.get("attributes", {}) or {}
        content = attrs.get("media_content_id") or ""
        if not content.startswith(_PANDORA_TRACK):
            raise HTTPException(
                status_code=409,
                detail=f"That's not a Pandora station — I can only rate Pandora tracks.",
            )
        song = attrs.get("media_title") or "that track"
        artist = attrs.get("media_artist")
        what = f"{song} by {artist}" if artist else song
        if thumb == "up":
            if MUSIC_DRY_RUN:
                return _dry_run_result(f"thumb_{thumb}", label, [entity],
                                       f"Dry run: would rate {what} thumbs {thumb}. Nothing was sent.",
                                       song=song, artist=artist)
            _taste_feedback(artist, FEEDBACK_THUMB, "thumb_up")
            _spawn(like_in_background(content, what))
            return {"status": "up", "player": label, "song": song, "artist": artist, "confirmed": False,
                    "detail": f"Thumbs up for {what}."}
        try:
            out = await thumb_down_and_skip(entity, st, content)
        except MAError as e:
            raise HTTPException(status_code=502, detail=str(e))
        if out["dry_run"]:
            return _dry_run_result(f"thumb_{thumb}", label, [entity],
                                   f"Dry run: would rate {what} thumbs {thumb}. Nothing was sent.",
                                   song=song, artist=artist)
        skipped = out["next"] if out["skipped"] else None
        # Spoken line stays short on purpose: the next song is already playing
        # under it (operator, 2026-10-06: the full sentence ate ten seconds of
        # the next track). The details ride in the JSON for the trace/UI.
        detail = "Thumbs down." if skipped else "Thumbs down, but the skip didn't take."
        return {"status": "down", "player": label, "song": song, "artist": artist,
                "skipped": bool(skipped), "detail": detail,
                "next": {"song": skipped.get("media_title"), "artist": skipped.get("media_artist")} if skipped else None}


async def thumb_down_and_skip(entity: str, state: dict, uri: str, thumb: bool = True) -> dict:
    """The one gate for a thumbs down and a skip (M58-step2 criteria R3):
    rate_music's thumbs down and the AI-artist guard's live executor both
    call it. MUSIC_DRY_RUN returns first, before any call.

    thumb=True: taste feedback for HA's media_artist, MA's dislike
    (`music/favorites/set_item`, favorite False) on `uri`, then the skip.
    A refused dislike raises MAError and nothing is skipped. thumb=False:
    no MA call and no taste feedback, only the skip. Either way the skip is
    verified by the title changing within music.yaml verify.timeout_s
    (tenet 6); a skip that does not take is reported, never retried.

    Returns {"dry_run": True} or {"dry_run": False, "skipped": bool,
    "next": HA attributes after the skip or None, "skip_error": str|None}."""
    if MUSIC_DRY_RUN:
        return {"dry_run": True, "skipped": False, "next": None, "skip_error": None}
    attrs = state.get("attributes", {}) or {}
    if thumb:
        _taste_feedback(attrs.get("media_artist"), -FEEDBACK_THUMB, "thumb_down")
        await ma_command("music/favorites/set_item", item=uri, favorite=False)

    # The skip, and its check (a Pandora station skip is a real queue
    # advance on MA 2.11; the title must change).
    before = attrs.get("media_title")
    skipped, error = None, None
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    try:
        await ha_call_service("media_player", "media_next_track", {}, target={"entity_id": [entity]})
        async with httpx.AsyncClient(timeout=10) as client:
            deadline = asyncio.get_event_loop().time() + _verify_timeout_s()
            while asyncio.get_event_loop().time() < deadline:
                await asyncio.sleep(1)
                now = (await _get_state(client, headers, entity)).get("attributes", {}) or {}
                if now.get("media_title") and now.get("media_title") != before:
                    skipped = now; break
    except HAServiceError as e:
        error = str(e)
        logger.warning("thumbs down recorded but skip failed on %s: %s", entity, e)
    if skipped is None and error is None:
        error = f"the title did not change within {_verify_timeout_s()}s"
    return {"dry_run": False, "skipped": skipped is not None, "next": skipped, "skip_error": error}


# What a speaker plays, from Music Assistant's queue (work item M60). A player
# is listed by GET /music/playing only when HA reports it playing, paused or
# buffering from Music Assistant's queue: `source` is MA's queue and it has an
# `active_queue`. A TV app on a Shield's MA entity (source "disney+",
# "youtube", no active_queue) is left out, read from the state, never from a
# list of names (M60 review B1).
MA_QUEUE_SOURCE = "Music Assistant Queue"
LISTED_STATES = ("playing", "paused", "buffering")
NOTHING_PLAYING = "Nothing is playing on any speaker."
# The station read's budget: connect, auth and player_queues/get together.
# Measured 2 to 4 ms from a long-lived process, 38 ms for the first connect
# in a fresh one (M60 build). The orchestrator reads /music/playing within
# 1 s, so a slow Music Assistant costs the station, never the line.
MA_STATION_READ_TIMEOUT_S = 0.3


def playing_listed(state: dict) -> bool:
    """HA state of a player playing, paused or buffering from MA's queue."""
    attrs = state.get("attributes", {}) or {}
    return (state.get("state") in LISTED_STATES and attrs.get("source") == MA_QUEUE_SOURCE
            and bool(attrs.get("active_queue")))


def queue_station_name(queue: object) -> str | None:
    """The station a Music Assistant queue was started from: its `sources`
    is exactly one item whose media_type is radio. An album source is never
    named: don't-stop-the-music refills a queue with other tracks, so the
    album it started from is not what plays (M60 review Q1)."""
    sources = queue.get("sources") if isinstance(queue, dict) else None
    if not isinstance(sources, list) or len(sources) != 1 or not isinstance(sources[0], dict):
        return None
    src = sources[0]
    name = src.get("name")
    return name.strip() if src.get("media_type") == "radio" and isinstance(name, str) and name.strip() else None


async def queue_station(queue_id: str | None) -> tuple[str | None, str]:
    """(station name or None, how the read went: named | none | failed |
    timeout | no_queue) for one MA queue, within MA_STATION_READ_TIMEOUT_S.
    Never raises; a failed or slow read is a warning and no station."""
    if not queue_id:
        return None, "no_queue"
    with telemetry.span("music.queue_station", **{"music.queue": queue_id}) as sp:
        try:
            queue = await asyncio.wait_for(ma_read("player_queues/get", queue_id=queue_id),
                                           timeout=MA_STATION_READ_TIMEOUT_S)
        except asyncio.TimeoutError:
            logger.warning("station read for queue %s passed %d ms; described without the station",
                           queue_id, int(MA_STATION_READ_TIMEOUT_S * 1000))
            sp.set(**{"music.station_read": "timeout"})
            return None, "timeout"
        except Exception as e:
            logger.warning("station read for queue %s failed; described without the station: %s",
                           queue_id, f"{type(e).__name__}: {e}"[:200])
            sp.set(**{"music.station_read": "failed"})
            return None, "failed"
        station = queue_station_name(queue)
        read = "named" if station else "none"
        sp.set(**{"music.station_read": read, "music.station": telemetry.text(station, 200)})
        return station, read


def describe_playing(state: dict, label: str, station: str | None = None) -> str:
    """One spoken sentence from an HA media_player state. `station`: the
    station the player's MA queue was started from (queue_station), named in
    place of the album; a content id under /radio/ keeps its own sentence."""
    attrs = state.get("attributes", {}) or {}
    st = state.get("state")
    if st not in ("playing", "paused", "buffering"):
        return f"Nothing is playing on {label}."
    title = attrs.get("media_title")
    artist = attrs.get("media_artist")
    album = attrs.get("media_album_name")
    content = attrs.get("media_content_id") or ""
    scheme = content.split("://", 1)[0].split("--", 1)[0].lower() if "://" in content else ""
    source = _SOURCE_NAMES.get(scheme)
    if not title:
        return f"Something is playing on {label}, but the speaker didn't say what."
    what = f"{title} by {artist}" if artist else title
    lead = "Paused" if st == "paused" else "Playing"
    # A station: MA puts the station name in media_album_name and the
    # content id under .../radio/... (media_content_type still says "music").
    # "library://radio/N" hides which provider backs it, so no source then.
    is_radio = "://radio/" in content or "/radio/" in content
    if is_radio:
        where = f"on the {album} station" if album else "on a radio station"
        tail = f", from {source}" if source and scheme != "library" else ""
        return f"{lead}: {what}, {where}, on {label}{tail}."
    if station:
        # A track on a station (Pandora): the station, never "from the album".
        tail = f", from {source}" if source else ""
        return f"{lead}: {what}, on {station}, on {label}{tail}."
    if album and album != title:
        what += f", from the album {album}"
    tail = f", from {source}" if source else ""
    return f"{lead}: {what} on {label}{tail}."


@app.post("/music/now_playing")
async def now_playing(req: NowPlayingRequest):
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=10) as client:
        players, origin_key, ha_areas = await _fetch_players(client, headers, req.origin_device)
        targets, label = resolve_players(req.player, req.origin_area, players,
                                         MUSIC_DEFAULT_PLAYER, origin_key=origin_key, ha_areas=ha_areas)
        live = [t for t in targets if t["state"] != "unavailable"]
        if not live:
            raise HTTPException(status_code=503, detail=f"{label} is unavailable.")
        # prefer whichever target is actually playing
        live.sort(key=lambda t: 0 if t["state"] in ("playing", "buffering") else 1)
        resp = await client.get(f"{HA_URL}/api/states/{live[0]['entity_id']}", headers=headers)
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"Home Assistant could not read {label} (HTTP {resp.status_code}).")
        state = resp.json()
    attrs = state.get("attributes", {}) or {}
    # The span records whether a station was named (M60, criterion 7); the
    # station read hangs under it.
    with telemetry.span("music.now_playing") as sp:
        station, read = (await queue_station(attrs.get("active_queue")) if playing_listed(state)
                         else (None, "not_listed"))
        sp.set(**{"music.station_named": station is not None, "music.station_read": read})
    return {
        "detail": describe_playing(state, label, station),
        "player": label, "state": state.get("state"),
        "title": attrs.get("media_title"), "artist": attrs.get("media_artist"),
        "album": attrs.get("media_album_name"), "content_id": attrs.get("media_content_id"),
        "station": station,
    }


@app.get("/music/playing")
async def music_playing():
    """What every speaker plays, for the coordinator's and home's time
    message (work item M60): one HA template read (M56's _fetch_players,
    the same names and rooms), HA's state of each player the template has
    playing, paused or buffering, and Music Assistant only for the station
    of a player listed (playing_listed). Each player's sentence is
    describe_playing's with the label _label([p], area), as now_playing
    gives it. Nothing listed: `line` is NOTHING_PLAYING and MA is not
    called. Stated limits: two players in one room share a label, and a
    sync group would list one track per member (none today)."""
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=5) as client:
        players, _, _ = await _fetch_players(client, headers)
        maybe = [p for p in players if p["state"] in LISTED_STATES]
        states = await asyncio.gather(*(_get_state(client, headers, p["entity_id"]) for p in maybe))
    listed = [(p, s) for p, s in zip(maybe, states) if isinstance(s, dict) and playing_listed(s)]
    with telemetry.span("music.playing") as sp:
        stations = await asyncio.gather(*(queue_station(s["attributes"]["active_queue"]) for _, s in listed))
        sp.set(**{"music.playing_count": len(listed),
                  "music.stations_named": sum(st is not None for st, _ in stations)})
    out = []
    for (p, s), (station, read) in zip(listed, stations):
        label = _label([p], p["area"])
        out.append({"label": label, "name": p["name"], "entity_id": p["entity_id"],
                    "state": s.get("state"), "station": station, "station_read": read,
                    "detail": describe_playing(s, label, station)})
    out.sort(key=lambda o: (o["label"].casefold(), o["entity_id"]))
    return {"players": out, "line": " ".join(o["detail"] for o in out) or NOTHING_PLAYING}


# ── config/ (sprint M21 step 1) ──────────────────────────────────────────────
# Host and compose network only: the port is bound to 127.0.0.1 and nginx
# proxies nothing but /api/solar/ to this service.

# ── AI-artist review (work item M58; docs/features/ai-artist-review.md) ────────
# The store and the facts behind the orchestrator's nightly review and the
# /ai-artists page. Every route here reads HA's history, MusicBrainz or
# SearXNG, or writes ai_artists.db; none sends anything to Music Assistant
# or a player. Reached from the orchestrator over the compose network; nginx
# proxies none of them.

def _loved() -> list[str]:
    return list(taste.TASTE.load(create=False).get("love") or [])


def _ai_con():
    try:
        return ai_artists.db()
    except (OSError, sqlite3.Error) as e:
        raise HTTPException(status_code=500, detail=f"The AI-artist store is unavailable: {e}")


@app.get("/ai_artists")
async def ai_artists_page_data():
    con = _ai_con()
    try:
        return {**ai_artists.page_data(con, _loved()), "guard": _guard_page(con)}
    finally:
        con.close()


# ── the guard (work item M58-step2; ai_guard.py) ─────────────────────────────
# Off until the page's toggle turns it on. The executor is chosen once, at
# startup: the live one, which sends through thumb_down_and_skip, only when
# SETTINGS_INSTANCE is the literal "production" (compose sets it on the
# production tool_service only) and MUSIC_DRY_RUN is off. Every other
# instance holds ai_guard.LogOnly, which can send nothing. The loop runs
# only while the switch reads on (tenet 13: an off guard observes nothing).

_GUARD_EXECUTOR = None
_GUARD_TASK: asyncio.Task | None = None


def guard_executor():
    """The executor, chosen on first use (at startup) and kept."""
    global _GUARD_EXECUTOR
    if _GUARD_EXECUTOR is None:
        _GUARD_EXECUTOR = ai_guard.choose_executor(os.getenv("SETTINGS_INSTANCE"), MUSIC_DRY_RUN,
                                                   lambda: thumb_down_and_skip)
        m = ai_guard.mode(_GUARD_EXECUTOR)
        logger.info("ai guard: executor %s", "live" if m["live"] else f"log only ({m['why']})")
    return _GUARD_EXECUTOR


async def _guard_read_states(entities: list[str]) -> list[dict]:
    """One HA template call: each listed player's state (ai_guard.states_template)."""
    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=5) as client:
        resp = await client.post(f"{HA_URL}/api/template", headers=headers,
                                 json={"template": ai_guard.states_template(entities)})
    if resp.status_code >= 400:
        raise RuntimeError(f"Home Assistant answered the guard's template with HTTP {resp.status_code}")
    return ai_guard.parse_states(resp.text)


async def _guard_read_queue(queue_id: str) -> object:
    return await ma_read("player_queues/get", queue_id=queue_id)


def _guard() -> "ai_guard.Guard":
    return ai_guard.Guard(guard_executor(), read_states=_guard_read_states, read_queue=_guard_read_queue)


def guard_running() -> bool:
    return _GUARD_TASK is not None and not _GUARD_TASK.done()


def guard_start() -> None:
    global _GUARD_TASK
    if not guard_running():
        _GUARD_TASK = asyncio.create_task(_guard().run())


def guard_stop() -> None:
    global _GUARD_TASK
    if _GUARD_TASK is not None:
        _GUARD_TASK.cancel()
    _GUARD_TASK = None


def guard_startup() -> None:
    """At startup: choose the executor; start the loop only when the switch
    reads on. Reads the store read-only and creates nothing."""
    guard_executor()
    if ai_artists.guard_on_readonly():
        guard_start()


def _guard_page(con) -> dict:
    return ai_guard.page_state(con, guard_executor(), list(config_loader.current().music.guard.players),
                               guard_running(), time.time())


class GuardToggle(BaseModel):
    on: bool


@app.post("/ai_artists/guard")
async def ai_artists_guard(req: GuardToggle):
    """The page's toggle, the only writer of the guard's switch: writes it,
    then starts or stops the loop."""
    con = _ai_con()
    try:
        ai_artists.set_guard_on(con, req.on, time.time())
        if req.on:
            guard_start()
        else:
            guard_stop()
        logger.info("ai guard: switched %s from the page", "on" if req.on else "off")
        return _guard_page(con)
    finally:
        con.close()


class AiArtistDecision(BaseModel):
    key: str = Field(..., min_length=1, max_length=300)


@app.post("/ai_artists/decide/{action}")
async def ai_artists_decide(action: str, req: AiArtistDecision):
    """Block, Dismiss or Unblock on the page: writes the store, nothing else."""
    if action not in ("block", "dismiss", "unblock"):
        raise HTTPException(status_code=404, detail=f"No action {action!r}: block, dismiss or unblock.")
    con = _ai_con()
    try:
        return ai_artists.decide(con, req.key, action, time.time())
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    finally:
        con.close()


@app.post("/ai_artists/run/start")
async def ai_artists_run_start():
    con = _ai_con()
    try:
        return {"id": ai_artists.run_start(con, time.time())}
    finally:
        con.close()


class AiRunUpdate(BaseModel):
    stats: dict
    status: str | None = None
    finished: bool = False


@app.post("/ai_artists/run/{run_id}")
async def ai_artists_run_update(run_id: int, req: AiRunUpdate):
    con = _ai_con()
    try:
        ai_artists.run_update(con, run_id, req.stats, req.status,
                              time.time() if req.finished else None)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        con.close()
    return {"ok": True}


class AiCandidates(BaseModel):
    run_id: int


@app.post("/ai_artists/candidates")
async def ai_artists_candidates(req: AiCandidates):
    """The night's artists from HA's history (review B4's call and row
    filter), queued unless skipped (scope 1), and the queue to review."""
    if not HA_TOKEN:
        raise HTTPException(status_code=500, detail="HA_TOKEN not configured")
    now = time.time()
    con = _ai_con()
    try:
        start, end, first = ai_artists.history_window(con, now)
        headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=30) as client:
            players, _, _ = await _fetch_players(client, headers)
            try:
                history = await ai_artists.read_history(client, HA_URL, headers,
                                                        [p["entity_id"] for p in players], start, end)
            except RuntimeError as e:
                raise HTTPException(status_code=502, detail=str(e))
        names = ai_artists.played_artists(history)
        loved = _loved()
        counts = ai_artists.enqueue(con, names, now, loved)
        ai_artists.run_update(con, req.run_id, {}, history=(start, end))
        queue = ai_artists.queue_list(con, now, loved)
    finally:
        con.close()
    return {"read": len(names), "first_run": first, "history_start": start, "history_end": end,
            **counts, "queue": queue}


class AiParts(BaseModel):
    parts: list[str]


@app.post("/ai_artists/parts")
async def ai_artists_parts(req: AiParts):
    con = _ai_con()
    try:
        return {"queue": ai_artists.queue_parts(con, req.parts, time.time(), _loved())}
    finally:
        con.close()


@app.get("/ai_artists/facts")
async def ai_artists_facts(name: str = Query(..., min_length=1, max_length=300), search: bool = True):
    """One artist's fact sheet (scope 2): MusicBrainz and one SearXNG query.
    A failed source is named in the answer (mb_error, web_error)."""
    return await ai_artists.gather_facts(name, search=search)


@app.get("/ai_artists/musicbrainz")
async def ai_artists_musicbrainz(name: str | None = Query(None, max_length=300),
                                 mbid: str | None = Query(None, max_length=40)):
    """The artist_check agent's MusicBrainz lookup, on the shared limiter."""
    try:
        return {"text": await ai_artists.lookup_text(ai_artists.MB, name=name, mbid=mbid)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ai_artists.MBError as e:
        raise HTTPException(status_code=502, detail=str(e))


class AiVerdict(BaseModel):
    name: str = Field(..., min_length=1, max_length=300)
    verdict: str
    reasons: list[str] = []
    sources: list[str] = []
    facts: dict = {}
    signal: list[str] = []
    review_days: float = Field(..., gt=0, le=3650)


@app.post("/ai_artists/verdict")
async def ai_artists_verdict(req: AiVerdict):
    con = _ai_con()
    try:
        key = ai_artists.write_verdict(con, req.name, req.verdict, req.reasons, req.sources, req.facts,
                                       req.signal, req.review_days, time.time())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        con.close()
    return {"key": key}


class AiAttempt(BaseModel):
    name: str = Field(..., min_length=1, max_length=300)
    outcome: str = Field(..., min_length=1, max_length=300)


@app.post("/ai_artists/attempt")
async def ai_artists_attempt(req: AiAttempt):
    con = _ai_con()
    try:
        attempts = ai_artists.note_attempt(con, req.name, req.outcome, time.time())
    finally:
        con.close()
    return {"ok": True, "attempts": attempts}


@app.post("/config/reload")
async def config_reload():
    """Re-read config/. 200 with what changed, or 422 with the errors (file
    and line) and the last good values still in effect."""
    # render_reload / render_status: if the answer cannot be encoded, a JSON
    # answer that says so, never a bare 500 (fix round 2).
    result = config_loader.config_files.render_reload(config_loader.reload())
    return JSONResponse(result, status_code=200 if result["ok"] else 422)


@app.get("/config/status")
async def config_status():
    return config_loader.config_files.render_status(config_loader.status(), "tool_service")


# ── /settings support (sprint M21 step 2): read only, plus a validator ───────
# Called by the orchestrator over the compose network. Nothing here writes:
# the orchestrator writes the live directory and calls /config/reload.

@app.get("/config/effective")
async def config_effective():
    """music.yaml's keys, values in effect and their source; the env
    allow-list; the model-facing text in code."""
    out = settings_info.effective()
    out["env"] = settings_info.env_table()
    out["code_text"] = settings_info.code_text()
    out["dry_run"] = MUSIC_DRY_RUN
    return config_loader.config_files.renderable(out, lambda sentence: {"error": sentence})


class _Candidate(BaseModel):
    name: str
    text: str


@app.post("/config/validate")
async def config_validate(c: _Candidate):
    """Would this music.yaml load? The loader's schema, nothing written."""
    result = settings_info.validate(c.name, c.text)
    return JSONResponse(result, status_code=200 if result["ok"] else 422)


class _CorpusRequest(BaseModel):
    candidate_yaml: str | None = None        # a candidate music.yaml; None: the policy in effect
    baseline_said: dict[str, str] = {}       # row id -> sentence, under the values in effect
    candidate_said: dict[str, str] = {}      # row id -> sentence, under the candidate (lead-in edits)


@app.post("/config/corpus")
async def config_corpus(c: _CorpusRequest):
    """The voice corpus's resolver layer (offline, in a child process: no
    network, nothing plays) under the music policy in effect and under a
    candidate, for /settings (sprint M21 step 2, criterion 12; the resolver
    layer since M61, corpus_check.py)."""
    if c.candidate_yaml is not None:
        check = settings_info.validate(config_loader.MUSIC_FILE, c.candidate_yaml)
        if not check["ok"]:
            return JSONResponse({"error": "the candidate does not validate", **check}, status_code=422)
    result = await settings_info.corpus_run(c.candidate_yaml, c.baseline_said, c.candidate_said)
    return JSONResponse(result, status_code=503 if "error" in result else 200)


@app.get("/health")
async def health():
    return {"status": "ok", "music_dry_run": MUSIC_DRY_RUN}
