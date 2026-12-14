"""Specialist-agent registry + per-agent tool-calling loop.

The `AGENTS` dict is the single source of truth: the router prompt, the
valid-route set, and the /api/agents roster are all derived from it.
"""
import asyncio
import json
import logging
import os
import re
import time
from contextlib import aclosing
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

import config_loader
import errors
import llm
import metrics
import origin
import speech_stream
import telemetry
import tools
from events import emit

logger = logging.getLogger(__name__)

# Inject the hourly-cached home forecast into the home agent's prompt so
# weather questions resolve in one LLM round with no tool call (2026-06
# response-time program). Past config/tuning.yaml weather_context.max_age_s
# (env WEATHER_CTX_MAX_AGE_S wins if set) we omit the injection and the
# agent falls back to the live get_weather tool.


async def weather_context() -> str | None:
    """Fresh cached forecast as a prompt block, or None (never raises)."""
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            resp = await client.get(f"{tools.TOOL_SERVICE_URL}/weather/cached")
        if resp.status_code != 200:
            return None
        wx = resp.json()
        if wx.get("age_s", 1e9) > config_loader.current().tuning.weather_context.max_age_s:
            return None
        # The fetch time of day, not the age: the age changed the system
        # text every minute and cost the prompt cache (work item M37); the
        # time of day changes only when the data does. The time now is in
        # the time message (time_message), so the model has both.
        fetched = wx.get("fetched_at")
        if isinstance(fetched, (int, float)):
            at = datetime.fromtimestamp(fetched, timezone.utc)
        else:
            at = _utc_now() - timedelta(seconds=wx["age_s"])
        return (
            f"[Weather data for {wx['location']}, fetched at {_clock(at)} — "
            "answer weather questions directly from this data. Call get_weather only "
            "if the user asks about a DIFFERENT location, or about a date beyond "
            "what this data covers. If a requested date is beyond both, say so "
            "plainly — never invent forecast values]\n"
            f"{wx['summary']}"
        )
    except Exception as e:
        logger.debug("weather context unavailable: %s", e)
        return None


# The house's speaker list, for the music agent (work item M56): every Music
# Assistant player with its room, read live from tool_service's
# GET /music/players once per run, before the first LLM call, so a speaker
# added in HA or MA reaches the agent on the next request. No cache. The
# read is one HA template render (1 to 8 ms measured, 2026-12-12) behind
# two local HTTP hops, so 1 s is far past a healthy answer and short against
# the voice budget (tenet 12); a slower or failed read leaves the block out
# and the run plays as it did before M56.
SPEAKER_LIST_TIMEOUT_S = 1.0


def speaker_block(listing: dict) -> str:
    """The speaker block for the music agent's system text, from
    GET /music/players' answer: the speakers by name, sorted, then the rooms
    that hold one, then where each speaker is, in sentences. A name stands
    alone in its list, with nothing after it: one line per player with its
    room beside it was copied whole into `player` ("Sonos Move Derp (no
    room)") and refused (M56 build, first post-bench). Same list in, same
    bytes out (it sits before the tools in the prompt, so it must not
    change from one request to the next). A player whose name is a room's
    is logged: rung 1 (the name) wins over the room."""
    players = sorted(listing["players"], key=lambda p: (p["name"].casefold(), p["name"]))
    rooms = sorted(listing.get("rooms") or [], key=lambda a: (a.casefold(), a))
    for name in listing.get("name_is_room") or []:
        logger.warning("speaker list: player %r has the same name as a room; a player named so "
                       "plays that player, not the room", name)
    placed = [f"{p['name']} is {'a group ' if p.get('group') else ''}in the {p['room']}."
              for p in players if p.get("room")]
    lines = ["[Speakers in the house: play_music's player is one name from these two lists, "
             "written exactly as here, with nothing added. A speaker or room the user named that is "
             "on neither list goes as the user said it, and Kronk will say it does not know it]",
             f"Speakers: {', '.join(p['name'] for p in players)}",
             f"Rooms with a speaker: {', '.join(rooms) if rooms else 'none'}"]
    if placed:
        lines.append(" ".join(placed) + (" The others are in no room." if len(placed) < len(players) else ""))
    if any(p.get("group") for p in players):
        lines.append("A room with a group plays on its group.")
    if listing.get("services"):
        # M56 fix round 1: a named service is not a speaker; tool_service
        # reads it from the sentence.
        lines.append(f"Music services, not speakers: {', '.join(listing['services'])}. A service the user "
                     "named never goes in player; Kronk reads it from the sentence.")
    return "\n".join(lines)


async def speaker_listing(purpose: str = "the music agent runs without it") -> dict | None:
    """GET /music/players' answer from a live read, or None when the read
    failed (never raises; logged with what goes without it)."""
    try:
        async with httpx.AsyncClient(timeout=SPEAKER_LIST_TIMEOUT_S) as client:
            resp = await client.get(f"{tools.TOOL_SERVICE_URL}/music/players")
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        listing = resp.json()
        if not isinstance(listing, dict) or not listing.get("players"):
            raise ValueError("no players in the answer")
        return listing
    except Exception as e:
        logger.warning("speaker list unavailable; %s: %s", purpose, f"{type(e).__name__}: {e}"[:200])
        return None


async def speaker_context() -> tuple[str, int] | None:
    """(speaker block, player count) from a live read, or None when the read
    failed (never raises): the run then goes without the block and the
    strict check, as before M56. A hand-off's heard room or player
    (origin.heard_line, M56 fix round 1) is not in it: it goes in the time
    message (M61-step3), so the system text keeps its bytes from one room
    to the next."""
    listing = await speaker_listing()
    if listing is None:
        return None
    return speaker_block(listing), len(listing["players"])


# The house's music, for the music agent (work item M61-step3): tool_service's
# GET /music/facts answers five blocks, each with its own outcome (built,
# empty, failed). Read live on every music-agent run with a Turn, together
# with the speaker list and the playing line, all three under one bound
# (MUSIC_READS_TIMEOUT_S, as M56 and M60). The blocks that change rarely
# (stations, playlists, taste) go in the system text after the speaker
# block, sorted, so the same library gives the same bytes and llama.cpp
# keeps the prefix cached; the ones that change by the minute (recent
# plays, services) go in the time message, with the playing line and the
# heard room (M61-review.md section 5). A failed block is left out with one
# warning; an empty one adds nothing. Each block opens with one line saying
# what it is: facts, not instructions (tenet 5).
MUSIC_READS_TIMEOUT_S = 1.0
FACTS_BLOCKS = ("stations", "playlists", "recent", "taste", "services")
FACTS_OUTCOMES = frozenset({"built", "empty", "failed"})

STATIONS_HEADER = "[Radio stations in the house's Music Assistant library, by service]"
PLAYLISTS_HEADER = "[Playlists in the house's Music Assistant library, by service]"
TASTE_HEADER = "[The household's music taste, from its taste file and what Kronk has learned]"
RECENT_HEADER = "[What the household asked to play lately, newest first: type, source: name]"
SERVICES_HEADER = "[Music services in Music Assistant]"


@dataclass(frozen=True)
class MusicFacts:
    # block name -> GET /music/facts' answer for it: {"outcome", "count",
    # ...its items} or {"outcome": "failed", "cause"}.
    blocks: dict
    ms: int                 # the read's time (music.facts_ms)


def _facts_failed(cause: str, ms: int) -> MusicFacts:
    return MusicFacts({b: {"outcome": "failed", "count": 0, "cause": cause} for b in FACTS_BLOCKS}, ms)


async def read_music_facts() -> MusicFacts:
    """GET /music/facts, within MUSIC_READS_TIMEOUT_S. Never raises: a failed
    read is every block failed with its cause."""
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=MUSIC_READS_TIMEOUT_S) as client:
            resp = await asyncio.wait_for(client.get(f"{tools.TOOL_SERVICE_URL}/music/facts"),
                                          timeout=MUSIC_READS_TIMEOUT_S)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        body = resp.json()
        if not isinstance(body, dict):
            raise ValueError("the answer is not an object")
    except Exception as e:
        return _facts_failed(f"{type(e).__name__}: {e}"[:200] if str(e) else type(e).__name__,
                             round((time.monotonic() - t0) * 1000))
    blocks = {}
    for name in FACTS_BLOCKS:
        b = body.get(name)
        if not isinstance(b, dict) or b.get("outcome") not in FACTS_OUTCOMES:
            b = {"outcome": "failed", "count": 0, "cause": "missing from the answer"}
        blocks[name] = b
    return MusicFacts(blocks, round((time.monotonic() - t0) * 1000))


def _fold_key(s: str) -> tuple[str, str]:
    return (s.casefold(), s)


def _names(items) -> list[str]:
    return sorted({str(x).strip() for x in items or [] if str(x).strip()}, key=_fold_key)


def _by_service(header: str, items) -> str | None:
    """A header, then each provider's name on a line of its own with a colon
    and its items one per line under it. One name per line: station names
    carry commas ("90s, 2000s, Today's Hits Radio"), so a comma list would
    split them. A name stands alone on its line, with nothing after it
    (M56's lesson: a bracketed note beside a name was copied into the tool
    call)."""
    groups: dict[str, list[str]] = {}
    for it in items or []:
        if isinstance(it, dict) and str(it.get("name") or "").strip():
            groups.setdefault(str(it.get("provider") or "library"), []).append(it["name"])
    if not groups:
        return None
    lines = [header]
    for p in sorted(groups, key=_fold_key):
        lines += [f"{p}:"] + _names(groups[p])
    return "\n".join(lines)


def taste_block(b: dict) -> str | None:
    """Names are joined with "; ", which no artist or genre name here
    carries (a comma can be inside a name)."""
    love, never = _names(b.get("love")), _names(b.get("never"))
    genres = b.get("genres") or {}
    artists = [str(a).strip() for a in b.get("artists") or [] if str(a).strip()]
    if not (love or never or genres or artists):
        return None
    lines = [TASTE_HEADER,
             f"Loves: {'; '.join(love) or 'none'}",
             f"Never picked by Kronk: {'; '.join(never) or 'none'}"]
    lines += [f"Genre word {w}: {'; '.join(str(g) for g in genres[w])}" for w in sorted(genres, key=_fold_key)]
    if artists:
        # Ranked by the taste build's score, so the order is a fact too.
        lines.append(f"Artists Kronk has learned the household likes, most first: {'; '.join(artists)}")
    return "\n".join(lines)


def recent_block(b: dict) -> str | None:
    lines = [f"{it.get('media_type') or 'item'}, {it.get('provider') or 'library'}: {str(it['name']).strip()}"
             for it in b.get("items") or [] if isinstance(it, dict) and str(it.get("name") or "").strip()]
    return "\n".join([RECENT_HEADER] + lines) if lines else None


def services_block(b: dict) -> str | None:
    items = [it for it in b.get("items") or [] if isinstance(it, dict) and str(it.get("name") or "").strip()]
    if not items:
        return None
    up = _names(it["name"] for it in items if it.get("up"))
    down = _names(it["name"] for it in items if not it.get("up"))
    return f"{SERVICES_HEADER}\nUp: {', '.join(up) or 'none'}\nDown: {', '.join(down) or 'none'}"


def facts_parts(facts: MusicFacts) -> tuple[list[str], list[str]]:
    """(system text blocks, time message blocks) from one read: stations,
    playlists and taste for the system text, recent plays and services for
    the time message. A failed block is left out with one warning naming it
    and its cause; an empty one adds nothing."""
    render = {"stations": lambda b: _by_service(STATIONS_HEADER, b.get("items")),
              "playlists": lambda b: _by_service(PLAYLISTS_HEADER, b.get("items")),
              "taste": taste_block, "recent": recent_block, "services": services_block}
    text: dict[str, str | None] = {}
    for name in FACTS_BLOCKS:
        b = facts.blocks[name]
        if b["outcome"] == "failed":
            logger.warning("music facts: %s left out of the music agent's prompt: %s",
                           name, str(b.get("cause") or "no cause given")[:200])
            text[name] = None
        else:
            text[name] = render[name](b)
    return ([t for t in (text["stations"], text["playlists"], text["taste"]) if t],
            [t for t in (text["recent"], text["services"]) if t])


def facts_span_attrs(facts: MusicFacts) -> dict:
    attrs = {"music.facts_ms": facts.ms}
    for name in FACTS_BLOCKS:
        b = facts.blocks[name]
        attrs[f"music.facts.{name}"] = b["outcome"]
        attrs[f"music.facts.{name}_count"] = int(b.get("count") or 0) if b["outcome"] != "failed" else 0
    return attrs


async def music_reads(with_playing: bool):
    """The music agent's three reads, run together under MUSIC_READS_TIMEOUT_S:
    (speaker_context(), read_music_facts(), playing_for_run() or (None,
    False)). A read with no answer by then is cancelled and counts as
    failed, with a warning. Never raises."""
    async def no_playing():
        return None, False
    t0 = time.monotonic()
    tasks = [asyncio.create_task(speaker_context()), asyncio.create_task(read_music_facts()),
             asyncio.create_task(playing_for_run() if with_playing else no_playing())]
    try:
        await asyncio.wait(tasks, timeout=MUSIC_READS_TIMEOUT_S)
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    ms = round((time.monotonic() - t0) * 1000)
    late = f"no answer within {round(MUSIC_READS_TIMEOUT_S * 1000)} ms"

    def got(t, what):
        # what None: the caller logs (facts_parts warns once per block).
        if t.cancelled() or t.exception() is not None:
            if what:
                e = t.exception() if not t.cancelled() else None
                logger.warning("%s unavailable; the music agent runs without it: %s", what,
                               f"{type(e).__name__}: {e}"[:200] if e else late)
            return None
        return t.result()
    speakers = got(tasks[0], "speaker list")
    facts = got(tasks[1], None) or _facts_failed(late, ms)
    playing = got(tasks[2], "what the speakers play")
    if playing is None:
        playing = (PlayingRead("failed", None, 0, ms), True) if with_playing else (None, False)
    return speakers, facts, playing


# What every speaker plays, for the coordinator, home and music (work item
# M60; music since M61-step3):
# tool_service's GET /music/playing gives one sentence per player playing,
# paused or buffering from Music Assistant's queue (now_playing's own
# words), or "Nothing is playing on any speaker.", and the run adds it to
# its time message. A fact with each request, so "what's playing" is
# answered from the speakers and not from an old reply in the history
# (INVESTIGATION_2026-12-13_now_playing_wrong.md). Read once per request,
# at the first flagged run (AgentConfig.playing_line); a later flagged run
# in the same request (home through ask_home) reuses it. No cache across
# requests. 1 s bounds the read; tool_service bounds its own station read
# at 300 ms inside it, so a slow Music Assistant costs the station, not the
# line. A failed read: no line, a warning, kronk.playing=failed.
PLAYING_TIMEOUT_S = 1.0


@dataclass(frozen=True)
class PlayingRead:
    outcome: str            # built | none | failed (kronk.playing)
    line: str | None        # the sentences, None when the read failed
    count: int              # players listed
    ms: int                 # the read's time (kronk.playing_ms)


class PlayingScope:
    """One request's read: _run_pipeline sets a fresh one in `playing_request`."""

    def __init__(self):
        self.read: PlayingRead | None = None
        self.lock = asyncio.Lock()


playing_request: ContextVar[PlayingScope | None] = ContextVar("kronk_playing", default=None)


# Every tool call of the runs under it, for a caller that checks what the
# model was shown (work item M58: the AI-artist review's verdict check reads
# the tool results of one artist's run and record_verdict's arguments). A
# list the caller sets; run_stream appends one dict per tool it ran:
# tool, args, result (the text the model read), failed. None (the default):
# nothing is kept.
tool_log: ContextVar[list | None] = ContextVar("kronk_tool_log", default=None)


async def read_playing() -> PlayingRead:
    """GET /music/playing, within PLAYING_TIMEOUT_S. Never raises."""
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=PLAYING_TIMEOUT_S) as client:
            resp = await asyncio.wait_for(client.get(f"{tools.TOOL_SERVICE_URL}/music/playing"),
                                          timeout=PLAYING_TIMEOUT_S)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        body = resp.json()
        if not (isinstance(body, dict) and isinstance(body.get("players"), list)
                and isinstance(body.get("line"), str) and body["line"].strip()):
            raise ValueError("no line in the answer")
        count = len(body["players"])
        return PlayingRead("built" if count else "none", body["line"].strip(), count,
                           round((time.monotonic() - t0) * 1000))
    except Exception as e:
        ms = round((time.monotonic() - t0) * 1000)
        detail = f"{type(e).__name__}: {e}"[:200] if str(e) else type(e).__name__
        logger.warning("what the speakers play is unavailable; the run goes without it (%d ms): %s", ms, detail)
        return PlayingRead("failed", None, 0, ms)


async def playing_for_run() -> tuple[PlayingRead, bool]:
    """(this request's read, whether this run made it). Outside a request
    scope (a test, a caller with no _run_pipeline) every run reads."""
    scope = playing_request.get()
    if scope is None:
        return await read_playing(), True
    # The first flagged run reads before it delegates, so a later one finds
    # the result; the lock only orders two that start together. A run
    # cancelled mid-read stores nothing, and the next one reads.
    async with scope.lock:
        if scope.read is not None:
            return scope.read, False
        scope.read = await read_playing()
        return scope.read, True


def _tool_narration(name: str, args: dict) -> str:
    if name.startswith("ask_"):
        return f"asking the {name[4:]} agent..."
    if name == "web_search":
        q = args.get("query", "")
        return f"searching the web for {q}" if q else "searching the web..."
    if name == "fetch_url":
        url = args.get("url", "")
        return f"reading {url}" if url else "reading that page..."
    if name == "get_weather":
        loc = args.get("location", "")
        return f"checking the weather for {loc}" if loc else "checking the weather..."
    if name.startswith("shopping_list"):
        return "checking your shopping list..."
    if name == "get_kronk_context":
        return "reading Kronk's configuration..."
    if name == "generate_diagram":
        return "generating a diagram..."
    if name == "play_music" and args.get("pick") is not None:
        return "putting on that one..."
    if name == "play_music" and args.get("kind") == "another":
        return "trying something else..."
    if name == "play_music" and args.get("kind") == "genre":
        q = args.get("query", "")
        return f"picking some {q}..." if q and q != "music" else "picking something..."
    if name == "play_music":
        q = args.get("query", "")
        verb = "shuffling" if args.get("shuffle") else "putting on"
        return f"{verb} {q}" if q else "starting the music..."
    if name == "now_playing":
        return "checking what's playing..."
    if name == "refresh_music_library":
        return "refreshing the station and playlist lists..."
    if name == "remember_music_preference":
        return "noting that..."
    if name == "rate_music":
        return "thumbs down, skipping..." if args.get("thumb") == "down" else "thumbs up..."
    if name == "control_music":
        return {"pause": "pausing the music...", "stop": "pausing the music...",
                "resume": "resuming the music...", "next": "skipping this track...",
                "volume_up": "turning it up...", "volume_down": "turning it down..."
                }.get(args.get("action", ""), "adjusting playback...")
    if name == "update_magicmirror":
        return "checking the mirror and starting the update..."
    return f"running {name}..."


def _news_speech(result: str, style: str) -> str:
    """news_brief's result, which is display-ready prose, success or failure —
    the whole point of the tool is that nothing rephrases it
    (NEWS_BRIEF_PLAN). Its failure prose carries tool_service's detail and
    tools.execute's exception line, so on the speech mount those go through
    errors.failure_text like every other code-written failure (M2 fix 1)."""
    if result.startswith("[Tool news_brief error: "):
        return errors.failure_text(result, style, errors.friendly_tool_failure("news_brief"))
    if result.startswith(tools.NEWS_UNAVAILABLE):
        return errors.failure_text(result, style, errors.FRIENDLY_NEWS_UNAVAILABLE)
    if result.startswith(tools.NEWS_REFRESH_FAILED) and "\n\n" in result:
        # A failed refresh, then the cached brief: only the note is failure text.
        note, brief = result.split("\n\n", 1)
        return (errors.failure_text(note, style, errors.FRIENDLY_NEWS_REFRESH_FAILED)
                + "\n\n" + brief)
    return result


# tools.py's argument refusals for terminal tools, e.g. "play_music error:
# query is required" (brackets already stripped). No "Tool " prefix: that
# one is tools.execute's exception line.
_TOOL_BAD_REQUEST = re.compile(r"^(?!Tool )\S+ error: ")


# tool_service's refusal of a stripped request (tool_service/main.py
# STRIPPED_SENTENCE, sprint M23): /music got no terms but the user's sentence
# named something. Spoken as tool_service wrote it, with no lead-in.
STRIPPED_REFUSAL = "I didn't catch what to play."


def _terminal_speech(result: str, style: str = errors.DEBUG,
                     tool: str | None = None) -> str:
    """Speakable sentence from a terminal tool's structural result line.

    Success lines map to their sentence in both styles. Every failure line
    leaves through errors.failure_text: the music failures with their own
    sentence are the same in both styles (criterion 8); the rest are the
    friendly sentence in friendly style and today's text in debug."""
    if tool == "news_brief":
        return _news_speech(result, style)
    line = result.split("\n", 1)[0].strip().strip("[]")
    if line.startswith("Music playing: "):
        return f"Now playing {line[len('Music playing: '):]}."
    if line.startswith("Music dry run: "):
        return line[len("Music dry run: "):]      # tool_service's sentence, as-is
    if line.startswith("Music undecided: "):
        return line[len("Music undecided: "):]    # tools.undecided_sentence, as-is (M43)
    if line.startswith("Station playing: "):
        return line[len("Station playing: "):]    # tools.py's sentence, as-is
    if line.startswith("Could not play music: "):
        # The detail here is already a human sentence ("The speaker may be
        # powered off") — spoken in both styles.
        detail = line[len('Could not play music: '):]
        if detail.startswith(STRIPPED_REFUSAL):
            # Already says what failed; "I couldn't play that." before it
            # would say it twice.
            return errors.failure_text(detail, style, None)
        return errors.failure_text(f"I couldn't play that. {detail}", style, None)
    if line.startswith("Music control: "):
        # tool_service's detail is already the sentence ("Paused on the
        # Office speaker.") — ends with a period so HA closes the mic.
        return line[len("Music control: "):]
    if line.startswith("Could not control music: "):
        return errors.failure_text(
            f"I couldn't do that. {line[len('Could not control music: '):]}", style, None)
    if line.startswith("Music rated: "):
        return line[len("Music rated: "):]
    if line.startswith("Could not rate music: "):
        return errors.failure_text(
            f"I couldn't rate that. {line[len('Could not rate music: '):]}", style, None)
    if line.startswith("Music taste: "):
        return line[len("Music taste: "):]        # tool_service's sentence, as-is
    if line.startswith("Could not save music taste: "):
        return errors.failure_text(
            f"I couldn't save that. {line[len('Could not save music taste: '):]}", style, None)
    if line.startswith("Now playing: "):
        return line[len("Now playing: "):]        # tool_service's sentence, as-is
    if line.startswith("Could not read the player: "):
        return errors.failure_text(
            f"I couldn't tell. {line[len('Could not read the player: '):]}", style, None)
    if line.startswith(tools.VERDICT_RECORDED):
        return line            # the nightly review's agent (M58); read by code, never spoken
    if line.startswith("Magic mirror update started: "):
        return f"The magic mirror is {line[len('Magic mirror update started: '):]}."
    if line.startswith("Magic mirror update refused: "):
        # A refusal, not a failure: the fixed sentence, spoken unchanged.
        return line[len("Magic mirror update refused: "):]   # tools.MM_UPDATE_REFUSAL
    if line.startswith("Could not update the magic mirror: "):
        # The detail is tool_service's preflight text (key paths, ssh
        # targets, ssh output): debug text, never spoken (M2 fix 1).
        return errors.failure_text(
            "I couldn't update the magic mirror. "
            f"{line[len('Could not update the magic mirror: '):]}",
            style, errors.FRIENDLY_MIRROR_NOT_STARTED)
    # Unrecognized shape — e.g. "Tool play_music error: ReadTimeout(...)" from
    # tools.execute on a transport failure. Spoken raw, that's a stack trace
    # read aloud; log the internals, speak a clean sentence with the cause
    # kept short in debug and dropped in friendly (2026-07-05 review P1.4).
    logger.warning("terminal tool result had no speech mapping (%d chars): %r", len(result),
                   telemetry.text(result, 300))
    if line.lower().startswith("tool ") and " error: " in line:
        cause = line.split(" error: ", 1)[1]
        return errors.failure_text(f"That didn't work — the tool failed with {cause[:120]}.",
                                   style, errors.friendly_tool_failure(tool))
    if _TOOL_BAD_REQUEST.match(line):
        return errors.failure_text(line, style, errors.friendly_tool_bad_request(tool))
    return errors.failure_text(line, style, errors.friendly_tool_failure(tool))


TALKIE_MODEL         = os.getenv("TALKIE_MODEL",         "talkie")
COORDINATOR_MODEL    = os.getenv("COORDINATOR_MODEL",    "mistral-nemo:12b")
RESEARCH_AGENT_MODEL = os.getenv("RESEARCH_AGENT_MODEL", COORDINATOR_MODEL)
CODING_AGENT_MODEL   = os.getenv("CODING_AGENT_MODEL",   COORDINATOR_MODEL)
DEVOPS_AGENT_MODEL   = os.getenv("DEVOPS_AGENT_MODEL",   COORDINATOR_MODEL)

# Round budgets and the repeat-call nudge threshold live in config/tuning.yaml
# (agent_loop); apply_config copies the budgets onto the registry.


@dataclass
class AgentConfig:
    name: str
    # Shown to the roster / coordinator (plain-English capability description).
    description: str
    # One-line capability hint used by the phase-1 routing classifier.
    routing_hint: str
    # Emoji shown in the agent roster.
    icon: str
    # Which status probe represents this agent's upstream dependency.
    probe: str
    # Set from config/prompts/<name>.md by apply_config for every agent in
    # AGENTS and the coordinator; given inline only by agents built in tests.
    system_prompt: str = field(default="")
    tool_names: list[str] = field(default_factory=list)
    model: str = field(default="")
    # Tool-use round budget: config/tuning.yaml agent_loop.max_rounds, set by
    # apply_config for every registry agent; agents built in tests get the
    # configured default.
    max_rounds: int = field(default_factory=lambda: (
        config_loader.current().tuning.agent_loop.max_rounds.default))
    # Tools whose result IS the final answer: run_stream speaks the result
    # verbatim and ends the turn instead of handing it back to the model.
    # Structural guardrail — small models otherwise re-call the tool or
    # contradict its result (hallucinated "now playing" after a failure).
    terminal_tools: frozenset = field(default=frozenset())
    # False: when this agent was routed to and fails, its failure is the
    # reply (errors.render, M2 wording), instead of the coordinator being
    # told and answering. For an agent asked for by name whose answer no
    # other model can give (talkie, M24): on dev the coordinator answered
    # "ask talkie ..." itself 2 times in 10 and named the failure in 4.
    coordinator_fallback: bool = True
    # Work item M43, both off except on the music agent. tools_required:
    # every round is sent with tool_choice "required", so llama.cpp's grammar
    # admits no reply without a tool call. no_answer: no round of this agent
    # speaks the model's own text. Its tokens are held, never streamed, and
    # every exit is a terminal tool's result, escalate, or this code-written
    # sentence: for a round with no tool call, a repeated call, and an
    # exhausted budget (in place of forced synthesis). When a tool left a
    # sentence on the run's Turn (tools.Turn.closing), that one is said
    # instead. Each such ending emits <agent>_no_tool_call with its cause and
    # the model's text (decision #40: a false "Playing…" with no tool call).
    tools_required: bool = False
    no_answer: str = ""
    # Work item M60: the run's time message carries what every speaker
    # plays (read_playing). The coordinator, home and music (M61-step3).
    playing_line: bool = False

    def __post_init__(self):
        if not self.model:
            self.model = COORDINATOR_MODEL

    def tool_defs(self) -> list[dict]:
        defs = [t for t in tools.TOOL_DEFINITIONS if t["function"]["name"] in self.tool_names]
        if self.no_answer:
            # The agent with a Turn is the one given the house's speaker
            # list (M56): its play_music asks for a player from that list.
            return [tools.with_speaker_list(t) if t["function"]["name"] == "play_music" else t for t in defs]
        # The candidate round is only for an agent whose text is never
        # spoken (tools.Turn): elsewhere play_music has no pick (M43 fix 1).
        return [tools.without_candidates(t) if t["function"]["name"] == "play_music" else t for t in defs]


AGENTS: dict[str, AgentConfig] = {
    "research": AgentConfig(
        name="research",
        description="Web search, current events, news, online information, URL lookups, and current prices or rates (utility, market, retail) — anything needing live external data",
        routing_hint="Lookups against the live web: news, prices, scores, events, current officeholders or other currently-held positions, but ALSO any factual lookup where verbatim precision matters (quotes, statistics, specific dates, lyrics, biographies, technical definitions). NOT for operations on text the user already provided (translation, summarization of a pasted paragraph, rewriting, math) — those go direct.",
        icon="🔍",
        probe="tools",
        # system prompt: config/prompts/research.md ({{max_rounds}} in it is max_rounds)
        # round budget: config/tuning.yaml agent_loop.max_rounds.research
        tool_names=["web_search", "fetch_url"],
        model=RESEARCH_AGENT_MODEL,
    ),
    "home": AgentConfig(
        name="home",
        # Plays the routing table catches pin to the music agent (M43); home
        # keeps play_music, terminal and without the candidate round, for a
        # play the coordinator hands to ask_home anyway (M43 fix round 1,
        # F3). It plays an exact match only (M61-step2): anything else, in a
        # delegated run, is handed back to the coordinator by code
        # (tools.ToolResult.handback). The menu text offers playback
        # control, not playing music (M61 ruling 1.4).
        description="Weather lookups, shopping list management, hot tub status, solar panel health and energy production (kWh), controlling music playback (stop, pause, resume, skip, volume), and updating or upgrading the magic mirror",
        routing_hint="weather, forecast, shopping list, hot tub, spa, solar, solar panels, inverters, speakers, stop, pause, resume, skip, volume, updating the magic mirror",
        icon="🏠",
        probe="tools",
        # system prompt: config/prompts/home.md
        tool_names=["get_weather", "shopping_list_view", "shopping_list_add", "shopping_list_remove", "shopping_list_clear", "query_hottub", "solar_status", "solar_detail", "solar_energy", "play_music", "control_music", "now_playing", "rate_music", "remember_music_preference", "update_magicmirror"],
        terminal_tools=frozenset({"play_music", "control_music", "now_playing", "rate_music", "remember_music_preference", "update_magicmirror"}),
        playing_line=True,
    ),
    # Every spoken or typed play (M43, docs/features/voice-music-control.md):
    # one tool, which searches, plays a strong match and verifies it, or
    # answers with candidates for one more round. Every round must call a
    # tool, and nothing the model writes is ever spoken.
    "music": AgentConfig(
        name="music",
        description="Playing music on the home speakers: an artist, album, song, playlist, radio station or genre, in any room. Not playback control (pause, skip, volume): that is ask_home",
        routing_hint="play music, songs, albums, artists, playlists, radio stations",
        icon="🎵",
        probe="tools",
        # system prompt: config/prompts/music.md
        # round budget: config/tuning.yaml agent_loop.max_rounds.music (4)
        # refresh_music_library (M61-step4): not terminal, once per run
        # (tools.Turn); the run goes on with the added names in its result.
        tool_names=["play_music", "refresh_music_library"],
        terminal_tools=frozenset({"play_music"}),
        tools_required=True,
        no_answer=STRIPPED_REFUSAL,
        # M61-step3: with the facts (music_reads); a run under the
        # coordinator reuses the coordinator's read (PlayingScope).
        playing_line=True,
    ),
    "assistant": AgentConfig(
        name="assistant",
        description="Kronk's own architecture, services, configuration, and generating diagrams",
        routing_hint="Kronk's own architecture or configuration",
        icon="🤖",
        probe="llm",
        # system prompt: config/prompts/assistant.md
        tool_names=["get_kronk_context", "generate_diagram"],
    ),
    "coding": AgentConfig(
        name="coding",
        description="Writing code, debugging, explaining code, architecture questions, shell scripts, anything programming-related",
        routing_hint="writing or debugging code, programming questions",
        icon="💻",
        probe="llm",
        # system prompt: config/prompts/coding.md
        tool_names=["web_search", "fetch_url"],
        model=CODING_AGENT_MODEL,
    ),
    "talkie": AgentConfig(
        name="talkie",
        description="Talkie-1930: a vintage language model trained on pre-1931 text. Answers in period-appropriate language with knowledge limited to December 31, 1930. Only invoked when explicitly requested by name.",
        routing_hint="explicitly requested by name only — e.g. 'ask talkie' or 'what does talkie think'",
        icon="📻",
        probe="llm",
        # system prompt: config/prompts/talkie.md
        tool_names=[],
        model=TALKIE_MODEL,
        coordinator_fallback=False,   # M24: a failure is said, not answered around
    ),
    "devops": AgentConfig(
        name="devops",
        # The coordinator reads this as ask_devops's description. The mirror
        # clause is why "check the uptime on the mirror" reaches devops rather
        # than home (whose description ends "updating or upgrading the magic
        # mirror"). Its "never updating or upgrading it" half keeps upgrade
        # requests on home's update_magicmirror: without it, "please upgrade
        # the mirror to the latest version" went to ask_devops 9/10; with it
        # but without "upgrading" in home's description, the coordinator
        # refused upgrades itself 5/15 (docs/sprint/M4-fix1.md). The last
        # sentence is how documentation reaches a devops task (M4).
        # M48 added "its config.js and module settings such as the
        # calendar": calendar-flavoured mirror requests went to ask_home or
        # ask_assistant. Dev, ask_devops before -> after, 5 each: "Check the
        # magic mirror. It's not showing the 'family' calendar from my
        # account on the calendar widget" 0 -> 2 (ask_home 3, below the
        # 4/5 gate); "Check the calendar config on the magic mirror. The
        # family calendar is missing." 0 -> 5; "The magic mirror calendar is
        # missing a calendar. Can you check its config?" 2 -> 5; "Can you
        # read the magic mirror's config file? ..." 5 -> 5. "please upgrade
        # the mirror to the latest version": ask_home 10/10 both, no
        # ask_devops (docs/sprint/M48-build.md).
        # M48 round 2 added "and diagnosing why the mirror or one of its
        # modules, such as the calendar or the weather, shows the wrong
        # thing or misses something", for the incident sentence, which has
        # no "config" in it. Dev, 5 each: incident sentence ask_devops 4/5
        # (ask_home 1); the other three calendar sentences 5/5; the two ops
        # sentences 2/2; the upgrade sentence ask_home 10/10, no
        # ask_devops (docs/sprint/M48-build.md, "Round 2").
        description="SSH commands, server administration, Linux troubleshooting, infrastructure, Docker, systemd, networking, host automation, and read-only checks on the magic mirror (uptime, status, logs, its config.js and module settings such as the calendar, and diagnosing why the mirror or one of its modules, such as the calendar or the weather, shows the wrong thing or misses something), never updating or upgrading it: that is ask_home. It has no web access: when a task also needs documentation, ask research first and put its findings in the query.",
        routing_hint="servers, SSH, Docker, Linux, nginx, web servers, systemd, networking, infrastructure, the magic mirror (status/logs/uptime/diagnostics — anything other than updating it)",
        icon="🛠️",
        probe="llm",
        # system prompt: config/prompts/devops.md
        # No web tools (sprint M4, decided by Drew 2026-11-09): web text
        # and command execution never share one loop, so a fetched page
        # cannot steer the next command. Documentation comes in through the
        # coordinator (ask_research, then ask_devops with the findings).
        # http_check (sprint M5) can GET any address the host reaches (no
        # allow-list, Drew 2026-11-16), so it lives here too and never on an
        # agent with web tools.
        # tests/test_agent_tool_separation.py fails if they are recombined.
        tool_names=["remote_exec", "http_check"],
        model=DEVOPS_AGENT_MODEL,
    ),
    # The nightly AI-artist review (work item M58,
    # docs/features/ai-artist-review.md): batch-only. Never offered to the
    # coordinator (_AGENT_TOOL_EXCLUDE) and named by no routing rule, so no
    # chat request reaches it; orchestrator/ai_artist_review.py runs it on an
    # artist whose fact sheet shows a signal. Every round calls a tool, its
    # text is never used, and it ends on record_verdict, whose arguments the
    # run checks (the verdict check) before anything is written.
    "artist_check": AgentConfig(
        name="artist_check",
        description="Nightly batch only: decides from a fact sheet whether an artist the house played makes AI-generated music",
        routing_hint="(not routable: run only by the nightly AI-artist review)",
        icon="🕵️",
        probe="tools",
        # system prompt: config/prompts/artist_check.md
        # round budget: config/tuning.yaml agent_loop.max_rounds.artist_check (4)
        tool_names=["musicbrainz_lookup", "web_search", "fetch_url", "record_verdict"],
        terminal_tools=frozenset({"record_verdict"}),
        tools_required=True,
        no_answer="No verdict recorded.",
    ),
}


# ── Agents-as-tools: specialists callable by the coordinator ────────────────
#
# Each specialist is exposed as an `ask_<name>` tool so the coordinator can
# delegate mid-answer — a router miss onto the direct path becomes an
# ordinary tool call instead of a dead end ("I need to search…", 2026-06-12
# incident / TECH_DEBT ROUTING-01), and multi-domain questions compose.
#
# Depth is structurally capped at 2: ONLY the coordinator carries ask_*
# tools; specialists keep their own tool lists, so a sub-agent can never
# delegate further. talkie is excluded (explicit-invocation persona; the
# router shortcut owns it), and artist_check (the nightly AI-artist review's
# agent, never a chat request: M58 ruling B7).

_AGENT_TOOL_EXCLUDE = {"talkie", "artist_check"}   # artist_check: batch-only (M58)


def agent_tool_defs() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": f"ask_{a.name}",
                "description": f"Consult Kronk's {a.name} specialist. {a.description}",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "A complete, self-contained question for the specialist — include all context it needs.",
                        },
                    },
                    "required": ["query"],
                },
            },
        }
        for a in AGENTS.values()
        if a.name not in _AGENT_TOOL_EXCLUDE
    ]


# ── Escalation terminal: escalate and the hand-back (Phase 2, M62) ─────────
# A specialist can't answer the out-of-domain half of a composite ("how much
# money did my SOLAR PANELS make" pins to home, which has no rates — trace
# 02e8b817), or an ask its tools cannot do at all (the mirror's calendar
# config sent to home, rid 86b3012e). The escalate terminal lets it hand the
# request back with a note. NOT a peer tool — the specialist never learns
# other agents exist; it only declines. One tool, two consumers:
#
# - Pinned run (run_stream allow_escalation=True from main.py): the loop
#   yields `escalated`; the pipeline re-enters at the coordinator with the
#   note, and that coordinator run is not allowed a hand-back (handback=False).
# - Delegated run (work item M62, the hand-back): the coordinator's run
#   (handback=True) offers it to an ask_* run through run_delegated while no
#   hand-back has happened in this run and the agent has no no_answer
#   (music, artist_check). run_delegated returns the note distinctly; the
#   coordinator gets it as a code-marked, non-terminal, non-failed tool
#   result (HANDBACK_RESULT_TEXT), never spoken, and picks again. A
#   re-send to the agent that handed back is refused (HANDBACK_REFUSED_TEXT).
#
# So a request hands back at most once: a pinned escalation uses it up, a
# pinned error does not. Calls in one round run in order: a terminal tool
# before escalate ends the run first; a call after escalate never runs.
# A model that calls escalate when it was not offered is rejected by the
# `offered` check like any other tool.

ESCALATE_TOOL = {
    "type": "function",
    "function": {
        "name": "escalate",
        "description": (
            "End your turn and hand this request to the Kronk coordinator "
            "because part of it needs data or tools outside your domain. "
            "Use ONLY when your own tools cannot cover part of the request "
            "— never for requests you can fully answer yourself."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "note": {
                    "type": "string",
                    "description": (
                        "One sentence: what you found, with any figures "
                        "your tools returned, and the part of the request "
                        "you cannot do."
                    ),
                },
            },
            "required": ["note"],
        },
    },
}

ESCALATION_GUIDANCE = (
    "ESCALATION: you also have an `escalate` tool. If part of this request "
    "needs data or tools outside your domain (prices, rates, web facts, "
    "another system's state), call escalate with a one-sentence note of "
    "what you CAN provide and what you cannot — instead of guessing, using "
    "placeholders, or answering only half the question. If your tools fully "
    "cover the request, do NOT escalate — just answer."
)


COORDINATOR = AgentConfig(
    name="coordinator",
    description="Direct answers; delegates to specialists for live or personal data",
    routing_hint="(not routable — coordinator is the direct-path handler)",
    icon="🧭",
    probe="llm",
    # system prompt: config/prompts/coordinator.md
    # news_brief is the coordinator's one service tool, and it's TERMINAL:
    # a briefing's text must reach the user without a synthesis round
    # compressing it (rid 99ce926c: a brief re-summarized to 754 chars).
    terminal_tools=frozenset({"news_brief"}),
    playing_line=True,
    tool_names=[],  # filled below — ask_* names aren't in tools.TOOL_DEFINITIONS
)


def _coordinator_tool_defs() -> list[dict]:
    """ask_* agent-tools plus the coordinator's own service tools."""
    own = [d for d in tools.TOOL_DEFINITIONS
           if d["function"]["name"] in ("news_brief",)]
    return agent_tool_defs() + own


COORDINATOR.tool_names = [d["function"]["name"] for d in _coordinator_tool_defs()]
# AgentConfig.tool_defs() only knows tools.TOOL_DEFINITIONS; give the
# coordinator its combined menu directly.
COORDINATOR.tool_defs = _coordinator_tool_defs  # type: ignore[method-assign]


# ── config/ (sprint M21) ─────────────────────────────────────────────────────
# The prompts live in config/prompts/<name>.md and the round budgets in
# config/tuning.yaml. apply_config copies them onto the registry above at
# import (config_loader's first load) and after every successful POST
# /config/reload, for the roster and anything that reads the registry. A run
# reads them through prompt_and_rounds() (below), from the config its
# request started with.

def apply_config(cfg: "config_loader.Config") -> None:
    for agent in [*AGENTS.values(), COORDINATOR]:
        agent.max_rounds = cfg.tuning.agent_loop.max_rounds.for_agent(agent.name)
    for name, text in cfg.prompts.items():
        agent = COORDINATOR if name == "coordinator" else AGENTS[name]
        agent.system_prompt = config_loader.fill(text, max_rounds=agent.max_rounds)


config_loader.on_change(apply_config)


def prompt_and_rounds(agent: AgentConfig) -> tuple[str, int]:
    """(system prompt, round budget) for one run of `agent`. For the registry
    agents and the coordinator they come from config_loader.current(), the
    config the request started with (sprint M21 step 2, reload isolation):
    a reload during the request does not change them part way. An agent
    built elsewhere (tests) keeps its own fields."""
    registry = COORDINATOR if agent.name == "coordinator" else AGENTS.get(agent.name)
    cfg = config_loader.current()
    if registry is not agent or agent.name not in cfg.prompts:
        return agent.system_prompt, agent.max_rounds
    rounds = cfg.tuning.agent_loop.max_rounds.for_agent(agent.name)
    return config_loader.fill(cfg.prompts[agent.name], max_rounds=rounds), rounds


# ── Loop texts (model-facing; shown read-only on /settings) ─────────────────
# What run_stream tells the model when a guardrail fires. Named here, beside
# the loop, so the /settings page shows the exact text the loop sends; each
# is filled with str.format at its one call site. Structural guardrails
# (tenet 5): the code path decides, the text only explains.
TOOL_REJECTED_TEXT = ("[TOOL: {tool} — REJECTED: not available to the {agent} agent. "
                      "It was not run. Use only the tools you were given.]")
DUPLICATE_CALL_TEXT = "[{tool} was already called with these exact arguments this turn; use the earlier result]"
NO_SUCH_SPECIALIST_TEXT = "[no such specialist: {name}]"
REPEAT_CALL_TEXT = ("\n\n[NOTE: that was call #{n} to {tool} this turn. "
                    "Do not call {tool} again — answer from the results "
                    "above, or use a different tool if one fits better.]")
BUDGET_EXHAUSTED_TEXT = (
    "[Your tool budget for this question is exhausted — no more tool "
    "calls are possible. Using ONLY the information gathered above, "
    "give your best final answer now. If parts are missing, say which "
    "parts you could not look up. Do not write tool-call syntax.]"
)
# The hand-back (work item M62). The coordinator's tool result when a
# delegated agent called escalate: code-marked, never spoken, so the
# coordinator picks again with the note in front of it.
HANDBACK_RESULT_TEXT = (
    "[HANDED BACK by the {agent} specialist, not an answer: \"{note}\". "
    "Pick another specialist for the part it cannot do, or answer yourself; "
    "ask_{agent} is not available again in this request.]"
)
# The coordinator's tool result for a re-send to the agent that handed back.
HANDBACK_REFUSED_TEXT = (
    "[TOOL: ask_{agent} — REFUSED: the {agent} specialist already handed this "
    "request back as outside its tools. It was not run. Pick another "
    "specialist or answer yourself.]"
)
# The code-written ending when the coordinator gives no answer after a
# hand-back (empty reply, empty or scrubbed forced synthesis): it names the
# ask and says no agent did it (tenets 6, 7). Debug and friendly forms.
HANDBACK_NO_ANSWER_TEXT = (
    "[no answer after a hand-back: the {agent} agent handed back \"{ask}\" "
    "and no other agent answered it]"
)
FRIENDLY_HANDBACK_NO_ANSWER = (
    "Sorry, I couldn't do that: \"{ask}\". The {agent} agent couldn't, "
    "and no other agent answered."
)


# The LLM router (ROUTING_PROMPT / VALID_ROUTES / build_routing_prompt) was
# removed 2026-08-18: routing is deterministic shortcuts or the coordinator
# (docs/plans/COORDINATOR_ROUTING_PLAN.md). The per-agent `routing_hint`
# fields above remain as documentation of each agent's intended domain.


# ── Agent loop ──────────────────────────────────────────────────────────────

def _args_key(name: str, args: dict) -> str:
    """Dedup key: tool name + canonical arg JSON. Different URLs / queries → different key."""
    try:
        return f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
    except Exception:
        return f"{name}:{args!r}"


def _build_assistant_msg(content: str, tool_calls: list[dict]) -> dict:
    """Build an OpenAI-format assistant message from collected stream output."""
    return {
        "role": "assistant",
        "content": content or None,
        "tool_calls": [
            {
                "id":   tc["id"],
                "type": "function",
                "function": {
                    "name":      tc["function"]["name"],
                    # OpenAI expects arguments as a JSON string, not an object.
                    "arguments": json.dumps(tc["function"]["arguments"] or {}),
                },
            }
            for tc in tool_calls
        ],
    }


# The house's zone for the date and time in kronk_facts() (work item M35).
# The containers run in UTC and stay there (log and store timestamps); the
# prompt line alone is told the house's time. The same zone is also written
# as NEWS_TZ, SOLAR_TZ and MUSIC_TASTE_TZ (tool_service) and as TZ in
# docker-compose.ha.yml and docker-compose.ma.yml.
HOUSE_TZ_DEFAULT = "America/New_York"

# Zone names already warned about, so a bad KRONK_TZ logs once per process,
# not once per request. Tests reset it.
_tz_warned: set[str] = set()


def _utc_now() -> datetime:
    """The instant kronk_facts() and time_message() state, as an aware UTC
    datetime. The one seam for the clock: tests patch this, never the
    process TZ. run_stream reads it once per run (work item M37)."""
    return datetime.now(timezone.utc)


def house_zone():
    """The house's zone: KRONK_TZ, else America/New_York. A name that does
    not load (unknown, empty, a path) falls back to the default with one
    warning; if the default itself does not load (no zone database in the
    image), UTC, with the error logged once. Never raises."""
    name = os.getenv("KRONK_TZ") or HOUSE_TZ_DEFAULT
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        if name != HOUSE_TZ_DEFAULT:
            if name not in _tz_warned:
                _tz_warned.add(name)
                logger.warning("KRONK_TZ=%r does not load (%s); using %s",
                               name, e, HOUSE_TZ_DEFAULT)
            try:
                return ZoneInfo(HOUSE_TZ_DEFAULT)
            except (ZoneInfoNotFoundError, ValueError) as e2:
                e = e2
        if HOUSE_TZ_DEFAULT not in _tz_warned:
            _tz_warned.add(HOUSE_TZ_DEFAULT)
            logger.error("default zone %s does not load (%s); the ambient "
                         "facts state the time in UTC", HOUSE_TZ_DEFAULT, e)
        return timezone.utc


def _clock(instant: datetime) -> str:
    """An instant as the house's time of day, "4:02 PM EST" (M35's form)."""
    return instant.astimezone(house_zone()).strftime("%-I:%M %p %Z")


# The time of day, as a message of its own just before the request (work
# item M37). It was in kronk_facts(), at about token 900 of 4,000: a
# request a minute after the last one changed the system text there and
# re-evaluated the rest of it and every tool definition. After the history
# only the request and this line are new. A system message, not a line at
# the head of the user's message: Talkie read a bracketed line there as
# text to continue (0 of 3 right, 3 of 3 as its own message; M37-review.md
# point 1), and the user message stays the request byte for byte.
# {playing}: what the speakers play, for a run that reads it (work item M60):
# " " and the sentences of GET /music/playing, else empty.
TIME_MESSAGE_TEXT = "[The local time is {clock}.{playing}]"


def time_message(instant: datetime | None = None, playing: str | None = None,
                 extra: list[str] | None = None) -> dict:
    """The time message for one run, from the run's instant; `playing`, the
    speakers' line (M60), follows the time inside the brackets. `extra`:
    the music agent's facts that change by the minute (M61-step3: the heard
    room, recent plays, services), one per line after it."""
    content = TIME_MESSAGE_TEXT.format(clock=_clock(instant or _utc_now()),
                                       playing=f" {playing}" if playing else "")
    return {"role": "system", "content": "\n".join([content] + [x for x in extra or [] if x])}


def kronk_facts(instant: datetime | None = None) -> str:
    """Ambient facts every Kronk path should know — appended to system prompts.

    Single source of truth so a new fact (timezone, household names, …) is
    added once and reaches the router-bypass coordinator path AND every
    specialist agent. Re-evaluated per request so the date stays live.
    The date only: the time of day is time_message(), after the history
    (work item M37). instant: the run's one reading of _utc_now(), so the
    date and the time come from the same instant at midnight.
    """
    location = os.getenv("LOCATION", "Laurel, MD")
    # Without this the model guesses the date from training data — observed
    # confidently claiming "next Tuesday" was in October (2026-06-12 incident).
    # The house's zone, not the container's (UTC): M35.
    now = (instant or _utc_now()).astimezone(house_zone())
    today = now.strftime("%A, %B %-d, %Y")
    return (
        "[Kronk ambient facts — assume these unless the user says otherwise]\n"
        f"- Today is {today}.\n"
        f"- Home location: {location}\n"
        "- Default to this location for weather, news, traffic, time-of-day, etc.\n"
        "  When a location-taking tool is available and the user did not specify "
        "one, call the tool without the location argument; it will use the home default.\n"
        "- Resolve relative dates (tomorrow, next Tuesday, this weekend) against "
        "today's date above — never guess the date from memory."
    )


# llama.cpp's own figures for one call, as its finish chunk carries them
# (llm._stream_body, work item M42), and the span attribute each goes to.
TIMINGS_ATTRS = {
    "prompt_n": "llama.prompt_n",                 # prompt tokens evaluated
    "prompt_ms": "llama.prompt_ms",
    "cache_n": "llama.cache_n",                   # prompt tokens taken from the cache
    "predicted_n": "llama.predicted_n",           # tokens generated
    "predicted_ms": "llama.predicted_ms",
    "draft_n": "llama.draft_n",                   # MTP drafts proposed / accepted
    "draft_n_accepted": "llama.draft_n_accepted",
}


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# Written as integer ms: Tempo 3.1.1's quantile_over_time returns no series
# for a float attribute (M42 fix 1, B1). llama.cpp stays the source.
_INT_MS = ("prompt_ms", "predicted_ms")


def _timing_attr(k: str, v):
    v = _num(v)
    return round(v) if v is not None and k in _INT_MS else v


def _counts(timings: dict | None) -> dict:
    """Token counts for a generation, from llama.cpp's `timings`: input =
    prompt_n + cache_n (llama.cpp's n_prompt_tokens, what usage.prompt_tokens
    was), cached = cache_n, output = predicted_n. All None when the stream
    carried no timings: unknown, never estimated (work item M42)."""
    t = timings or {}
    p, c, o = _num(t.get("prompt_n")), _num(t.get("cache_n")), _num(t.get("predicted_n"))
    return {"input": p + c if p is not None and c is not None else None,
            "output": o, "cached": c}


def _end_generation(gen, timings: dict | None, **end_kw) -> dict:
    """End an llm.* span with llama.cpp's figures on it, or with
    kronk.timings_missing when the stream carried none. Returns the counts."""
    counts = _counts(timings)
    if timings:
        gen.set(**{attr: _timing_attr(k, timings.get(k)) for k, attr in TIMINGS_ATTRS.items()})
    else:
        gen.set(**{"kronk.timings_missing": True})
    gen.end(usage=counts if timings else None, **end_kw)
    return counts


def _no_answer(agent: "AgentConfig", turn: "tools.Turn", cause: str, model_text: str) -> str:
    """The code-written ending of an agent with no_answer (M43): the
    sentence a tool left on the Turn, else the agent's own. One event per
    ending, `<agent>_no_tool_call` (music_no_tool_call), with the cause
    (no_tool_call | duplicate_call | budget_exhausted) and the model's text,
    so this is told apart from tool_service's refusal of the same words.
    after_candidates: a candidate round ran this turn; after_refusal: the
    player was refused as not on the speaker list (M56 fix round 1, F4)."""
    emit(f"{agent.name}_no_tool_call", agent=agent.name, cause=cause,
         after_candidates=turn.undecided > 0, after_refusal=turn.refusals > 0,
         text=telemetry.text(model_text, 300))
    logger.info("agent %s ended on its code-written answer (%s)", agent.name, cause)
    return turn.closing or agent.no_answer


def _empty_reply(agent: "AgentConfig", style: str) -> str:
    """The model streamed no token and no tool call: say so (M2 fix 1)."""
    emit("agent_empty_reply", agent=agent.name, model=agent.model)
    return errors.failure_text(f"[{agent.name} agent returned no response]",
                               style, errors.FRIENDLY_EMPTY_REPLY)


def _handback_next(round_tool_calls: list[dict], handed_back_by: str) -> str:
    """The coordinator's first move after a hand-back (M62): "answered"
    (no tool call), "refused" (a re-send to the agent that handed back),
    else the name of the tool it called first."""
    if not round_tool_calls:
        return "answered"
    name = round_tool_calls[0]["function"]["name"]
    return "refused" if name == f"ask_{handed_back_by}" else name


def _handback_ending(handed_back_by: str, ask: str, style: str) -> str:
    """The code-written ending when the coordinator gives no answer after a
    hand-back (M62): names the ask and says no agent did it, never silent
    and never a claimed success (tenets 6, 7)."""
    ask = " ".join(str(ask).split())[:200]
    emit("handback_no_answer", handed_back_by=handed_back_by,
         ask=telemetry.text(ask, 120))
    return errors.failure_text(
        HANDBACK_NO_ANSWER_TEXT.format(agent=handed_back_by, ask=ask), style,
        FRIENDLY_HANDBACK_NO_ANSWER.format(agent=handed_back_by, ask=ask))


async def run_stream(agent: AgentConfig, task: str, context: list[dict],
                     system_extra: str | None = None,
                     history_messages: list[dict] | None = None,
                     error_style: str | None = None,
                     allow_escalation: bool = False,
                     delegated: bool = False,
                     handback: bool = False):
    """Run an agent's tool-calling loop with unified streaming.

    Used by specialists AND the coordinator (which carries ask_* agent-tools
    instead of service tools). system_extra: caller-supplied additions to the
    system prompt (shared state, uploaded files, weather context, …).
    history_messages: prior turns inserted as real chat messages, after the
    system text and before the task (the coordinator gets the whole window,
    a pinned specialist sessions.specialist_turns). The prompt prefix stays
    append-only for llama.cpp cache reuse. The time message (time_message)
    goes after them, just before the task: the one part of the prompt that
    changes each minute sits at its end (work item M37).
    context: must be empty. It once embedded turns in the system text as
    "[Recent conversation context]"; the 4B model did not use them there
    (work item M36), so turns have one form now, and a non-empty value
    raises rather than being dropped unseen.

    Async generator. Yielded events:
      {"type": "token",     "text": str}              — incremental content token
      {"type": "narration", "text": str}              — pre-tool status string
      {"type": "delegating","agent": str}             — ask_* call starting
      {"type": "error",     "message": str}           — terminal; no more events follow
      {"type": "escalated", "note": str}              — terminal; specialist handed the
                                                        request back (allow_escalation only)
      {"type": "done",      "model": str, "ok": bool} — terminal

    handback (work item M62; the coordinator's run): its ask_* delegations
    may be offered escalate, the hand-back, until one of them hands back.
    main.py passes False after a pinned run escalated (the request's one
    hand-back is used). See the ESCALATE_TOOL comment.

    One streaming LLM call per round. Tokens stream as they arrive; tool_calls
    are accumulated from the stream and executed at end-of-round. A round with
    no accumulated tool_calls terminates the loop.
    """
    if context:
        raise ValueError("run_stream: earlier turns go in history_messages, "
                         "not context (work item M36)")
    if error_style is None:
        # Not handed one (a specialist run via ask_*): the running request's
        # style, from origin.voice — so a delegated failure on the speech
        # mount is phrased for a speaker too.
        error_style = errors.current_style()
    # Who reads this run's non-terminal text. A delegated run (run_delegated)
    # hands it to the coordinator model, so an empty reply stays the debug
    # marker the coordinator has always seen; its terminal results are
    # relayed to the user verbatim, so those keep error_style.
    user_style = errors.DEBUG if delegated else error_style
    agent_tool_defs = agent.tool_defs() or None
    if allow_escalation:
        # A pinned run, or a delegated run its coordinator offers the
        # hand-back (see ESCALATE_TOOL comment). The coordinator never gets it.
        agent_tool_defs = (agent_tool_defs or []) + [ESCALATE_TOOL]
    # The tools this run offered the model. A call to anything else is
    # rejected below without running it: the tool list sent to the LLM is a
    # request, not a guarantee, and a model can emit any name (sprint M4 —
    # the devops loop must never run web_search or fetch_url).
    offered = {d["function"]["name"] for d in agent_tool_defs or []}
    # Per-run state for the tools (M43, tools.Turn): play_music's candidates,
    # for an agent that never speaks model text only (fix round 1, F3).
    turn = tools.Turn() if agent.no_answer else None
    choice = {"tool_choice": "required"} if agent.tools_required and agent_tool_defs else {}

    system_prompt, max_rounds = prompt_and_rounds(agent)
    # One reading of the clock per run: the date in the system text and the
    # time in the time message come from it (work item M37).
    now = _utc_now()
    system_content = system_prompt + "\n\n" + kronk_facts(now)
    if allow_escalation:
        system_content += "\n\n" + ESCALATION_GUIDANCE
    if system_extra:
        system_content += "\n\n" + system_extra
    if agent.name == "home":
        wx_ctx = await weather_context()
        if wx_ctx:
            system_content += "\n\n" + wx_ctx
    # The house's speakers, for the agent that picks one (M56), and its
    # music (M61-step3), read together with the playing line under one
    # bound. Only a run with a Turn carries the flag, so play_music's check
    # follows the block.
    speakers = facts = None
    time_extra: list[str] = []
    if agent.name == "music" and turn is not None:
        speakers, facts, (playing, read_here) = await music_reads(agent.playing_line)
        if speakers:
            system_content += "\n\n" + speakers[0]
            turn.speakers_listed = True
        fixed, by_minute = facts_parts(facts)
        for block in fixed:
            system_content += "\n\n" + block
        # The heard room (M56 fix round 1) sits after the time, so a request
        # from another room keeps the system text's bytes (M61-step3).
        time_extra = [origin.heard_line(origin.current.get())] + by_minute
    else:
        # What every speaker plays (M60), read once per request, before the
        # first LLM call; it goes in the time message, after the history.
        playing, read_here = (await playing_for_run()) if agent.playing_line else (None, False)

    messages: list[dict] = [{"role": "system", "content": system_content}]
    if history_messages:
        messages.extend(history_messages)
    # Once, before the loop: later rounds append after the request, and the
    # forced final round reuses this list, so it is never sent twice.
    messages.append(time_message(now, playing.line if playing else None, time_extra))
    messages.append({"role": "user", "content": task})

    seen_calls: set[str] = set()
    tool_call_counts: dict[str, int] = {}
    last_timings: dict | None = None
    # The reply-length cap on the speech mount (M24, config/voice.yaml
    # max_reply_tokens): Talkie generates about 8 tokens a second on the
    # CPU, so an uncapped long answer passes the voice deadline. Sent only
    # when set, so a call without one is unchanged.
    max_tokens = (config_loader.current().voice.max_reply_tokens.for_agent(agent.name)
                  if origin.voice.get() else None)
    cap = {"max_tokens": max_tokens} if max_tokens is not None else {}

    # Parent: the current span (an ask_* tool span when delegated, the
    # pipeline root otherwise) so a delegation nests under its ask_* call.
    agent_span = telemetry.current().child_span(
        f"agent.{agent.name}", input=task, metadata={"model": agent.model, "agent": agent.name},
    )
    if agent.name == "music" and turn is not None:
        agent_span.set(**{"music.speaker_list": "built" if speakers else "failed",
                          "music.player_count": speakers[1] if speakers else 0,
                          **facts_span_attrs(facts)})
    if playing is not None:
        # kronk.playing_ms only on the run that read: a reuse is marked.
        agent_span.set(**{"kronk.playing": playing.outcome, "kronk.playing_count": playing.count,
                          "kronk.playing_line": telemetry.text(playing.line, 1000),
                          **({"kronk.playing_ms": playing.ms} if read_here
                             else {"kronk.playing_reused": True})})
    last_round_text = ""
    # The hand-back (M62), coordinator runs only: who handed back (one per
    # run, so one per request), the query it handed back, the round it
    # happened in, and what the coordinator did next (kronk.handback.next).
    handed_back_by: str | None = None
    handed_back_ask = ""
    handback_round = -1
    handback_next: str | None = None

    try:
        # Tool-using rounds: up to max_rounds streaming calls with tools enabled.
        # If a round ends without tool_calls, we're done — content already streamed.
        # If all rounds produce tool_calls, fall through to forced synthesis below.
        for round_idx in range(max_rounds):
            round_content: list[str] = []
            round_tool_calls: list[dict] = []
            finish_reason: str | None = None
            last_timings = None
            t_llm = time.monotonic()
            gen = agent_span.child_generation(
                f"llm.{agent.model}", model=agent.model, input=messages,
                metadata={"round": round_idx + 1},
            )

            try:
                with gen.current():   # the LLM HTTP call hangs under this round
                    async with aclosing(llm.stream(messages, agent.model, agent_tool_defs,
                                                   **cap, **choice)) as chunks:
                        async for chunk in chunks:
                            if "token" in chunk:
                                gen.first_token()
                                round_content.append(chunk["token"])
                                if not agent.no_answer:     # held: never spoken (M43)
                                    yield {"type": "token", "text": chunk["token"]}
                            elif "tool_calls" in chunk:
                                # NOTE: llm.stream yields tool_calls once at end-of-stream,
                                # so this is NOT a first-token signal — don't mark TTFT here
                                # or pure-tool rounds report TTFT ≈ full round duration.
                                round_tool_calls = chunk["tool_calls"]
                            elif "timings" in chunk:
                                last_timings = chunk["timings"]
                            elif "finish_reason" in chunk:
                                finish_reason = chunk["finish_reason"]
            except (asyncio.CancelledError, GeneratorExit):
                gen.end(status_message="stopped: the request ended (deadline or client gone)")   # sprint M9: close it, then go
                raise
            except Exception as e:
                gen.end(level="ERROR", status_message=str(e)[:200])
                emit("agent_llm_error", agent=agent.name, model=agent.model, error=str(e))
                logger.error("Agent '%s' stream failed: %s", agent.name, e)
                agent_span.end(level="ERROR", status_message=str(e)[:200])
                yield {"type": "error", "message": f"[{agent.name} agent error: {e}]"}
                return

            phase = "synthesis" if not round_tool_calls else f"plan_{round_idx + 1}"
            counts = _end_generation(
                gen, last_timings,
                output={
                    "content":    "".join(round_content),
                    "tool_calls": [tc["function"]["name"] for tc in round_tool_calls],
                },
                metadata={"phase": phase},
            )
            emit(
                "agent_round",
                agent=agent.name,
                model=agent.model,
                phase=phase,
                duration_s=round(time.monotonic() - t_llm, 2),
                prompt_tokens=counts["input"],
                cached_tokens=counts["cached"],
                completion_tokens=counts["output"],
                **({} if last_timings else {"timings_missing": True}),
            )
            metrics.record(
                agent=agent.name,
                model=agent.model,
                prompt_tokens=counts["input"],
                completion_tokens=counts["output"],
                eval_duration_ns=0,
            )

            if handed_back_by and handback_next is None and round_idx > handback_round:
                handback_next = _handback_next(round_tool_calls, handed_back_by)

            if not round_tool_calls and agent.no_answer:
                last_round_text = _no_answer(agent, turn, "no_tool_call", "".join(round_content))
                yield {"type": "token", "text": last_round_text}
                yield {"type": "done", "model": agent.model, "ok": True, "terminal": "no_answer"}
                return

            if not round_tool_calls:
                # Stream ended with no tool_calls → final answer. Content already streamed.
                last_round_text = "".join(round_content)
                if max_tokens is not None and finish_reason == "length":
                    # Stopped at the cap: the unfinished last sentence is
                    # dropped (still held on the speech mount, so it is
                    # never spoken); a reply with no complete sentence is
                    # kept as it is.
                    tail = speech_stream.unfinished_tail(last_round_text)
                    emit("reply_capped", agent=agent.name, model=agent.model,
                         max_tokens=max_tokens, dropped_chars=len(tail))
                    if tail:
                        last_round_text = last_round_text[:-len(tail)]
                        yield {"type": "retract", "chars": len(tail), "preview": tail[:160]}
                if not round_content:
                    # "empty" tells run_delegated the text is a failure marker.
                    last_round_text = (_handback_ending(handed_back_by, handed_back_ask, user_style)
                                       if handed_back_by else _empty_reply(agent, user_style))
                    yield {"type": "token", "text": last_round_text}
                    yield {"type": "done", "model": agent.model, "ok": True, "empty": True}
                    return
                yield {"type": "done", "model": agent.model, "ok": True}
                return

            # Execute tools, then loop for the next round.
            #
            # Content produced in a round that ends with tool calls is never the
            # answer — the loop continues after the tool result, or a terminal
            # tool speaks — so it is RETRACTED before anything speaks or stores
            # it. In practice it is leaked thinking: the server's reasoning
            # budget closes the channel mid-thought and the model finishes out
            # loud (2026-09-14, "Pause" answered with "5. Construct the tool
            # call…"; TOOL_ROUND_RETRACT_PLAN). The model still gets its own
            # text back in the transcript below; only the user-facing copy goes.
            # Streaming clients that can't retract keep it; the event log keeps
            # a preview so leaks stay findable (tenet 7).
            retracted = "".join(round_content)
            if retracted:
                emit("round_content_retracted", agent=agent.name,
                     chars=len(retracted), preview=telemetry.text(retracted, 160))
                if not agent.no_answer:     # nothing was streamed to take back
                    yield {"type": "retract", "chars": len(retracted), "preview": retracted[:160]}
            messages.append(_build_assistant_msg("".join(round_content), round_tool_calls))

            for call in round_tool_calls:
                fn_name = call["function"]["name"]
                fn_args = call["function"]["arguments"] or {}

                # Escalation terminal: the specialist is handing the whole
                # request back — end the turn immediately; the pipeline
                # re-enters at the coordinator with the note.
                if fn_name == "escalate" and allow_escalation:
                    note = str(fn_args.get("note") or "").strip() or (
                        f"the {agent.name} specialist could not fully answer this"
                    )
                    emit("escalate", agent=agent.name, note=telemetry.text(note, 120))
                    agent_span.end(output=f"[escalated] {note}")
                    yield {"type": "escalated", "note": note}
                    return

                if fn_name not in offered:
                    emit("tool_rejected", agent=agent.name, tool=fn_name)
                    agent_span.child_span(f"tool.{fn_name}", input=fn_args).end(
                        level="ERROR",
                        status_message=f"rejected: not available to the {agent.name} agent")
                    logger.warning("Agent '%s' called %s, which it does not hold; rejected",
                                   agent.name, fn_name)
                    messages.append({
                        "role":         "tool",
                        "tool_call_id": call["id"],
                        "content":      TOOL_REJECTED_TEXT.format(tool=fn_name, agent=agent.name),
                    })
                    continue

                if handed_back_by and fn_name == f"ask_{handed_back_by}":
                    # The agent that handed this request back is not asked
                    # again (M62, R2): refused by code, not run.
                    emit("handback_refused", agent=agent.name, tool=fn_name)
                    agent_span.child_span(f"tool.{fn_name}", input=fn_args,
                                          metadata={"handback.refused": True}).end(
                        status_message=f"refused: the {handed_back_by} specialist "
                                       "handed this request back")
                    logger.info("Agent '%s' re-sent to %s after its hand-back; refused",
                                agent.name, fn_name)
                    messages.append({
                        "role":         "tool",
                        "tool_call_id": call["id"],
                        "content":      HANDBACK_REFUSED_TEXT.format(agent=handed_back_by),
                    })
                    continue

                key = _args_key(fn_name, fn_args)
                # failed: set by the code that produced the result (a tool
                # handler via tools.execute, or the delegation below), never
                # read off the text (M2 fix 2).
                failed = False
                continue_turn = False
                if key in seen_calls and agent.no_answer:
                    last_round_text = _no_answer(agent, turn, "duplicate_call", retracted)
                    yield {"type": "token", "text": last_round_text}
                    yield {"type": "done", "model": agent.model, "ok": True, "terminal": "no_answer"}
                    return
                if key in seen_calls:
                    result = DUPLICATE_CALL_TEXT.format(tool=fn_name)
                else:
                    yield {"type": "narration", "text": _tool_narration(fn_name, fn_args)}
                    if fn_name.startswith("ask_"):
                        # Structured delegation signal — the pipeline maps
                        # this to a labeled UI stage entry. Narration alone
                        # went dark in the UI after the Aug-18 routing
                        # collapse moved delegation inside this loop.
                        yield {"type": "delegating", "agent": fn_name[4:]}
                    t_tool = time.monotonic()
                    emit("tool_call", agent=agent.name, tool=fn_name, args=list(fn_args.keys()))
                    tool_span = agent_span.child_span(f"tool.{fn_name}", input=fn_args)
                    delegated_terminal = False
                    handback_note = None
                    tool_outcome = None
                    try:
                        with tool_span.current():   # tool_service joins via traceparent
                            if fn_name.startswith("ask_"):
                                # Agent-as-tool: delegate to a specialist. The
                                # sub-agent's own span/metrics come from its run.
                                sub = AGENTS.get(fn_name[4:])
                                if sub is None:
                                    result = NO_SUCH_SPECIALIST_TEXT.format(name=fn_name[4:])
                                    failed = True
                                else:
                                    # The hand-back (M62): offered while this
                                    # run may hand back and none has, never to
                                    # an agent that speaks no model text.
                                    query = fn_args.get("query") or task
                                    offer = handback and handed_back_by is None and not sub.no_answer
                                    result, delegated_terminal, failed, note = await run_delegated(
                                        sub, query, [], allow_escalation=offer)
                                    if note is not None:
                                        handed_back_by, handed_back_ask = sub.name, query
                                        handback_round = round_idx
                                        result = HANDBACK_RESULT_TEXT.format(agent=sub.name, note=note)
                                        emit("handback", agent=agent.name, handed_back_by=sub.name,
                                             note=telemetry.text(note, 120))
                                        tool_span.set(**{
                                            "kronk.handback": True,
                                            "kronk.handback.from": sub.name,
                                            "kronk.handback.note": telemetry.text(note, 300)})
                            else:
                                # The run's Turn goes only to the tools that read it
                                # (tools.TAKES_TURN: play_music).
                                outcome = await tools.execute(
                                    fn_name, fn_args,
                                    **({"turn": turn} if fn_name in tools.TAKES_TURN and turn is not None else {}))
                                result, failed = outcome.text, outcome.failed
                                continue_turn = outcome.continue_turn
                                handback_note = outcome.handback
                                tool_outcome = outcome.outcome
                                if tool_outcome is not None:
                                    tool_span.set(**{"kronk.tool.outcome": tool_outcome})
                    except (asyncio.CancelledError, GeneratorExit):
                        tool_span.end(status_message="stopped: the request ended (deadline or client gone)")
                        raise
                    except Exception as e:
                        tool_span.end(level="ERROR", status_message=str(e)[:200])
                        raise
                    tool_span.end(output=result[:2000] if isinstance(result, str) else result)
                    emit(
                        "tool_complete",
                        agent=agent.name,
                        tool=fn_name,
                        duration_s=round(time.monotonic() - t_tool, 2),
                        **({"outcome": tool_outcome} if tool_outcome is not None else {}),
                    )
                    seen_calls.add(key)
                    if (log := tool_log.get()) is not None:
                        log.append({"tool": fn_name, "args": fn_args, "result": result,
                                    "failed": failed})

                    # A tool result that asks for a hand-back (M61-step2:
                    # home's play_music on a play that is not exact) ends a
                    # delegated run offered the hand-back, by code, with no
                    # model round: run_delegated returns the note and the
                    # coordinator picks again (M62). Anywhere else the
                    # result's own text, the not-found, is the answer below.
                    if handback_note and delegated and allow_escalation:
                        emit("handback_by_code", agent=agent.name, tool=fn_name,
                             note=telemetry.text(handback_note, 120))
                        agent_span.set(**{"kronk.handback.by_code": fn_name})
                        agent_span.end(output=f"[handed back] {handback_note}")
                        yield {"type": "escalated", "note": handback_note}
                        return

                    # A specialist that ended on a TERMINAL tool has already
                    # spoken the answer ("Now playing …", "I couldn't play
                    # that. Playback failed for …"). Relay it verbatim and
                    # end this turn — a synthesis round here is where the
                    # cause got reworded into "can't play music right now"
                    # (ERROR_SURFACING_PLAN; the news_brief rule generalized).
                    if delegated_terminal:
                        emit("terminal_passthrough", agent=agent.name, tool=fn_name)
                        last_round_text = result
                        yield {"type": "token", "text": result}
                        yield {"type": "done", "model": agent.model, "ok": True, "terminal": fn_name}
                        return

                    # Terminal tool: the result IS the answer — speak it and
                    # end the turn (see AgentConfig.terminal_tools). Unless
                    # the result says not this time (ToolResult.continue_turn,
                    # M43: play_music's candidates go back to the model).
                    if fn_name in agent.terminal_tools and not continue_turn:
                        # Set the span output too — terminal turns otherwise
                        # end the agent span with output=None and the spoken
                        # answer is invisible in the trace (review P2.5).
                        last_round_text = _terminal_speech(result, error_style,
                                                           tool=fn_name)
                        yield {"type": "token", "text": last_round_text}
                        # `terminal` lets a delegating coordinator relay this
                        # verbatim instead of synthesizing (run_delegated).
                        yield {"type": "done", "model": agent.model, "ok": True, "terminal": fn_name}
                        return

                    # Repeat-call guardrail: models re-issue the same tool
                    # with reworded args (exact-dup dedup never fires) until
                    # the budget dies. Prompt instructions don't stop it —
                    # append the stop order to the result itself.
                    tool_call_counts[fn_name] = tool_call_counts.get(fn_name, 0) + 1
                    n = tool_call_counts[fn_name]
                    nudge_at = config_loader.current().tuning.agent_loop.repeat_tool_nudge_at
                    if n >= nudge_at and isinstance(result, str):
                        result += REPEAT_CALL_TEXT.format(n=n, tool=fn_name)

                # Friendly style: the phrasing rule rides on a result its code
                # flagged as failed, never on the system prompt and never on a
                # successful result, so successful requests see the same input
                # in both styles. The result keeps its full detail
                # (errors.FRIENDLY_TOOL_PHRASING).
                if error_style == errors.FRIENDLY and failed:
                    result += "\n\n" + errors.FRIENDLY_TOOL_PHRASING

                messages.append({
                    "role":         "tool",
                    "tool_call_id": call["id"],
                    "content":      result,
                })

        # Tool budget exhausted. An agent with no_answer (M43) ends on its
        # code-written sentence: forced synthesis is free text.
        if agent.no_answer:
            last_round_text = _no_answer(agent, turn, "budget_exhausted", "".join(round_content))
            yield {"type": "token", "text": last_round_text}
            yield {"type": "done", "model": agent.model, "ok": True, "terminal": "no_answer"}
            return

        # Tool budget exhausted: one final call with tools disabled to force
        # synthesis. Two guardrails from the 2026-06-12 budget-cliff incident
        # (a mid-plan model, silently stripped of tools, emitted raw
        # tool-call syntax as its "answer"):
        #   1. Tell the model what just happened and what to do instead.
        #   2. Buffer the output (this path is rare; streaming matters less
        #      than correctness) and scrub leaked tool-call syntax.
        if handed_back_by and handback_next is None:
            handback_next = "forced"
        messages.append({
            "role": "user",
            "content": BUDGET_EXHAUSTED_TEXT,
        })
        t_llm = time.monotonic()
        final_content: list[str] = []
        last_timings = None
        gen = agent_span.child_generation(
            f"llm.{agent.model}", model=agent.model, input=messages,
            metadata={"round": max_rounds + 1, "phase": "synthesis_forced"},
        )
        try:
            with gen.current():
                async with aclosing(llm.stream(messages, agent.model, tools=None)) as chunks:
                    async for chunk in chunks:
                        if "token" in chunk:
                            gen.first_token()
                            final_content.append(chunk["token"])
                        elif "timings" in chunk:
                            last_timings = chunk["timings"]
        except (asyncio.CancelledError, GeneratorExit):
            gen.end(status_message="stopped: the request ended (deadline or client gone)")
            raise
        except Exception as e:
            gen.end(level="ERROR", status_message=str(e)[:200])
            emit("agent_llm_error", agent=agent.name, model=agent.model, error=str(e))
            logger.error("Agent '%s' forced-synthesis stream failed: %s", agent.name, e)
            agent_span.end(level="ERROR", status_message=str(e)[:200])
            yield {"type": "error", "message": f"[{agent.name} agent error: {e}]"}
            return

        final_text = "".join(final_content)
        if re.search(r"<\|?/?tool_call|<start_of_function_call", final_text):
            emit("tool_syntax_leak", agent=agent.name, fragment=telemetry.text(final_text, 120))
            logger.warning("Agent '%s' leaked tool-call syntax in forced synthesis; scrubbed", agent.name)
            final_text = (
                "I ran out of research steps before completing every lookup. "
                "Here is what I confirmed so far — ask me to continue for the rest."
            )
            if handed_back_by:
                final_text = _handback_ending(handed_back_by, handed_back_ask, user_style)
        if final_text:
            yield {"type": "token", "text": final_text}
        final_content = [final_text] if final_text else []

        counts = _end_generation(gen, last_timings, output=final_text)
        emit(
            "agent_round",
            agent=agent.name,
            model=agent.model,
            phase="synthesis_forced",
            duration_s=round(time.monotonic() - t_llm, 2),
            prompt_tokens=counts["input"],
            cached_tokens=counts["cached"],
            completion_tokens=counts["output"],
            **({} if last_timings else {"timings_missing": True}),
        )
        metrics.record(
            agent=agent.name,
            model=agent.model,
            prompt_tokens=counts["input"],
            completion_tokens=counts["output"],
            eval_duration_ns=0,
        )

        last_round_text = "".join(final_content)
        if not final_content:
            last_round_text = (_handback_ending(handed_back_by, handed_back_ask, user_style)
                               if handed_back_by else _empty_reply(agent, user_style))
            yield {"type": "token", "text": last_round_text}
            yield {"type": "done", "model": agent.model, "ok": True, "empty": True}
        else:
            yield {"type": "done", "model": agent.model, "ok": True}
    finally:
        if handed_back_by:
            # What the coordinator did after the hand-back (M62, R11):
            # ask_<name> | <other tool> | answered | refused | forced, or
            # "none" when the run ended first (an error, the deadline).
            handback_next = handback_next or "none"
            agent_span.set(**{"kronk.handback.next": handback_next})
            emit("handback_next", agent=agent.name, handed_back_by=handed_back_by,
                 next=handback_next)
        # Covers normal returns, error returns above, and client disconnects
        # (GeneratorExit) — _Obs.end() is idempotent via the .ended flag.
        agent_span.end(output=last_round_text or None)


class Delegated(NamedTuple):
    """What run_delegated hands the delegating loop."""
    text: str
    terminal: bool          # ended on a terminal tool: relay verbatim
    failed: bool            # no answer: errored before any text, or empty
    handback: str | None    # the escalate note when it handed back (M62)


async def run_delegated(agent: AgentConfig, task: str, context: list[dict],
                        allow_escalation: bool = False) -> Delegated:
    """Run a specialist for a delegating agent:
    (text, ended_on_terminal_tool, failed, handback).

    The terminal flag is how a terminal result (spoken verbatim by the
    specialist) survives the hop back to the coordinator without a
    synthesis round. failed is True when the specialist produced no answer
    — it errored before any text, or returned nothing — so the delegating
    loop treats the text as a failed tool result (M2 fix 2).

    allow_escalation (M62): the run is offered escalate, the hand-back.
    When it calls it, handback is the note and the rest is empty: the
    text it collected is dropped, and it is neither terminal nor failed."""
    text = ""
    error: str | None = None
    terminal = False
    empty = False
    async with aclosing(run_stream(agent, task, context, delegated=True,
                                   allow_escalation=allow_escalation)) as run:
        async for ev in run:
            t = ev.get("type")
            if t == "escalated":
                return Delegated("", False, False, ev["note"])
            if t == "token":
                text += ev["text"]
            elif t == "retract":
                # tool-round content (usually leaked thinking) — never the answer
                text = text[:-ev["chars"]] if ev["chars"] <= len(text) else ""
            elif t == "error":
                error = ev["message"]
            elif t == "done":
                terminal = terminal or bool(ev.get("terminal"))
                empty = empty or bool(ev.get("empty"))
    if error and not text:
        return Delegated(error, False, True, None)
    if not text:
        return Delegated(f"[{agent.name} agent returned no response]", False, True, None)
    return Delegated(text, terminal, empty, None)


async def run(agent: AgentConfig, task: str, context: list[dict]) -> str:
    """Non-streaming convenience wrapper — collects all tokens from run_stream."""
    return (await run_delegated(agent, task, context)).text


def roster() -> list[dict]:
    return [
        {"name": "Coordinator", "icon": "🧭", "model": COORDINATOR_MODEL,
         "desc": "Default lane: answers directly or delegates to specialists via ask_* tools",
         "probe": "llm"},
    ] + [
        {
            "name":  agent.name.title() + " Agent",
            "icon":  agent.icon,
            "model": agent.model,
            "desc":  agent.description,
            "probe": agent.probe,
        }
        for agent in AGENTS.values()
    ]
