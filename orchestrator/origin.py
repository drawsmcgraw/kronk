"""Where a request came from — the voice satellite that heard it.

HA stamps one tagged line onto the system prompt it sends every voice
request (the Ollama conversation instructions are a Jinja template with
`llm_context.device_id` in scope — docs/plans/VOICE_MUSIC_ORIGIN_KRONK_PLAN.md):

    [kronk-origin] device=<HA device id> area=<area name>

The shim reads that line (and still discards the rest of HA's system
prompt — Kronk owns its persona). The origin is then held in a
request-scoped ContextVar for the duration of `_run_pipeline`, so the
coordinator → ask_home → home agent → tools.execute chain reaches
`play_music` without a new parameter at every hop. One producer, one
consumer, three async layers apart; asyncio copies the context per task,
so concurrent requests cannot see each other's origin (tests/test_origin.py).

Requests without the stamp (web UI, OpenAI shim, other clients) carry
None and behave as before.

One more producer, on the speech mount only (work item M56, fix round 1):
the Kronk music blueprint's hand-off (conversation.process) carries no
device id, so the blueprint writes where the request was heard into the
words, at the very end (`kronk_text`, ha/blueprints/mass_assist_kronk.yaml):
" in the <room>" (an HA area holding a player) or " on the <the satellite's
own player>". `handoff_clause` recognises exactly those shapes against the
live speaker list, takes the clause off the user's sentence, and returns it
as this request's origin: `area` for the room, `player` for the own player,
`clause` the words taken off. A request that carries a stamp is never read
this way.

Two more request-scoped values live here for the same reason: `said` (the
user's own words for this turn) and `voice` (the request came in on the
speech mount).
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Origin:
    device_id: str | None   # HA device id of the satellite that heard the request
    area: str | None        # its HA area name, if it has one
    # Work item M56 fix round 1: read from the blueprint hand-off's appended
    # clause, not a stamp (handoff_clause). `player` is the satellite's own
    # Music Assistant player, named by " on the <player>"; area is then None.
    # `clause` is the words taken off the text (" in the Kitchen"), so the
    # request event and the trace keep the text as it arrived.
    player: str | None = None
    clause: str | None = None

    @property
    def handoff(self) -> bool:
        return self.clause is not None


current: ContextVar[Origin | None] = ContextVar("kronk_origin", default=None)

# The user's own words for this request, set by _run_pipeline for every
# transport. play_music forwards them so tool_service can read facts the
# model drops when it builds the call — "radio", the whole station name
# (INVESTIGATION_2026-11-07_ma_pandora_and_ui.md).
said: ContextVar[str | None] = ContextVar("kronk_said", default=None)

# True while the request that arrived on the speech mount (/voice/api/chat)
# runs; False for /message, /api/chat and /v1/chat/completions. The mount
# decides it (main.ollama_chat_voice is the only caller that passes
# voice=True) and _run_pipeline holds it here for the whole run, beside
# `said`. Never derived from request content: no field, header or message
# text can set it. The one answer to "will this be spoken?" inside the
# pipeline: errors.style_for() keys the friendly error style on it, and
# later voice-only behaviour (sentence streaming, sprint M8; M14) reads it
# here rather than adding a second flag. Sprint M2.
voice: ContextVar[bool] = ContextVar("kronk_voice", default=False)

_STAMP = re.compile(r"\[kronk-origin\]\s*device=(?P<device>\S*)\s*area=(?P<area>[^\n]*)")


def _clean(v: str | None) -> str | None:
    v = (v or "").strip()
    return None if v in ("", "None", "none") else v


def parse(text: str | None) -> Origin | None:
    """The origin stamped in `text`, or None if absent or empty."""
    if not text:
        return None
    m = _STAMP.search(text)
    if not m:
        return None
    o = Origin(device_id=_clean(m.group("device")), area=_clean(m.group("area")))
    return o if (o.device_id or o.area) else None


def from_messages(messages) -> Origin | None:
    """First stamp found in the system messages of a chat request.
    Accepts dicts or objects with .role/.content."""
    for m in messages or []:
        role = m.get("role") if isinstance(m, dict) else getattr(m, "role", None)
        if role != "system":
            continue
        content = m.get("content") if isinstance(m, dict) else getattr(m, "content", None)
        o = parse(content)
        if o:
            return o
    return None


_CLAUSES = (" in the ", " on the ")


def may_hold_clause(text: str | None) -> bool:
    """Cheap pre-check before the speaker list is read: the text holds
    " in the " or " on the "."""
    return bool(text) and any(c in text for c in _CLAUSES)


def handoff_clause(text: str, rooms, players) -> tuple[str, Origin] | None:
    """(the user's sentence, the heard origin) when `text` ends in exactly
    the clause the music blueprint appends, else None.

    `rooms`: the rooms that hold a Music Assistant player; `players`: every
    player's name (both from GET /music/players, the names HA renders into
    the clause). Exact, case and all, at the very end of the text, with a
    non-empty sentence before it: " in the <room>" gives the room, " on the
    <player>" the player. The longest name wins, so a room whose name ends
    in another's is read whole. Anything else, a lower-case "in the kitchen."
    the user said included, is not this clause."""
    if not may_hold_clause(text):
        return None
    hits = [(" in the " + r, Origin(None, r, clause=" in the " + r)) for r in rooms if r]
    hits += [(" on the " + p, Origin(None, None, player=p, clause=" on the " + p)) for p in players if p]
    for clause, heard in sorted(hits, key=lambda h: len(h[0]), reverse=True):
        if text.endswith(clause):
            sentence = text[:-len(clause)]
            if sentence.strip():
                return sentence, heard
    return None


def heard_line(o: "Origin | None") -> str | None:
    """The one fact line the music agent gets about where a hand-off was
    heard (after the speaker lists), or None for any other request."""
    if o is None or not o.handoff:
        return None
    if o.area:
        return f"This request was heard in the {o.area}."
    if o.player:
        return f"This request was heard by the {o.player}."
    return None


@contextmanager
def scope(origin: Origin | None):
    """Set the current origin for the enclosed block (sync or async code)."""
    token = current.set(origin)
    try:
        yield origin
    finally:
        current.reset(token)
