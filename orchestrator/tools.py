"""Tool schema catalog + HTTP dispatch to sub-services."""
import copy
import json
import logging
import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable

import httpx

import config_loader
import run_state
from events import emit
import origin
import routing
import telemetry

logger = logging.getLogger(__name__)

TOOL_SERVICE_URL    = os.getenv("TOOL_SERVICE_URL",    "http://localhost:8003")
DEFAULT_LOCATION    = os.getenv("LOCATION", "Laurel, MD")

# ── Tool schema catalog ──────────────────────────────────────────────────────

# play_music's description ends on this, and its `pick` property exists,
# only for an agent with the candidate round (without_candidates()).
PLAY_MUSIC_CANDIDATES_SENTENCE = (" When the search cannot decide, it answers with numbered "
                                  "candidates: call it again with pick, or pick 0 for none of them.")

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "Get current weather and forecast for a location. "
                "Use this any time the user asks about weather, temperature, rain, snow, wind, "
                "or whether to bring an umbrella."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": f"City and state, e.g. 'Baltimore, MD'. Default: {DEFAULT_LOCATION}",
                    }
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the web for current information. Use for news, facts, recent events, "
                "product info, local businesses, or any question that requires up-to-date data."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query string"},
                    "count": {"type": "integer", "description": "Number of results (default 5)", "default": 5},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch and read the content of a specific web page or URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL to fetch"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shopping_list_view",
            "description": "View the current shopping list.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shopping_list_add",
            "description": "Add one or more items to the shopping list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Items to add",
                    }
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shopping_list_remove",
            "description": "Remove an item from the shopping list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Item name to remove"},
                },
                "required": ["item"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shopping_list_clear",
            "description": "Clear all items from the shopping list.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_kronk_context",
            "description": (
                "Read the Kronk system context file. Call this when you need detailed information "
                "about your own architecture, services, ports, data flows, or configuration. "
                "Always call this before generating an architecture diagram."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_diagram",
            "description": (
                "Generate a diagram image from Graphviz DOT language and return a URL to display it inline. "
                "ALWAYS use this tool when the user asks for a diagram — never write Mermaid, DOT, or any "
                "diagram code as a code block. The tool renders it server-side and returns an image URL. "
                "Use 'digraph' for directed graphs. Use subgraph cluster_X for grouped boxes. "
                "Keep node labels concise. After the tool returns a URL, include it in your response "
                "as markdown: ![title](url)"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "dot": {
                        "type": "string",
                        "description": "Complete, valid Graphviz DOT language string",
                    },
                },
                "required": ["dot"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_hottub",
            "description": (
                "Check the current status of the hot tub. Returns whether it is online or offline, "
                "the current water temperature, the target set temperature, and how long it has been "
                "offline if applicable. Use when the user asks about the hot tub, spa, or whether the "
                "hot tub breaker has tripped."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "solar_status",
            "description": (
                "Quick solar panel system health summary: current total power output "
                "in kW, how many inverters are underperforming right now, and any inverters "
                "confirmed failing over several days. Use for a simple status check "
                "('how's my solar?', 'is the solar okay?')."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "solar_detail",
            "description": (
                "Detailed per-inverter solar data for ANALYTICAL questions — which "
                "specific inverters are underperforming, their power/voltage/temperature, "
                "how many consecutive days each has been failing, and a short daily "
                "history (power and ratio-to-peers) for the troubled ones. Use when the "
                "user asks WHY something changed, which inverters are affected, whether one "
                "is getting worse, or anything needing per-inverter or trend detail. "
                "Reason over the numbers to answer; note that the 'underperforming right "
                "now' set is momentary (a marginal inverter dips in and out) while the "
                "consecutive bad-days count is what indicates a real, sustained failure. "
                "This tool is about HEALTH and FAULTS (from recent power), NOT cumulative "
                "energy: for 'which panel produced the most/least energy' or any lifetime/"
                "period production ranking, use solar_energy instead."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "solar_energy",
            "description": (
                "Solar ENERGY produced (kWh) — cumulative, not the instantaneous kW "
                "of solar_status. Use for 'how much have I produced', 'energy this "
                "week', 'total lifetime production', AND 'which panel/inverter produced "
                "the most/least energy' — the lifetime path returns per-panel lifetime "
                "totals, so this (not solar_detail) is the authoritative source for "
                "ranking panels by production. The "
                "'period' arg: 'lifetime' (all-time, system + each inverter), 'today', "
                "'yesterday', 'week' (past 7 days), 'month' (past 30 days), or "
                "'since:YYYY-MM-DD'. Past-period figures start only from when tracking "
                "began; if a period predates that, the result says so."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "description": (
                            "lifetime | today | yesterday | week | month | since:YYYY-MM-DD"
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_music",
            "description": (
                "Play music through Music Assistant on a home speaker. Use "
                "whenever the user asks to play, put on, or listen to music — "
                "an artist, album, song, playlist, radio station, or genre. Pass "
                "the name as plain text; spelling mistakes are corrected for "
                "you. For a style instead of a specific record "
                "('some deep house', 'something chill', 'jazz', 'some music') "
                "pass kind 'genre' and Kronk picks something the household "
                "likes. For 'not that' / 'something else' right after Kronk "
                "picked, pass kind 'another'." + PLAY_MUSIC_CANDIDATES_SENTENCE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The title or name to play — album, song, playlist, radio station, "
                                       "genre, or the artist when the artist is what to play (e.g. 'Pink "
                                       "Floyd', 'Wish You Were Here', 'Hotel Costes'); never the artist of a "
                                       "named song or album, which goes in artist. Pass the "
                                       "whole name as the user said it; never shorten it or drop words. "
                                       "Write numbers as digits: 'ninety's' → '90s', 'two thousands' → "
                                       "'2000s', 'nineteen eighty four' → '1984'.",
                    },
                    "artist": {
                        "type": "string",
                        "description": "Who the song or album is by, when the user said ('by Bob Dylan' → "
                                       "'Bob Dylan'). Omit otherwise.",
                    },
                    "media_type": {
                        "type": "string",
                        "enum": ["artist", "album", "track", "playlist", "radio"],
                        "description": "What kind of thing the query names, if the user said so (album/song/etc). "
                                       "'radio' whenever the user said 'radio' or 'station'. Omit when unsure.",
                    },
                    "kind": {
                        "type": "string",
                        "enum": ["named", "genre", "another"],
                        "description": "genre = a style or vibe, not a specific record (query is the style, "
                                       "or 'music' for 'play some music'); another = replace Kronk's last pick "
                                       "(query 'another'). Omit for a specific artist/album/song.",
                    },
                    "shuffle": {
                        "type": "boolean",
                        "description": "True when the user said 'shuffle' (e.g. 'shuffle my playlist X'). Otherwise omit.",
                    },
                    "player": {
                        "type": "string",
                        "description": "Which speaker OR room to play in, exactly as the user said it (e.g. 'the office', 'kitchen', 'sonos move'). Omit when the user named none.",
                    },
                    "pick": {
                        "type": "integer",
                        "description": "Only after play_music answered with numbered candidates: the number "
                                       "of the one the user meant, or 0 when none of them is what the user "
                                       "named (0 is the right answer then). Omit otherwise.",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_music",
            "description": (
                "Control music that is already playing: pause, resume, stop (same as "
                "pause — keeps the queue), skip to the next track, or turn the volume "
                "up or down. Use for 'stop', 'pause', 'shut up', 'skip this', 'next', "
                "'louder', 'quieter'. This is the ONLY way to control playback — never "
                "claim to have paused or stopped anything without calling it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["pause", "resume", "stop", "next", "volume_up", "volume_down"],
                    },
                    "player": {
                        "type": "string",
                        "description": "Which speaker OR room, exactly as the user said it. Omit when the user named none.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rate_music",
            "description": (
                "Thumbs up or thumbs down the track playing right now on a Pandora station "
                "(trains the station). Use for 'thumbs up', 'thumbs down', 'I love this song', "
                "'never play this again'. Thumbs down also skips to the next track. This is the "
                "ONLY way to rate — never claim a rating was recorded without calling it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "thumb": {"type": "string", "enum": ["up", "down"]},
                    "player": {
                        "type": "string",
                        "description": "Which speaker OR room, exactly as the user said it. Omit when the user named none.",
                    },
                },
                "required": ["thumb"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_music_preference",
            "description": (
                "Save a household music preference to Kronk's taste file. Use for 'we love "
                "Ulrich Schnauss', 'never play Nickelback', 'forget that we love X', 'when I say "
                "chill I mean deep house and downtempo'. Not for rating the song playing now "
                "(that is rate_music). This is the ONLY way to save one — never claim it was "
                "saved without calling it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["love", "never", "forget", "means"],
                        "description": "love = favor it; never = don't pick it; forget = remove it; "
                                       "means = what a genre word means here.",
                    },
                    "value": {
                        "type": "string",
                        "description": "The artist, album, or genre — or for 'means', the word being defined (e.g. 'chill').",
                    },
                    "meaning": {
                        "type": "string",
                        "description": "For 'means' only: the genres, comma-separated (e.g. 'deep house, downtempo').",
                    },
                },
                "required": ["action", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "refresh_music_library",
            "description": (
                "Ask Music Assistant to re-read the Pandora radio stations and YouTube Music "
                "playlists the house's accounts have. Music Assistant does this on its own every "
                "12 hours, so a station or playlist made since may be on neither list. The result "
                "names what the refresh added. It does not search and plays nothing."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "now_playing",
            "description": (
                "Report what is playing right now on a speaker: song, artist, "
                "album, and source. Use for 'what song is this', 'what's "
                "playing', 'who is this'. Reads the speaker — never guess."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "player": {
                        "type": "string",
                        "description": "Which speaker OR room, exactly as the user said it. Omit when the user named none.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_magicmirror",
            "description": (
                "Update the MagicMirror software on the hallway Raspberry Pi. "
                "Use when the user asks to update/upgrade the magic mirror. "
                "A full backup is taken first; the update runs in the "
                "background and takes a few minutes."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remote_exec",
            "description": (
                "Run a READ-ONLY shell command on a managed host to inspect "
                "it, then read the output. Use for diagnostics — uptime, "
                "service status, logs, disk/memory, process list. The magic "
                "mirror is host 'magicmirror'. Only read-only commands are "
                "permitted (uptime, systemctl status, journalctl, ps, df, "
                "git log, …); anything that changes the system is refused. "
                "Compose one command; you may pipe between read commands "
                "(e.g. 'ps aux | grep node'). Iterate: run, read output, run "
                "another if needed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string",
                                "description": "The read-only command to run."},
                    "host": {"type": "string",
                             "description": "Managed host name. Defaults to 'magicmirror'."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "http_check",
            "description": (
                "Check whether a URL is reachable from the Kronk host: one "
                "plain GET, five-second limit. Returns the HTTP status, time "
                "taken, any redirects, and the server / content-type / "
                "content-length / location headers, or the cause of failure "
                "(DNS failure, connection refused, timeout, TLS error). Never "
                "returns the page body. Works on any http or https address the "
                "Kronk host can reach, on the LAN or public."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string",
                            "description": "Full http:// or https:// URL to check."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "news_brief",
            "description": (
                "Deliver the pre-generated news brief (world, tech & AI, "
                "cybersecurity — refreshed at 6am/noon/6pm). Use whenever the "
                "user asks for a news brief, 'brief me', 'the news', or "
                "headlines. TERMINAL: its text reaches the user verbatim. For "
                "a SPECIFIC news question ('what happened with X?'), use "
                "ask_research instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "refresh": {
                        "type": "boolean",
                        "description": (
                            "Set true ONLY when the user asks to update, "
                            "refresh, or fetch the latest news (takes ~30 "
                            "seconds). Omit for a normal brief request."
                        ),
                    },
                },
            },
        },
    },
    # The nightly AI-artist review's agent only (work item M58; artist_check).
    {
        "type": "function",
        "function": {
            "name": "musicbrainz_lookup",
            "description": (
                "Look an artist up on MusicBrainz. With mbid: that artist's albums and EPs with "
                "their first release dates, labels, links and tags. With name: every MusicBrainz "
                "artist under that name with its MBID and disambiguation, to tell namesakes apart."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "mbid": {"type": "string", "description": "A MusicBrainz artist id from the fact sheet"},
                    "name": {"type": "string", "description": "An artist name"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_verdict",
            "description": (
                "Record your verdict on the artist and end your turn. likely_ai: the facts point to "
                "AI-generated music. unsure: some signs, not enough. human: a person or band making "
                "their own music."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "verdict": {"type": "string", "enum": ["likely_ai", "unsure", "human"]},
                    "reasons": {
                        "type": "array", "items": {"type": "string"},
                        "description": "One to five short reasons, each quoting a figure, date or report "
                                       "from the fact sheet or a tool result",
                    },
                    "sources": {
                        "type": "array", "items": {"type": "string"},
                        "description": "The URLs, copied exactly from the fact sheet or a tool result, "
                                       "that the reasons rest on",
                    },
                },
                "required": ["verdict", "reasons", "sources"],
            },
        },
    },
]


# ── Dispatch ─────────────────────────────────────────────────────────────────
#
# One small handler per tool, registered in _HANDLERS. Adding a tool =
# definition in TOOL_DEFINITIONS + one handler function + one dict entry
# (+ tool_names on whichever agents get it).
#
# A handler returns its text (a str) when it succeeded and failure(text)
# when it did not. Whether a result is a failure is decided by the handler
# that wrote it — never by reading the text afterwards: a successful
# result embeds user, model and web text (a search query, a page) that can
# look like anything (M2 fix 2).


@dataclass(frozen=True)
class ToolResult:
    """What execute() hands the agent loop: the text the model reads, and
    whether the code that produced it reported a failure.

    continue_turn (work item M43): a terminal tool's result that is not the
    answer this time. The loop hands it back to the model for one more round
    instead of speaking it. Only play_music's candidate list sets it; the
    default keeps every other result of a terminal tool terminal.

    handback (work item M61-step2): a note for the coordinator when this
    result should end a delegated run as a hand-back, by code, with no
    model round. Only home's play_music sets it, on a play that is not
    exact; the loop hands back only when the run was offered the hand-back
    (agents.run_stream), and otherwise `text`, the not-found, is the
    terminal answer."""
    text: str
    failed: bool = False
    continue_turn: bool = False
    handback: str | None = None
    # outcome (M61-step4): the tool's own outcome word, carried on the
    # loop's tool_complete event and tool span when set. Only
    # refresh_music_library sets it (the route's outcome).
    outcome: str | None = None


@dataclass
class Turn:
    """Per-run state for the tools of one agent run (M43). The loop makes
    one per run_stream of an agent that never speaks model text
    (AgentConfig.no_answer: the music agent) and passes it to execute();
    only play_music reads or writes it, so the loop stays free of music
    rules. tool_service stays stateless. Outside such a run (direct
    dispatch, home's play_music) there is none, and play_music behaves as
    before M43: a candidate round on an agent whose text is spoken could
    claim a play that never happened (M43 fix round 1, F3).

    closing: the sentence the loop says, in place of the agent's no_answer,
    when the turn ends without a terminal result (set with the candidates).
    not_found, player, shuffle (fix round 1): what the undecided search
    answered as its not-found sentence, said when the model picks none
    (pick 0, F1), and the player and shuffle of the call that searched, for
    a pick that carries none (F4)."""
    candidates: list[dict] | None = None    # the last list offered, numbered from 1
    undecided: int = 0                      # undecided searches this turn (MAX_UNDECIDED)
    closing: str | None = None
    not_found: str | None = None
    # M61-step2 fix round 1, F2: not_found names two or more items that
    # carry the asked name; every undecided ending says it as written.
    same_name: bool = False
    player: str | None = None
    shuffle: bool = False
    # Work item M56. speakers_listed: set by the run when the house's
    # speaker list went into the system text (agents.speaker_context);
    # play_music then sends player_listed, and tool_service checks the
    # model's player strictly against that list. refusals: how many times
    # this turn tool_service refused the player as not on the list. The
    # first goes back to the model; the second ends the turn on it.
    speakers_listed: bool = False
    refusals: int = 0
    # M61-step4: the outcome of this run's refresh_music_library call, once
    # made. A second call answers from it and sends nothing.
    refreshed: str | None = None


def failure(text: str) -> ToolResult:
    """A handler's failed result: `text` is what the model reads, unchanged."""
    return ToolResult(text, failed=True)

# Per-tool HTTP timeouts (seconds) live in config/tuning.yaml tool_timeouts;
# execute() reads the value in effect at call time.


def _fail(action: str, resp: httpx.Response) -> ToolResult:
    """Uniform tool-failure string that keeps the sub-service's detail.

    All three services put the specific cause in a JSON `detail` field
    (FastAPI convention); fall back to the raw body. Handlers used to
    flatten this into strings like "[Web search failed]" — the model (and
    therefore the user) never saw why (2026-07-05 review P1.2, tenet 7)."""
    try:
        detail = resp.json().get("detail") or resp.text[:200]
    except ValueError:
        detail = resp.text[:200]
    return failure(f"[{action} failed (HTTP {resp.status_code}): {detail}]")


async def _tool_get_weather(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    location = args.get("location", DEFAULT_LOCATION)
    resp = await client.get(f"{TOOL_SERVICE_URL}/weather", params={"location": location})
    if resp.status_code == 200:
        wx = resp.json()
        return f"[Weather for {wx['location']}]\n{wx['summary']}"
    return _fail(f"Weather lookup for {location}", resp)


async def _tool_web_search(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.get(
        f"{TOOL_SERVICE_URL}/search",
        params={"q": args.get("query", ""), "count": args.get("count", 5)},
    )
    if resp.status_code == 200:
        sr = resp.json()
        snippets = "\n\n".join(
            f"[{r['title']}]({r['url']})\n{r['snippet']}"
            for r in sr.get("results", [])
        )
        header = f"[Web search results for '{args.get('query')}'"
        if sr.get("engines"):
            header += f" — answered by {', '.join(sr['engines'])}"
        if sr.get("unresponsive_engines"):
            header += f"; unavailable: {', '.join(sr['unresponsive_engines'])}"
        return f"{header}]\n\n{snippets}"
    return _fail("Web search", resp)


async def _tool_fetch_url(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    url = args.get("url", "")
    resp = await client.get(f"{TOOL_SERVICE_URL}/fetch", params={"url": url})
    if resp.status_code == 200:
        page = resp.json()
        if page.get("ok"):
            return f"[Page content from {url}]\n\n{page['text']}"
        reason = page.get("error", "unknown error")
        return failure(
            f"[Could not fetch {url}: {reason}. "
            "Try a different URL from the search results.]"
        )
    return failure(f"[Could not fetch {url}: tool service returned {resp.status_code}]")


async def _tool_shopping_list_view(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.get(f"{TOOL_SERVICE_URL}/shopping_list")
    if resp.status_code == 200:
        items = resp.json().get("items", [])
        if items:
            return f"[Shopping list: {', '.join(items)}]"
        return "[Shopping list is empty]"
    return _fail("Shopping list view", resp)


async def _tool_shopping_list_add(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.post(
        f"{TOOL_SERVICE_URL}/shopping_list",
        json={"items": args.get("items", [])},
    )
    if resp.status_code == 200:
        added = resp.json().get("added", args.get("items", []))
        return f"[Added to shopping list: {', '.join(added)}]"
    return _fail("Shopping list add", resp)


async def _tool_shopping_list_remove(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    item = args.get("item", "")
    resp = await client.delete(f"{TOOL_SERVICE_URL}/shopping_list/{item}")
    if resp.status_code == 200:
        return f"[Removed '{item}' from shopping list]"
    if resp.status_code == 404:
        return f"['{item}' was not found on the shopping list]"
    return _fail("Shopping list remove", resp)


async def _tool_shopping_list_clear(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    # Used to ignore the response entirely and claim success (tenet 6).
    resp = await client.delete(f"{TOOL_SERVICE_URL}/shopping_list/clear")
    if resp.status_code == 200:
        return "[Shopping list cleared]"
    return _fail("Shopping list clear", resp)


async def _tool_get_kronk_context(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    try:
        with open("/kronk-context.md") as f:
            content = f.read()
        return (
            f"[Kronk system context]\n{content}\n\n"
            "---\n"
            "You now have the full system context. "
            "If the user asked for a diagram, your next action MUST be to call "
            "generate_diagram with Graphviz DOT syntax — do not write diagram "
            "code as text or in a code block."
        )
    except Exception as e:
        return failure(f"[Could not read context file: {e}]")


async def _tool_generate_diagram(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.post(f"{TOOL_SERVICE_URL}/diagram", json={"dot": args.get("dot", "")})
    if resp.status_code == 200:
        url = resp.json().get("url", "")
        return f"[Diagram generated: {url}]\n![diagram]({url})"
    return failure(f"[Diagram generation failed: {resp.status_code} {resp.text[:200]}]")


async def _tool_solar_status(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.get(f"{TOOL_SERVICE_URL}/solar/status")
    if resp.status_code != 200:
        return _fail("Solar status", resp)
    d = resp.json()
    total = d.get("total_kw")
    live = d.get("live_underperforming") or []
    confirmed = d.get("confirmed_failing") or []
    # Hand the model structured facts; it renders a 1-2 sentence summary.
    parts = [f"total output {total} kW" if total is not None else "output unknown",
             f"{d.get('inverter_count', '?')} inverters",
             f"{len(live)} underperforming right now"]
    if confirmed:
        parts.append(f"{len(confirmed)} confirmed failing for days: " +
                     ", ".join(f"…{c['sn'][-6:]} ({c['days']}d)" for c in confirmed))
    healthy = not live and not confirmed
    tag = "HEALTHY" if healthy else "ISSUES"
    return f"[Solar {tag}] " + "; ".join(parts) + (
        ". Summarize for the user in one or two short sentences.")


async def _tool_solar_detail(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.get(f"{TOOL_SERVICE_URL}/solar/detail")
    if resp.status_code != 200:
        return _fail("Solar detail", resp)
    d = resp.json()
    thr = int(d.get('fail_ratio', 0.4) * 100)
    lines = [
        f"[Solar detail — total {d.get('total_kw')} kW, {d.get('inverter_count')} inverters, "
        f"array median {d.get('array_median_kw')} kW. status per inverter: "
        f"'underperforming' = below {thr}% of median (counts as failing right now); "
        f"'marginal' = just above {thr}%, so it flickers in and out of the failing set "
        f"as sunlight/median shifts (this is why the live count changes); "
        f"'healthy' = well above. {d.get('confirm_days')} consecutive bad days confirms a "
        f"real sustained failure.]",
    ]
    # Lead with the troubled inverters (already sorted worst-first by the service).
    for iv in d.get("inverters", []):
        base = (f"inv …{iv['sn'][-6:]}: {iv.get('status', '?').upper()} — "
                f"{iv.get('power_kw')} kW (ratio {iv.get('ratio_to_median')}), "
                f"{iv.get('voltage_v')} V, {iv.get('temp_c')}°C; bad_days={iv.get('bad_days')}"
                + (", CONFIRMED FAILING" if iv.get('confirmed_failing') else ""))
        if iv.get("history"):
            hist = " | ".join(f"{h['day'][5:]}:{h['avg_kw']}kW(r{h['ratio']})"
                              for h in iv["history"])
            base += f"; daily history: {hist}"
        lines.append(base)
    lines.append("Reason over this to answer the user. If asked why the failing COUNT "
                 "changed, it's the MARGINAL inverters crossing the threshold as "
                 "conditions change — not recovery; the sustained failures are the ones "
                 "with a high bad_days count and consistently low daily history.")
    return "\n".join(lines)


async def _tool_solar_energy(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    period = (args.get("period") or "lifetime").strip()
    resp = await client.get(f"{TOOL_SERVICE_URL}/solar/energy", params={"period": period})
    if resp.status_code != 200:
        return _fail("Solar energy", resp)
    d = resp.json()
    if d.get("error"):
        return failure(f"[Solar energy — {period}] no figure available: {d['error']}. "
                       "Tell the user plainly.")
    if "lifetime_kwh" in d:  # lifetime path
        per = d.get("per_inverter") or {}
        line = f"[Solar energy — LIFETIME] system total {d.get('lifetime_kwh')} kWh produced all-time."
        if per:
            vals = sorted(per.items(), key=lambda kv: kv[1])
            lo, hi = vals[0], vals[-1]
            line += (f" {len(per)} inverters; lowest lifetime …{lo[0][-6:]} at {lo[1]} kWh, "
                     f"highest …{hi[0][-6:]} at {hi[1]} kWh.")
        return line + " Report the total; mention per-panel spread only if asked."
    # period path
    note = ""
    if d.get("clamped_to"):
        note = (f" (tracking only began {d['clamped_to'][:10]}, so this covers from then, "
                f"not the full '{period}')")
    return (f"[Solar energy — {period.upper()}] {d.get('kwh')} kWh produced "
            f"from {d.get('from', '?')[:16]} to {d.get('to', '?')[:16]}{note}. "
            f"Give the user the kWh for the period in a sentence.")


async def _tool_query_hottub(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    resp = await client.get(f"{TOOL_SERVICE_URL}/hottub")
    if resp.status_code == 200:
        d = resp.json()
        if d.get("online") is None:
            return failure(f"[Hot tub status unknown: {d.get('error', 'no data')}]")
        if d["online"]:
            return (
                f"[Hot tub ONLINE]\n"
                f"Temperature: {d.get('temperature_f')}°F (set: {d.get('set_temperature_f')}°F)\n"
                f"Spa: {d.get('spa_name')} ({d.get('spa_ip')})\n"
                f"Last checked: {d.get('last_check')}"
            )
        offline_since = d.get("offline_since", "unknown")
        return (
            f"[Hot tub OFFLINE — breaker may have tripped]\n"
            f"Offline since: {offline_since}\n"
            f"Last seen: {d.get('last_seen')}\n"
            f"Last checked: {d.get('last_check')}"
        )
    return failure("[Hot tub status unavailable]")


# Work item M43: a named play that is not exact (the music agent's
# play_music). The list goes back to the model, numbered; the model picks by
# number, picks 0 for none, or (M61-step2) searches once more with another
# query. A search past MAX_UNDECIDED in one turn, a pick with no list in the
# turn, or a number out of range ends the turn on this sentence. A pick maps
# through the turn's latest list.
UNDECIDED_SENTENCE = "I couldn't tell which one you meant."
MAX_CANDIDATES = 8
MAX_UNDECIDED = 2
CANDIDATES_FIRST_TEXT = "[Music candidates: no exact match; nothing is playing.]"
CANDIDATES_LAST_TEXT = "[Music candidates, second search (the last this turn): no exact match; nothing is playing.]"
# What the model is asked, after the facts and the list (a small model
# weighs what it read last).
CANDIDATES_FIRST_ASK = (
    "Call play_music again with pick set to the number of the one the user meant, or pick 0 if none "
    "of them could be what the user meant. If none could be, and you know another spelling or the "
    "name the user meant, you may instead call play_music once more with that as the query.")
CANDIDATES_LAST_ASK = (
    "Call play_music again with pick set to the number of the one the user meant, or pick 0 if none "
    "of them could be what the user meant.")
# Fix round 1, F1: the facts the model decides without. With eight
# candidates and no floor it answered pick 0 in 15 of 27 rounds, 7 times
# with the right item first: "Parapstellar Radio" is, spelled as heard, none
# of them. The words of a voice request came through speech recognition;
# the list says which items the household owns. Facts, not a rule: the
# model still chooses, and code plays only what it picks.
CANDIDATES_HEARD_FACT = (
    "This request was spoken, and speech recognition heard \"{said}\" It often mishears names, so the "
    "name the user meant may sound like the name heard and be spelled differently; that name is "
    "still the one the user meant.")
CANDIDATES_LIBRARY_FACT = "Items marked \"in the household's library\" are ones the household owns."
CANDIDATES_RANKED_FACT = "The list is ranked: number 1 is the closest match to the name asked for."
LIBRARY_MARK = "in the household's library"

# Work item M61-step2: home's play_music plays an exact match and nothing
# else. A play that is not exact, in a run the coordinator delegated and
# offered the hand-back, ends the run by code as a hand-back with this note
# (agents.run_stream), which the coordinator reads inside
# agents.HANDBACK_RESULT_TEXT. Facts only: the ask and the closest items.
HOME_PLAY_HANDBACK_NOTE = (
    "No exact match for the play {ask}; the home specialist plays exact names only, and choosing "
    "among close matches is the music specialist's. Closest: {closest}. Nothing is playing.")


# Work item M56: play_music's `player` for the music agent, which is given
# the house's speaker list with every request (agents.speaker_block). The
# shared definition above keeps "as the user said it" for home, which has
# no list.
PLAYER_FROM_LIST_DESCRIPTION = (
    "Which speaker OR room to play on: one from the speaker list in your instructions, written "
    "exactly as listed there. A speaker or room the user named that is on neither list: exactly as "
    "the user said it. Omit only when the user named none."
)

# What the model reads after tool_service refused its player (M56): the
# refusal names every speaker and room, and the model gets one more call.
PLAYER_REFUSED_RETRY = (
    "Nothing is playing. player must be one name from those lists, written exactly as there, with "
    "nothing added. Call play_music once more with the same query and player set to the speaker or "
    "room the user meant. If no name on the lists is what the user named, call it with the same "
    "player again."
)


def with_speaker_list(defn: dict) -> dict:
    """play_music's definition for the music agent (M56): `player` asks for
    a speaker or room from the list it was given; nothing else changes."""
    defn = copy.deepcopy(defn)
    defn["function"]["parameters"]["properties"]["player"]["description"] = PLAYER_FROM_LIST_DESCRIPTION
    return defn


def without_candidates(defn: dict) -> dict:
    """play_music's definition for an agent with no candidate round (home,
    M43 fix round 1, F3): no `pick`, and no sentence about candidates."""
    defn = copy.deepcopy(defn)
    fn = defn["function"]
    fn["description"] = fn["description"].replace(PLAY_MUSIC_CANDIDATES_SENTENCE, "")
    fn["parameters"]["properties"].pop("pick", None)
    return defn


def _cand_label(c: dict) -> str:
    return " by ".join(x for x in (c.get("name"), c.get("artist")) if x) or str(c.get("uri"))


def undecided_sentence(candidates: list[dict] | None) -> str:
    """"I couldn't tell which one you meant. The closest were A by X and B by Y." """
    top = [_cand_label(c) for c in (candidates or [])[:2]]
    if len(top) == 2:
        return f"{UNDECIDED_SENTENCE} The closest were {top[0]} and {top[1]}."
    if top:
        return f"{UNDECIDED_SENTENCE} The closest was {top[0]}."
    return UNDECIDED_SENTENCE


def _undecided_end(turn: "Turn | None") -> ToolResult:
    if turn is not None and turn.same_name and turn.not_found:
        # Two or more items carry the asked name (fix round 1, F2):
        # tool_service's sentence names them, and is spoken as written.
        return failure(f"[Music undecided: {turn.not_found}]")
    return failure(f"[Music undecided: {undecided_sentence(turn.candidates if turn else None)}]")


def _cand_line(c: dict) -> str:
    return (f"{c.get('media_type')} {_cand_label(c)}"
            + (f" ({', '.join(c['providers'])})" if c.get("providers") else ""))


def candidates_text(head: str, cands: list[dict]) -> str:
    """The candidate round's tool result: the head, the facts (fix round 1,
    F1: on a voice request the sentence as speech recognition heard it; the
    library mark when any candidate carries it) and the numbered list."""
    facts = []
    said = origin.said.get()
    if origin.voice.get() and said:
        facts.append(CANDIDATES_HEARD_FACT.format(said=said.strip()))
    owned = any(c.get("library") for c in cands)
    if owned:
        facts.append(CANDIDATES_LIBRARY_FACT)
    facts.append(CANDIDATES_RANKED_FACT)
    lines = [f"{i}. {_cand_line(c)}" + (f"; {LIBRARY_MARK}" if c.get("library") else "")
             for i, c in enumerate(cands, 1)]
    ask = CANDIDATES_FIRST_ASK if head == CANDIDATES_FIRST_TEXT else CANDIDATES_LAST_ASK
    return "\n".join([head, *facts, *lines, ask])


def home_handback_note(args: dict, query: str, cands: list[dict]) -> str:
    """HOME_PLAY_HANDBACK_NOTE for a play home could not match exactly: the
    play as asked (query, artist, type, speaker) and up to five closest."""
    ask = f'"{query}"'
    if args.get("artist") and _words(args["artist"]) not in _words(query):
        ask += f" by {args['artist']}"
    if args.get("media_type"):
        ask += f" ({args['media_type']})"
    if args.get("player"):
        ask += f" on {args['player']}"
    closest = "; ".join(_cand_line(c) for c in cands[:5]) or "none"
    return HOME_PLAY_HANDBACK_NOTE.format(ask=ask, closest=closest)


def _play_failed(detail: str) -> ToolResult:
    return failure(
        f"[Could not play music: {detail}]\n"
        "Playback FAILED — tell the user it failed and why. "
        "Do NOT claim music is playing. Do NOT call play_music again."
    )


def _words(text: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in text).split()).casefold()


def strip_artist(query: str, artist: str | None) -> str:
    """The query without a trailing " by <artist>" when that is the artist
    passed (M43): "Spirit on the Water by Bob Dylan" with artist "Bob Dylan"
    searches worse than either form alone (music_resolve.normalize makes the
    whole query the name). String work, no pattern: tools.py holds no regex
    (tests/test_mm_update_pin.py)."""
    if not artist:
        return query
    i = query.lower().rfind(" by ")
    if i > 0 and _words(query[i + 4:]) == _words(artist):
        return query[:i].rstrip()
    return query


async def _tool_play_music(client: httpx.AsyncClient, args: dict, turn: "Turn | None" = None) -> str | ToolResult:
    query = (args.get("query") or "").strip()
    pick = args.get("pick")
    if turn is not None and pick is not None:
        # A pick maps through this turn's list; an item the turn did not
        # offer cannot be named at all.
        cands = turn.candidates or []
        if isinstance(pick, bool) or not isinstance(pick, (int, float)) or int(pick) != pick \
                or not 0 <= int(pick) <= len(cands) or not cands:
            emit("music_pick_refused", pick=str(pick)[:20], offered=len(cands))
            return _undecided_end(turn)
        if int(pick) == 0:
            # None of them (fix round 1, F1): the search's own not-found
            # sentence, as when /music answers 502 outside a candidate round;
            # when two or more items carry the asked name, the sentence that
            # names them (M61-step2 fix round 1, F2).
            emit("music_pick_none", offered=len(cands))
            if turn.not_found and not turn.same_name:
                return _play_failed(turn.not_found)
            return _undecided_end(turn)
        chosen = cands[int(pick) - 1]
        query = query or chosen.get("name") or "pick"
        # The room and shuffle the search was asked with, when the pick
        # drops them (fix round 1, F4): on a hand-off the room is only in
        # the words, and 4 of 10 second-round calls left it out.
        args = {**args, "player": args.get("player") or turn.player,
                "shuffle": args.get("shuffle") or turn.shuffle}
    else:
        chosen = None
    if not query:
        return failure("[play_music error: query is required]")
    artist = (args.get("artist") or "").strip() or None
    query = strip_artist(query, artist)
    payload: dict = {"query": query}
    if artist:
        payload["artist"] = artist
    if chosen is not None:
        payload["pick"] = {k: chosen[k] for k in ("uri", "media_type", "name", "artist", "providers")
                           if chosen.get(k) is not None}
    elif args.get("kind") != "another":
        # "Not that" resolves no name: no candidates to ask for. Home (no
        # Turn) asks for them too, to name them when it hands back.
        payload["candidates"] = MAX_CANDIDATES
    if args.get("media_type"):
        payload["media_type"] = args["media_type"]
    if args.get("player"):
        payload["player"] = args["player"]
    if args.get("shuffle"):
        payload["shuffle"] = True
    if args.get("kind") in ("named", "genre", "another"):
        payload["kind"] = args["kind"]
    if turn is not None and turn.speakers_listed:
        payload["player_listed"] = True     # the model picked from the list: check it strictly (M56)
    # Where the request came from (voice satellite) — set by the shim for the
    # life of the request (origin.py). tool_service prefers a spoken speaker
    # or room, then this device, then its room, then the default. The model
    # never sees it and never has to know where the user is.
    o = origin.current.get()
    if o:
        if o.device_id:
            payload["origin_device"] = o.device_id
        if o.area:
            payload["origin_area"] = o.area
        if o.player:
            # A hand-off heard by the satellite's own player (" on the
            # <player>", origin.handoff_clause; M56 fix round 1).
            payload["origin_player"] = o.player
    # The sentence as the user said it: tool_service reads "radio" and the
    # station name from it rather than trusting the model's arguments.
    if (said := origin.said.get()):
        payload["said"] = said
    resp = await client.post(f"{TOOL_SERVICE_URL}/music", json=payload)
    if resp.status_code == 200:
        info = resp.json()
        if info.get("status") == "undecided" and turn is None:
            # Home (M61-step2): exact matches only. Not exact: the not-found
            # naming the closest, which the loop speaks, or, in a delegated
            # run offered the hand-back, a hand-back with the candidates.
            cands = [c for c in info.get("candidates") or [] if isinstance(c, dict)][:MAX_CANDIDATES]
            detail = info.get("not_found") or "I couldn't find an exact match for that in Music Assistant."
            emit("music_not_exact", agent="home", offered=len(cands))
            return ToolResult(_play_failed(detail).text, failed=True,
                              handback=home_handback_note(args, query, cands))
        if info.get("status") == "undecided" and turn is not None:
            cands = [c for c in info.get("candidates") or [] if isinstance(c, dict) and c.get("uri")]
            cands = cands[:MAX_CANDIDATES]
            turn.undecided += 1
            if turn.undecided > MAX_UNDECIDED or not cands:
                emit("music_search_refused", searches=turn.undecided, offered=len(cands))
                turn.candidates = cands or turn.candidates
                return _undecided_end(turn)
            turn.candidates = cands
            turn.not_found = info.get("not_found") or None
            turn.same_name = bool(info.get("same_name")) and bool(turn.not_found)
            turn.closing = turn.not_found if turn.same_name else undecided_sentence(cands)
            turn.player, turn.shuffle = args.get("player") or None, bool(args.get("shuffle"))
            head = CANDIDATES_FIRST_TEXT if turn.undecided < MAX_UNDECIDED else CANDIDATES_LAST_TEXT
            return ToolResult(candidates_text(head, cands), continue_turn=True)
        if info.get("dry_run"):
            # tool_service's MUSIC_DRY_RUN (the dev path): nothing played.
            # Its sentence says so; never render this as "Music playing".
            return f"[Music dry run: {info.get('detail') or 'Dry run: nothing was sent to the speaker.'}]"
        what = " by ".join(p for p in (info.get("title"), info.get("artist")) if p) or query
        res = info.get("resolved") or {}
        if res.get("media_type") in ("album", "playlist", "artist"):
            # The record that was asked for, not its first track — and its
            # real spelling, which is how a misheard title gets corrected.
            what = " by ".join(p for p in (res.get("name"), res.get("artist")) if p)
        if pick := info.get("pick"):
            # Kronk chose this one — say what, and for what, so "not that"
            # has something to refer to.
            for_what = f", for {pick['phrase']}," if pick.get("phrase") else ""
            # A service the user named had nothing (work item M46): say so.
            miss = f"; nothing on {pick['miss']} here" if pick.get("miss") else ""
            return f"[Music playing: {pick['label']}{for_what} on {info.get('player')}{miss}]"
        if station := info.get("station"):
            # Radio queues always report shuffle on, so no "shuffled" here.
            lead = (f"Made a new Pandora station, {station['name']}." if station.get("created")
                    else f"Playing your Pandora station, {station['name']}.")
            return f"[Station playing: {lead} Now playing {what} on {info.get('player')}.]"
        shuffled = ", shuffled" if info.get("shuffle") else ""
        return f"[Music playing: {what} on {info.get('player')}{shuffled}]"
    try:
        body = resp.json()
        detail = body.get("detail", "")
    except Exception:
        body, detail = {}, resp.text[:200]
    if turn is not None and turn.speakers_listed and isinstance(body, dict) and body.get("player_refused"):
        # Not on the speaker list (M56): the first refusal in a turn goes
        # back to the model with the list; the second ends the turn on it.
        turn.refusals += 1
        emit("music_player_refused", refusals=turn.refusals, ended=turn.refusals > 1, cause="not_listed")
        if turn.refusals == 1:
            turn.closing = f"I couldn't play that. {detail}"
            return ToolResult(f"[Speaker not on the list: {detail}]\n{PLAYER_REFUSED_RETRY}",
                              continue_turn=True)
    return _play_failed(detail)


async def _tool_control_music(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    action = (args.get("action") or "").strip()
    if not action:
        return failure("[control_music error: action is required]")
    payload: dict = {"action": action}
    if args.get("player"):
        payload["player"] = args["player"]
    o = origin.current.get()           # the satellite that heard the request (origin.py)
    if o:
        if o.device_id:
            payload["origin_device"] = o.device_id
        if o.area:
            payload["origin_area"] = o.area
    resp = await client.post(f"{TOOL_SERVICE_URL}/music/control", json=payload)
    if resp.status_code == 200:
        return f"[Music control: {resp.json().get('detail', 'Done.')}]"
    try:
        detail = resp.json().get("detail", "")
    except Exception:
        detail = resp.text[:200]
    return failure(
        f"[Could not control music: {detail}]\n"
        "The action FAILED — tell the user it failed and why. "
        "Do NOT claim it worked. Do NOT call control_music again."
    )


async def _tool_rate_music(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    thumb = (args.get("thumb") or "").strip().lower()
    if thumb not in ("up", "down"):
        return failure("[rate_music error: thumb must be 'up' or 'down']")
    payload: dict = {"thumb": thumb}
    if args.get("player"):
        payload["player"] = args["player"]
    o = origin.current.get()           # the satellite that heard the request (origin.py)
    if o:
        if o.device_id:
            payload["origin_device"] = o.device_id
        if o.area:
            payload["origin_area"] = o.area
    resp = await client.post(f"{TOOL_SERVICE_URL}/music/rate", json=payload)
    if resp.status_code == 200:
        return f"[Music rated: {resp.json().get('detail', 'Done.')}]"
    try:
        detail = resp.json().get("detail", "")
    except Exception:
        detail = resp.text[:200]
    return failure(
        f"[Could not rate music: {detail}]\n"
        "The rating FAILED — tell the user it failed and why. "
        "Do NOT claim it was recorded. Do NOT call rate_music again."
    )


async def _tool_remember_music_preference(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    payload: dict = {"action": (args.get("action") or "").strip().lower(),
                     "value": (args.get("value") or "").strip()}
    if args.get("meaning"):
        payload["meaning"] = [m.strip() for m in str(args["meaning"]).split(",") if m.strip()]
    resp = await client.post(f"{TOOL_SERVICE_URL}/music/taste", json=payload)
    if resp.status_code == 200:
        return f"[Music taste: {resp.json().get('detail', 'Saved.')}]"
    try:
        detail = resp.json().get("detail", "")
    except Exception:
        detail = resp.text[:200]
    return failure(
        f"[Could not save music taste: {detail}]\n"
        "Saving FAILED — tell the user it failed and why. Do NOT claim it was saved."
    )


REFRESH_DONE = ("synced", "timeout", "dry_run")


def _refresh_names(names: list[str]) -> str:
    return "; ".join(names) if names else "none"


def refresh_text(got: dict) -> str:
    """The model's view of a /music/refresh answer: one short block."""
    outcome = got.get("outcome")
    if outcome not in REFRESH_DONE:
        return f"[No refresh: {got.get('reason') or outcome}.]"
    what = " and ".join(f"{t['provider']} {'radio stations' if t['media_type'] == 'radio' else 'playlists'}"
                        for t in got.get("targets") or [])
    st, pl = got.get("stations") or {}, got.get("playlists") or {}
    secs = f"{(got.get('ms') or 0) / 1000:.1f} s"
    head = {"synced": f"Refreshed {what} in {secs}.",
            "timeout": f"Refreshed {what}; Music Assistant had not finished after {secs}, "
                       "so these are the lists as it had them then.",
            "dry_run": f"Dry run: would have refreshed {what}; nothing was sent to Music "
                       f"Assistant ({secs}). The lists as they are:"}[outcome]
    return (f"[{head} Stations added: {_refresh_names(st.get('added') or [])}. "
            f"Playlists added: {_refresh_names(pl.get('added') or [])}. "
            f"Now {_count(st.get('count', 0), 'station')} and {_count(pl.get('count', 0), 'playlist')}.]")


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


async def _tool_refresh_music_library(client: httpx.AsyncClient, args: dict,
                                      turn: "Turn | None" = None) -> str | ToolResult:
    """POST /music/refresh, once per run (M61-step4): a second call in the
    run's Turn answers from the first and sends nothing."""
    if turn is not None and turn.refreshed is not None:
        first = turn.refreshed
        text = ("[No refresh: the stations and playlists were already refreshed in this request; "
                "the first result stands.]" if first in REFRESH_DONE else
                f"[No refresh: refresh_music_library was already called in this request ({first}).]")
        return ToolResult(text, outcome="once_per_request")
    if turn is not None:
        turn.refreshed = "error"
    resp = await client.post(f"{TOOL_SERVICE_URL}/music/refresh")
    if resp.status_code != 200:
        try:
            detail = resp.json().get("detail") or resp.text[:200]
        except ValueError:
            detail = resp.text[:200]
        return ToolResult(f"[refresh_music_library error: HTTP {resp.status_code}: {detail}]",
                          failed=True, outcome="error")
    got = resp.json()
    outcome = str(got.get("outcome") or "unknown")
    if turn is not None:
        turn.refreshed = outcome
    if outcome == "failed":
        return ToolResult(f"[refresh_music_library error: {got.get('cause') or 'no cause given'}]",
                          failed=True, outcome=outcome)
    return ToolResult(refresh_text(got), outcome=outcome)


async def _tool_now_playing(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    payload: dict = {}
    if args.get("player"):
        payload["player"] = args["player"]
    o = origin.current.get()
    if o:
        if o.device_id:
            payload["origin_device"] = o.device_id
        if o.area:
            payload["origin_area"] = o.area
    resp = await client.post(f"{TOOL_SERVICE_URL}/music/now_playing", json=payload)
    if resp.status_code == 200:
        return f"[Now playing: {resp.json().get('detail', 'Unknown.')}]"
    try:
        detail = resp.json().get("detail", "")
    except Exception:
        detail = resp.text[:200]
    return failure(
        f"[Could not read the player: {detail}]\n"
        "Tell the user you couldn't tell what's playing and why. Do NOT guess a song."
    )


async def _tool_remote_exec(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    command = (args.get("command") or "").strip()
    if not command:
        return failure("[remote_exec error: command is required]")
    host = args.get("host") or "magicmirror"
    resp = await client.post(f"{TOOL_SERVICE_URL}/ops/exec",
                             json={"host": host, "command": command})
    if resp.status_code == 200:
        info = resp.json()
        out = info.get("output", "").strip() or "(no output)"
        return (f"[remote_exec on {host}: `{command}` exit={info.get('exit_code')}]\n"
                f"{out}")
    detail = _fail(f"remote_exec on {host}", resp)
    # A refusal (422) is a normal outcome the model should adapt to, not a
    # hard failure — tell it plainly so it picks a read-only alternative.
    if resp.status_code == 422:
        return failure(f"{detail.text}\nThat command was refused (read-only mode). Try a "
                       "read-only command instead, or tell the user it can't be done "
                       "without a change they'd need to approve.")
    return detail


async def _tool_http_check(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    """Reachability probe (sprint M5). tool_service makes the request and
    never returns a body; this only formats the result."""
    url = (args.get("url") or "").strip()
    if not url:
        return failure("[http_check error: url is required]")
    resp = await client.get(f"{TOOL_SERVICE_URL}/http_check", params={"url": url})
    if resp.status_code != 200:
        return _fail(f"http_check {url}", resp)
    r = resp.json()
    hops = "".join(f"\n  redirect: {h['url']} -> HTTP {h['status']} -> {h['location']}"
                   for h in r.get("redirects") or [])
    if not r.get("ok"):
        return failure(f"[http_check {url}: FAILED ({r.get('cause', 'error')}) after "
                       f"{r.get('elapsed_ms')} ms: {r.get('error', 'unknown error')}]{hops}")
    hdrs = ", ".join(f"{k}: {v}" for k, v in (r.get("headers") or {}).items()) or "none"
    note = f"\n  note: {r['note']}" if r.get("note") else ""
    return (f"[http_check {url}: HTTP {r.get('status')} in {r.get('elapsed_ms')} ms; "
            f"final URL {r.get('final_url')}; headers: {hdrs}]{hops}{note}")


# Spoken when update_magicmirror is called on a turn whose user sentence is
# not the pinned one (sprint M4b). Fixed text: it tells the user exactly
# what to say, and nothing a model wrote can change it.
MM_UPDATE_REFUSAL = 'To update the magic mirror, say "update the magic mirror".'


async def _tool_update_magicmirror(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    # The update runs only when the user's own words for this turn contain
    # the pinned sentence (routing.asks_for_mirror_update). origin.said is
    # set once per request by main._run_pipeline from the transport's user
    # text; tool arguments, tool output, fetched pages and history never
    # reach it. A model reaching this tool any other way (the coordinator
    # via ask_home, an escalation, text on a fetched page) is refused here,
    # before any request leaves the orchestrator.
    said = origin.said.get()
    if not routing.asks_for_mirror_update(said):
        emit("mm_update_refused", said=telemetry.text(said or "", 80))
        telemetry.current().set(**{"kronk.mm_update.refused": True})
        return f"[Magic mirror update refused: {MM_UPDATE_REFUSAL}]"
    resp = await client.post(f"{TOOL_SERVICE_URL}/magicmirror/update")
    if resp.status_code == 200:
        info = resp.json()
        return f"[Magic mirror update started: {info.get('message', 'in progress')}]"
    try:
        detail = resp.json().get("detail", "")
    except Exception:
        detail = resp.text[:200]
    return failure(
        f"[Could not update the magic mirror: {detail}]\n"
        "The update did NOT start — tell the user it failed and why. "
        "Do NOT claim the mirror is updating. Do NOT call update_magicmirror again."
    )


# The news brief's own failure prose. Module constants so
# agents._terminal_speech recognises them by the same text (one source).
NEWS_REFRESH_FAILED = "I couldn't fetch fresh news "
NEWS_UNAVAILABLE = "The news brief isn't available right now — "


async def _tool_news_brief(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    """Terminal on the coordinator — the returned text is delivered to the
    user verbatim (both success and failure must read as finished prose,
    never as instructions to a model)."""
    refresh_note = ""
    if args.get("refresh"):
        # On-demand regeneration; a failed refresh falls through to the
        # cached brief but says so — the header's timestamp keeps the
        # staleness visible either way.
        try:
            r = await client.post(f"{TOOL_SERVICE_URL}/news/refresh")
            if r.status_code != 200:
                try:
                    cause = r.json().get("detail", "")[:150]
                except Exception:
                    cause = r.text[:150]
                refresh_note = (NEWS_REFRESH_FAILED +
                                f"({cause or 'refresh failed'}) — here's the "
                                "latest brief I have.\n\n")
        except Exception as e:
            refresh_note = (NEWS_REFRESH_FAILED +
                            f"({str(e)[:100]}) — here's the latest brief I "
                            "have.\n\n")
    resp = await client.get(f"{TOOL_SERVICE_URL}/news/brief")
    if resp.status_code != 200:
        try:
            detail = resp.json().get("detail", "")
        except Exception:
            detail = resp.text[:200]
        return failure(NEWS_UNAVAILABLE +
                       f"{detail or 'the generator has not produced one yet'}. "
                       "Ask me to research the news live if you need it sooner.")
    d = resp.json()
    return (f"{refresh_note}{d['edition'].capitalize()} news brief, "
            f"generated {d['generated_at_local']}:\n\n{d['brief']}")


# ── The AI-artist review's tools (work item M58) ──────────────────────────────

async def _tool_musicbrainz_lookup(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    params = {k: str(args[k]).strip() for k in ("mbid", "name") if str(args.get(k) or "").strip()}
    if not params:
        return failure("[musicbrainz_lookup needs an mbid or a name]")
    resp = await client.get(f"{TOOL_SERVICE_URL}/ai_artists/musicbrainz", params=params)
    if resp.status_code == 200:
        return resp.json()["text"]
    return _fail("MusicBrainz lookup", resp)


VERDICT_CHOICES = ("likely_ai", "unsure", "human")
VERDICT_RECORDED = "Verdict recorded: "


# Set by the nightly AI-artist review (ai_artist_review.run_agent) for the
# artist in hand: given record_verdict's arguments, a sentence saying why
# the verdict's evidence is refused, or None. It needs the fact sheet and
# the run's tool results, which this module does not see. Unset (any other
# caller): only the shape and URL checks below apply.
verdict_rule: ContextVar[Callable[[dict], str | None] | None] = ContextVar("kronk_verdict_rule", default=None)


def _str_list(v) -> list[str] | None:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        return None
    return [x.strip() for x in v if x.strip()]


def is_url(s: str) -> bool:
    """One http(s) URL and nothing else: no space, something after the scheme."""
    s = s.strip()
    scheme = next((p for p in ("http://", "https://") if s.lower().startswith(p)), None)
    return scheme is not None and len(s) > len(scheme) and not any(c.isspace() for c in s)


def not_urls(sources: list[str]) -> list[str]:
    """The entries of `sources` that are not a single http(s) URL (M58 fix
    round 1: the dev night's model wrote prose such as "no MusicBrainz
    entry" as a source)."""
    return [s for s in sources if not is_url(s)]


async def _tool_record_verdict(client: httpx.AsyncClient, args: dict) -> str | ToolResult:
    """Checks the verdict's shape in code (review B6 point 1) and records
    nothing itself: the nightly run reads the call's arguments from
    agents.tool_log and runs the verdict check on them. A malformed call,
    a source that is not a URL, or (under the nightly run's verdict_rule) a
    likely_ai verdict with no positive evidence goes back to the model for
    another round."""
    verdict, reasons, sources = args.get("verdict"), _str_list(args.get("reasons")), _str_list(args.get("sources"))
    problems = []
    if verdict not in VERDICT_CHOICES:
        problems.append(f"verdict must be one of {', '.join(VERDICT_CHOICES)}")
    if reasons is None or not 1 <= len(reasons) <= 5:
        problems.append("reasons must be a list of one to five strings")
    if sources is None:
        problems.append("sources must be a list of URL strings (empty when none)")
    elif prose := not_urls(sources):
        problems.append("every source must be one http(s) URL copied from the fact sheet or a tool result, "
                        f"not words ({json.dumps(prose[0][:120])}); put what you mean in reasons")
    if not problems and (rule := verdict_rule.get()) is not None:
        if problem := rule({"verdict": verdict, "reasons": reasons, "sources": sources}):
            problems.append(problem)
    if problems:
        return ToolResult(f"[record_verdict refused: {'; '.join(problems)}. Call it again.]",
                          failed=True, continue_turn=True)
    return f"{VERDICT_RECORDED}{verdict}"


_HANDLERS = {
    "get_weather":          _tool_get_weather,
    "web_search":           _tool_web_search,
    "fetch_url":            _tool_fetch_url,
    "shopping_list_view":   _tool_shopping_list_view,
    "shopping_list_add":    _tool_shopping_list_add,
    "shopping_list_remove": _tool_shopping_list_remove,
    "shopping_list_clear":  _tool_shopping_list_clear,
    "get_kronk_context":    _tool_get_kronk_context,
    "generate_diagram":     _tool_generate_diagram,
    "query_hottub":         _tool_query_hottub,
    "solar_status":         _tool_solar_status,
    "solar_detail":         _tool_solar_detail,
    "solar_energy":         _tool_solar_energy,
    "play_music":           _tool_play_music,
    "control_music":        _tool_control_music,
    "rate_music":           _tool_rate_music,
    "remember_music_preference": _tool_remember_music_preference,
    "now_playing":          _tool_now_playing,
    "refresh_music_library": _tool_refresh_music_library,
    "update_magicmirror":   _tool_update_magicmirror,
    "remote_exec":          _tool_remote_exec,
    "http_check":           _tool_http_check,
    "news_brief":           _tool_news_brief,
    "musicbrainz_lookup":   _tool_musicbrainz_lookup,
    "record_verdict":       _tool_record_verdict,
}


# Tools that change nothing anywhere (sprint M9 step 4). A request stopped
# at its voice deadline after calling any other tool says the request may
# still go through (errors.deadline_text); a tool missing from this set is
# treated as one that acts, which is the safe side. news_brief is not here:
# with refresh=true it starts a regeneration in tool_service that carries
# on after the request is stopped (M9-e2e B1).
READ_ONLY_TOOLS = frozenset({
    "get_weather", "web_search", "fetch_url", "shopping_list_view",
    "get_kronk_context", "query_hottub", "solar_status", "solar_detail",
    "solar_energy", "now_playing", "http_check",
    # M58: a MusicBrainz read; a verdict the run, not the tool, writes.
    "musicbrainz_lookup", "record_verdict",
})


# Handlers that take the run's Turn (M43; refresh_music_library's once per
# request, M61-step4). Every other handler is (client, args).
TAKES_TURN = frozenset({"play_music", "refresh_music_library"})


async def execute(name: str, args: dict, turn: Turn | None = None) -> ToolResult:
    """Execute a named tool: its text for the model's context, and whether
    it failed — as the handler reported it, or because it raised or does
    not exist. `turn` is the agent run's Turn (M43); None outside one."""
    handler = _HANDLERS.get(name)
    if handler is None:
        return failure(f"[Unknown tool: {name}]")
    # Recorded before the call: if the request is stopped while the call is
    # in flight, the call may still take effect (run_state, sprint M9).
    run_state.note_tool_sent(name)
    try:
        timeout = config_loader.current().tuning.tool_timeouts.for_tool(name)
        async with httpx.AsyncClient(timeout=timeout) as client:
            out = await (handler(client, args, turn) if name in TAKES_TURN else handler(client, args))
    except Exception as e:
        emit("tool_error", tool=name, error=str(e))
        logger.warning("Tool %s failed: %s", name, e)
        return failure(f"[Tool {name} error: {e}]")
    return out if isinstance(out, ToolResult) else ToolResult(out)
