"""Sprint M21 step 1: byte-identical pins for everything the move touches.

The fixtures in tests/fixtures/m21/ were written ONCE, from the tree before
the move (commit recorded in tests/fixtures/m21/README.md), by running this
module as a script:

    tests/.venv/bin/python tests/test_m21_pins.py --write

The writer refuses to overwrite existing fixtures. Never regenerate them
from the new files: the point is that the rendering after the move equals
the rendering before it (criteria 13 and 14).

What is pinned:
  - prompts.json: the system message every agent and the coordinator
    receive, rendered by agents.run_stream in every variant the code can
    produce (error style debug/friendly/derived, voice and not, with and
    without an origin stamp, escalation offered or not, each system_extra
    block main.py builds, weather context present or absent, embedded
    conversation context or not), plus the coordinator and home prompts
    as main._run_pipeline assembles them end to end (direct, escalated,
    specialist failure in both styles, web UI local context). Stored as
    sha256 per variant, with the full text of the base variant per agent
    for readable diffs.
  - menus.json: the tool menu (the `tools` argument of the LLM call) each
    agent and the coordinator receive, with and without escalation.
  - values.json: every tuning value the move touches, as the code uses it.

The clock is frozen and LOCATION is fixed, so kronk_facts() is stable.

Work item M36 removed the embedded conversation context (the
"[Recent conversation context]" block at the end of the system text): a
pinned specialist now gets the earlier turns as chat messages. The
fixtures are not regenerated. Where the old code embedded turns (the
ctx=1 variants, and the home specialist's call in the pipeline scenarios,
which pass two earlier turns), the turns now go in as messages; this test
checks they arrive there, in order, then appends the old block, built
from them as the old code built it, to the rendered text before hashing.
So the pin still holds the whole system text, and proves the block's
removal is the only change M36 makes to it.

Work item M37 moved the time of day out of the system text: the date
stays in kronk_facts(), the time is a system message of its own just
before the request, and the weather block states its fetch time of day
in place of its age in minutes. The fixtures are not regenerated. This
test checks the time message is there, second to last, worded for the
frozen instant, then puts the old clock clause and the old weather age
back into the system text before hashing, so the pin still holds the
whole text and proves those two clauses are the only change M37 makes.

Work item M43 added the music agent. Fix round 1 gave home its
play_music back (docs/sprint/M43-criteria.md, rulings on test round 1,
F3), so home's prompt, description, tool names and terminal tools are
compared unchanged again. The fixtures are not regenerated (README: "Do
not regenerate"); the test states what is left of M43's delta and takes
it back out of the rendering before hashing, as M36 and M37 did:
  - the `music` agent (M43_NEW_AGENTS) is not in the pinned set; its
    prompt, menu and values are checked on their own in
    tests/test_m43_music_agent.py;
  - home's menu: play_music's definition gained `artist` and a new
    `query` description (M43; home's copy has no `pick`,
    tools.without_candidates); _pre_m43_tools puts the old definition
    back, taken from menus.json itself;
  - the coordinator's menu and tool names: ask_music is new;
    _pre_m43_tools and _pre_m43_values take it out.
The coordinator's system text, every other agent and every tuning value
are compared unchanged. docs/sprint/M43-fix1.md lists the keys whose
expected value M43 still changes.

Work item M48 widened ask_devops's description (the coordinator's menu):
the magic mirror clause "(uptime, status, logs)" now also names its
config.js and module settings such as the calendar
(docs/sprint/M48-criteria.md, rulings on the design review). The fixtures
are not regenerated; _pre_m48_tools puts the old clause back before
comparing, and fails if the description changed in any other way.

Work item M62 (the hand-back) changed the escalate tool's `note`
description, on every menu that offers escalate (one tool definition for
the pinned and the delegated run; docs/sprint/M62-criteria.md, ruling R2).
The fixtures are not regenerated; _pre_m62_tools puts the old description
back before comparing, and fails if escalate changed in any other way.

Work item M61-step2 took "playing music" out of home's menu description
(the coordinator's ask_home): home keeps "controlling music playback" and
plays exact names only, handing the rest back to the coordinator
(docs/sprint/M61-step2-criteria.md, scope 5). The fixtures are not
regenerated; _pre_m61s2_tools puts the old clause back before comparing,
and fails if ask_home's description changed in any other way. It also
retired the resolver's play_min_score and coverage_min (no score decides a
play): effective_values no longer reads them, and _pre_m61s2_values puts
their pinned values back, so every other value is compared unchanged.

Work item M61-step4 added refresh_music_library, the music agent's (not in
the pinned set), to TOOL_DEFINITIONS; like M58's tools it gains a timeout
(20 s, the code default), which _pre_m61s4_values takes back out.

Retargeted in M21 step 2 (criterion 20). What these pins hold is the
shipped defaults: the repo's config/ (tests/conftest.py points every test
at it) and the loaders' built-in defaults, which must equal it
(test_loader_defaults_equal_the_shipped_files). The services read a live
config directory outside the repo, edited on /settings; no edit there can
fail a test. A deliberate change of a shipped default changes config/, the
code default and these fixtures in one commit, with the reason.
"""
import asyncio
import hashlib
import itertools
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "m21"

if __name__ == "__main__":   # script mode: same import setup as conftest
    sys.path.insert(0, str(HERE.parent))
    sys.path.append(str(HERE.parent / "orchestrator"))
    import tests.conftest  # noqa: F401  (env defaults for the taste store)

os.environ.setdefault("LLM_SERVICE_URL", "http://fake-llm:8002")
os.environ.setdefault("TOOL_SERVICE_URL", "http://fake-tools:8003")

import pytest  # noqa: E402

import agents  # noqa: E402
import errors  # noqa: E402
import origin  # noqa: E402

# ── frozen inputs ────────────────────────────────────────────────────────────

# The instant the fixtures were written at: 2026-11-16 09:05 EST. Since M35
# kronk_facts() reads the instant through agents._utc_now and states it in
# the house's zone, so the freeze is that seam at the same instant in UTC.
# prompts.json is unchanged by M35, which is the proof the line's wording
# did not change.
_FROZEN = datetime(2026, 11, 16, 14, 5, 0, tzinfo=timezone.utc)


def _frozen_now():
    return _FROZEN


_WEATHER = {"age_s": 600, "fetched_at": _FROZEN.timestamp() - 600, "location": "Laurel, MD",
            "summary": "Today: sunny, high 61F, low 40F. Tomorrow: rain, high 55F."}


class _FakeWeatherClient:
    """httpx.AsyncClient stand-in for tool_service's /weather/cached."""
    available = True

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, *a, **kw):
        class R:
            pass
        r = R()
        if _FakeWeatherClient.available and url.endswith("/weather/cached"):
            r.status_code = 200
            r.json = lambda: dict(_WEATHER)
        else:
            r.status_code = 503
            r.json = lambda: {}
        return r


class _Capture:
    """llm.stream stand-in: records each call's messages and tools, answers
    with one token (or, when told, an error or an escalate call)."""

    def __init__(self):
        self.calls = []
        self.script = []    # per-call behaviour, popped in order; default "token"

    async def stream(self, messages, model, tools=None, **kw):
        # **kw: max_tokens, sent on the speech mount for talkie since M24;
        # the pinned prompts and tool menus do not include it.
        self.calls.append({"messages": json.loads(json.dumps(messages)),
                           "tools": json.loads(json.dumps(tools)) if tools else None})
        how = self.script.pop(0) if self.script else "token"
        if how == "error":
            raise RuntimeError("LiteLLM returned 500: pinned failure")
        if how == "escalate":
            yield {"tool_calls": [{"id": "c1", "function": {
                "name": "escalate", "arguments": {"note": "I have the kWh, not the rate."}}}]}
            yield {"usage": {}}
            return
        yield {"token": "ok"}
        yield {"usage": {}}


def _sha(text: str) -> str:
    # 128 bits of sha256: plenty to prove identity, half the fixture size.
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


# ── variants ─────────────────────────────────────────────────────────────────

def _extras() -> dict:
    """Every system_extra block main._run_pipeline builds, by name."""
    return {
        "none": None,
        "state_and_file": "[Kronk shared state]\nThe porch light is on.\n\n"
                          "[Attached file: notes.txt]\nBuy more coffee.",
        "failed_debug": errors.specialist_failed_block("home", "[home agent error: boom]", errors.DEBUG),
        "failed_friendly": errors.specialist_failed_block("home", "[home agent error: boom]", errors.FRIENDLY),
        "escalation_note": ("[The home specialist escalated this request back to you with the "
                            "note: \"I have the kWh, not the rate.\". Complete the FULL request: "
                            "delegate each part to the right ask_* specialist (ask_home still "
                            "answers its own domain), then combine the results into one answer.]"),
    }


_CONTEXT = [{"role": "user", "content": "what's on the list"},
            {"role": "assistant", "content": "Milk and eggs."}]
_ORIGIN = origin.Origin(device_id="abc123", area="Kitchen")


# ── work item M43's delta (module docstring) ─────────────────────────────────

M43_NEW_AGENTS = {"music"}


def _old_play_music_def() -> dict:
    return next(t for t in _load("menus.json")["home|esc=0"] if t["function"]["name"] == "play_music")


def _pre_m43_tools(menu):
    """A tool menu as it was before M43 (module docstring)."""
    if not menu:
        return menu
    menu = json.loads(json.dumps(menu))
    names = [t["function"]["name"] for t in menu]
    if "ask_music" in names:                                  # the coordinator
        menu = [t for t in menu if t["function"]["name"] != "ask_music"]
    if "play_music" in names:                                 # home
        i = names.index("play_music")
        props = menu[i]["function"]["parameters"]["properties"]
        assert "artist" in props and "pick" not in props
        menu[i] = _old_play_music_def()
    return menu


# ── work item M48's delta (module docstring) ─────────────────────────────────

M48_DEVOPS_BEFORE = "(uptime, status, logs)"
M48_DEVOPS_AFTER = "(uptime, status, logs, its config.js and module settings such as the calendar, and diagnosing why the mirror or one of its modules, such as the calendar or the weather, shows the wrong thing or misses something)"


def _pre_m48_tools(menu):
    """A tool menu with ask_devops's description as it was before M48."""
    if not menu:
        return menu
    menu = json.loads(json.dumps(menu))
    for t in menu:
        if t["function"]["name"] == "ask_devops":
            d = t["function"]["description"]
            assert d.count(M48_DEVOPS_AFTER) == 1, "ask_devops's description changed beyond M48"
            t["function"]["description"] = d.replace(M48_DEVOPS_AFTER, M48_DEVOPS_BEFORE)
    return menu


# ── work item M62's delta (module docstring) ─────────────────────────────────

M62_NOTE_BEFORE = "One sentence: what you CAN provide, and which part you cannot."
M62_NOTE_AFTER = ("One sentence: what you found, with any figures your tools returned, "
                  "and the part of the request you cannot do.")


def _pre_m62_tools(menu):
    """A tool menu with escalate's note description as it was before M62."""
    if not menu:
        return menu
    menu = json.loads(json.dumps(menu))
    for t in menu:
        if t["function"]["name"] == "escalate":
            note = t["function"]["parameters"]["properties"]["note"]
            assert note["description"] == M62_NOTE_AFTER, "escalate's note changed beyond M62"
            note["description"] = M62_NOTE_BEFORE
    return menu


# ── work item M61-step2's delta (module docstring) ──────────────────────────

M61S2_HOME_BEFORE = "playing music and controlling playback (stop, pause, resume, skip, volume)"
M61S2_HOME_AFTER = "controlling music playback (stop, pause, resume, skip, volume)"
# The two resolver values it retired, as values.json pins them.
M61S2_RETIRED_VALUES = {"music_resolve.play_min_score": 0.75, "music_resolve.coverage_min": 0.8}


def _pre_m61s2_tools(menu):
    """A tool menu with ask_home's description as it was before M61-step2."""
    if not menu:
        return menu
    menu = json.loads(json.dumps(menu))
    for t in menu:
        if t["function"]["name"] == "ask_home":
            d = t["function"]["description"]
            assert d.count(M61S2_HOME_AFTER) == 1, "ask_home's description changed beyond M61-step2"
            t["function"]["description"] = d.replace(M61S2_HOME_AFTER, M61S2_HOME_BEFORE)
    return menu


def _pre_m61s2_values(v: dict) -> dict:
    v = dict(v)
    assert not set(M61S2_RETIRED_VALUES) & set(v)
    v.update(M61S2_RETIRED_VALUES)
    return v


# ── work item M61-step4's delta (module docstring) ──────────────────────────

M61S4_NEW_TOOLS = {"refresh_music_library"}


def _pre_m61s4_values(v: dict) -> dict:
    v = dict(v)
    assert M61S4_NEW_TOOLS <= set(v["tools.timeout_s"])
    v["tools.timeout_s"] = {k: t for k, t in v["tools.timeout_s"].items() if k not in M61S4_NEW_TOOLS}
    return v


def _pinned_tools(menu):
    """A tool menu with every stated delta (M43, M48, M62, M61-step2) taken back out."""
    return _pre_m61s2_tools(_pre_m62_tools(_pre_m48_tools(_pre_m43_tools(menu))))


# ── work item M58's delta ────────────────────────────────────────────────────
# The artist_check agent (the nightly AI-artist review) is new and batch-only:
# not in the pinned set, never on the coordinator's menu (checked in
# tests/test_m58_ai_artists.py). Its two tools, musicbrainz_lookup and
# record_verdict, are new in TOOL_DEFINITIONS and gain a timeout each.

M58_NEW_AGENTS = {"artist_check"}
M58_NEW_TOOLS = {"musicbrainz_lookup", "record_verdict"}


def _pre_m43_values(v: dict) -> dict:
    v = dict(v)
    assert "ask_music" in v["agent.coordinator.tool_names"]
    v["agent.coordinator.tool_names"] = [n for n in v["agent.coordinator.tool_names"] if n != "ask_music"]
    assert M58_NEW_TOOLS <= set(v["tools.timeout_s"])
    v["tools.timeout_s"] = {k: t for k, t in v["tools.timeout_s"].items() if k not in M58_NEW_TOOLS}
    return v


def _all_agents():
    """The pinned agents: every registry agent but M43's and M58's new ones, and the coordinator."""
    return ([a for a in agents.AGENTS.values() if a.name not in M43_NEW_AGENTS | M58_NEW_AGENTS]
            + [agents.COORDINATOR])


# The frozen instant as M37 states it, and as the text said it before M37.
_TIME_MESSAGE = {"role": "system", "content": "[The local time is 9:05 AM EST.]"}
_DATE_NOW = "- Today is Monday, November 16, 2026.\n"
_DATE_BEFORE = "- Today is Monday, November 16, 2026; the local time is 9:05 AM EST.\n"
_WX_NOW = "fetched at 8:55 AM EST — "
_WX_BEFORE = "fetched 10 minutes ago — "


def _pre_m37(call: dict) -> str:
    """The system text with the pre-M37 clock clause and weather age put
    back, after checking the time message is second to last (M37)."""
    msgs = call["messages"]
    assert msgs[-2] == _TIME_MESSAGE, "the time message goes just before the request (M37)"
    assert msgs[-1]["role"] == "user"
    text = msgs[0]["content"]
    assert text.count(_DATE_NOW) == 1 and "local time" not in text
    text = text.replace(_DATE_NOW, _DATE_BEFORE)
    assert text.count(_WX_NOW) <= 1 and "minutes ago" not in text
    return text.replace(_WX_NOW, _WX_BEFORE)


def _with_old_context_block(call: dict, turns: list[dict]) -> str:
    """The system text with the pre-M36 context block put back, after
    checking the turns came as chat messages between system and the time
    message (M37) before the task."""
    msgs = call["messages"]
    assert msgs[1:-2] == turns, "earlier turns must arrive as chat messages (M36)"
    lines = [f"{m['role'].upper()}: {m['content']}" for m in turns if m.get("content")]
    return _pre_m37(call) + "\n\n[Recent conversation context]\n" + "\n".join(lines)


async def _render_one(cap, agent, *, style, voice, stamp, escalation, extra, weather, context):
    _FakeWeatherClient.available = weather
    tok_v = origin.voice.set(voice)
    try:
        with origin.scope(_ORIGIN if stamp else None):
            n = len(cap.calls)
            async for _ in agents.run_stream(
                agent, "pinned task", [],
                history_messages=list(_CONTEXT) if context else None,
                system_extra=extra, error_style=style, allow_escalation=escalation,
            ):
                pass
    finally:
        origin.voice.reset(tok_v)
    call = cap.calls[n]
    if context:
        return _with_old_context_block(call, _CONTEXT), _pinned_tools(call["tools"])
    assert call["messages"][1:-2] == []
    return _pre_m37(call), _pinned_tools(call["tools"])


async def _render_direct() -> tuple[dict, dict, dict]:
    """(variant -> sha, agent -> base text, menus) via agents.run_stream."""
    cap = _Capture()
    shas, base, menus = {}, {}, {}
    extras = _extras()
    with patch("agents.llm.stream", new=cap.stream), \
         patch("agents.metrics.record", new=lambda **kw: None), \
         patch("agents.httpx.AsyncClient", new=_FakeWeatherClient), \
         patch.object(agents, "_utc_now", _frozen_now), \
         patch.dict(os.environ, {"LOCATION": "Laurel, MD", "KRONK_TZ": "America/New_York"}):
        for agent in _all_agents():
            for style, voice, stamp, esc, (ename, extra), weather, ctx in itertools.product(
                    ("debug", "friendly", None), (False, True), (False, True), (False, True),
                    extras.items(), (False, True), (False, True)):
                text, tools = await _render_one(
                    cap, agent, style=style, voice=voice, stamp=stamp, escalation=esc,
                    extra=extra, weather=weather, context=ctx)
                key = (f"{agent.name}|style={style}|voice={int(voice)}|origin={int(stamp)}"
                       f"|esc={int(esc)}|extra={ename}|wx={int(weather)}|ctx={int(ctx)}")
                shas[key] = _sha(text)
                if (style, voice, stamp, esc, ename, weather, ctx) == \
                        ("debug", False, False, False, "none", False, False):
                    base[agent.name] = text
                if style == "debug" and not voice and not stamp and ename == "none" \
                        and not weather and not ctx:
                    menus[f"{agent.name}|esc={int(esc)}"] = tools
    return shas, base, menus


_PIPELINE_HISTORY = [{"role": "user", "content": "earlier"},
                     {"role": "assistant", "content": "earlier reply"}]

# Where _render_pipeline found the spoken-reply line (sprint M8).
SPOKEN_LINE_SEEN: list[str] = []


async def _render_pipeline(tmp_state: Path) -> dict:
    """System prompts as main._run_pipeline assembles them, in call order."""
    import main
    out = {}
    scenarios = [
        # name, route, voice, stamp, local_context, llm script
        ("direct", "direct", False, False, False, []),
        ("direct_voice_origin", "direct", True, True, False, []),
        ("direct_webui_local", "direct", False, False, True, []),
        ("home_ok", "home", False, False, False, []),
        ("home_ok_voice_origin", "home", True, True, False, []),
        ("home_escalated", "home", False, False, False, ["escalate"]),
        ("home_failed_debug", "home", False, False, False, ["error"]),
        ("home_failed_friendly_voice", "home", True, True, False, ["error"]),
    ]
    tmp_state.write_text("The porch light is on.\n")

    async def run(route, voice, stamp, local, script):
        cap = _Capture()
        cap.script = list(script)

        async def classify(text, history):
            return route

        with patch("agents.llm.stream", new=cap.stream), \
             patch("agents.metrics.record", new=lambda **kw: None), \
             patch("agents.httpx.AsyncClient", new=_FakeWeatherClient), \
             patch.object(agents, "_utc_now", _frozen_now), \
             patch.dict(os.environ, {"LOCATION": "Laurel, MD", "KRONK_TZ": "America/New_York"}), \
             patch.object(main.routing, "classify", new=classify), \
             patch.object(main, "STATE_FILE", tmp_state), \
             patch.object(main, "file_contexts", [{"name": "notes.txt", "content": "Buy more coffee.", "tokens": 4}]), \
             patch.object(main, "new_request_id", new=lambda: "pinrid"):
            _FakeWeatherClient.available = True
            with origin.scope(_ORIGIN if stamp else None):
                async for _ in main._run_pipeline(
                    "pinned task", list(_PIPELINE_HISTORY),
                    said="pinned task", voice=voice, transport="pin",
                    pipeline_name="pipeline.pin", include_local_context=local):
                    pass
        return cap.calls

    import config_loader
    spoken = "\n\n" + config_loader.SPOKEN_REPLY_DEFAULT
    for name, route, voice, stamp, local, script in scenarios:
        calls = await run(route, voice, stamp, local, script)
        out[f"pipeline|{name}|calls"] = len(calls)
        for i, c in enumerate(calls):
            if route != "direct" and i == 0:
                # The pinned specialist: before M36 its turns were embedded.
                text = _with_old_context_block(c, _PIPELINE_HISTORY)
            else:
                assert c["messages"][1:-2] == _PIPELINE_HISTORY
                text = _pre_m37(c)
            # Sprint M8: on the speech mount the coordinator's system text
            # gains one last block, the spoken-reply line (config/voice.yaml).
            # Everything before it must still match the pin, so the line is
            # cut off here and where it appeared is recorded for
            # test_spoken_reply_line_is_exactly_where_expected.
            if text.endswith(spoken):
                text = text[: -len(spoken)]
                SPOKEN_LINE_SEEN.append(f"{name}|call={i}")
            out[f"pipeline|{name}|call={i}"] = _sha(text)
            out[f"pipeline|{name}|call={i}|tools"] = _sha(json.dumps(_pinned_tools(c["tools"]), sort_keys=True))
    return out


def render_prompts(tmp_dir: Path) -> dict:
    shas, base, menus = asyncio.run(_render_direct())
    shas.update(asyncio.run(_render_pipeline(tmp_dir / "kronk_state.md")))
    return {"variants": shas, "base_text": base}, menus


# ── tuning values in effect ──────────────────────────────────────────────────
# How each value is READ changes as it moves (constant → config); the
# expected numbers in values.json do not. Each accessor reads the value the
# way the running code does.

def effective_values() -> dict:
    import tools
    from tool_service import main as ts
    from tool_service import music_resolve as mr

    v = {}
    for a in _all_agents():
        v[f"agent.{a.name}.max_rounds"] = a.max_rounds
        v[f"agent.{a.name}.terminal_tools"] = sorted(a.terminal_tools)
        v[f"agent.{a.name}.tool_names"] = list(a.tool_names)
    v["agents.repeat_tool_nudge_at"] = \
        agents.config_loader.current().tuning.agent_loop.repeat_tool_nudge_at
    v["agents.weather_ctx_max_age_s"] = \
        agents.config_loader.current().tuning.weather_context.max_age_s
    names = sorted(d["function"]["name"] for d in tools.TOOL_DEFINITIONS)
    timeouts = tools.config_loader.current().tuning.tool_timeouts
    v["tools.timeout_s"] = {n: timeouts.for_tool(n) for n in names}
    v["tools.timeout_default_s"] = timeouts.default_s
    v["tool_service.music_verify_timeout_s"] = ts.config_loader.current().music.verify.timeout_s
    r = mr.policy()
    v["tool_service.resolve_hint_min_score"] = r.hint_min_score
    v["music_resolve.provider_bonus"] = r.provider_bonus
    v["music_resolve.library_bonus"] = r.library_bonus
    v["music_resolve.type_bonus"] = r.type_bonus.model_dump()
    return v


# ── the tests ────────────────────────────────────────────────────────────────

def _load(name):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    return render_prompts(tmp_path_factory.mktemp("m21pins"))


def test_fixtures_exist():
    for f in ("prompts.json", "menus.json", "values.json"):
        assert (FIXTURES / f).is_file(), f"missing pinned fixture {f}"


def test_base_prompt_text_is_byte_identical(rendered):
    want = _load("prompts.json")["base_text"]
    got = rendered[0]["base_text"]
    assert sorted(got) == sorted(want)
    for name in want:
        assert got[name] == want[name], f"{name}: rendered system prompt changed"


def test_every_prompt_variant_is_byte_identical(rendered):
    want = _load("prompts.json")["variants"]
    got = rendered[0]["variants"]
    assert sorted(got) == sorted(want), "the set of variants changed"
    changed = [k for k in want if got[k] != want[k]]
    assert not changed, f"{len(changed)} variants changed, e.g. {changed[:5]}"


def test_spoken_reply_line_is_exactly_where_expected(rendered):
    """Sprint M8: the spoken-reply line ends the coordinator's system text on
    the speech mount (the voice scenarios that reach the coordinator) and
    nowhere else; with it cut off, those variants equal the pin above."""
    assert sorted(set(SPOKEN_LINE_SEEN)) == [
        "direct_voice_origin|call=0", "home_failed_friendly_voice|call=1"]


def test_tool_menus_are_identical(rendered):
    assert rendered[1] == _load("menus.json")


def test_tuning_values_are_identical():
    assert _pre_m61s4_values(_pre_m61s2_values(_pre_m43_values(effective_values()))) == _load("values.json")


def test_builtin_defaults_render_the_pinned_prompts_and_values(tmp_path, monkeypatch):
    """With config/ unreadable the services run on the built-in defaults
    (criterion 8), and those are today's values too."""
    import config_loader
    from tool_service import config_loader as ts_config
    good = os.environ["KRONK_CONFIG_DIR"]
    monkeypatch.setenv("KRONK_CONFIG_DIR", str(tmp_path / "missing"))
    config_loader.start()
    ts_config.start()
    try:
        assert config_loader.current().source == "defaults"
        assert ts_config.current().source == "defaults"
        prompts, menus = render_prompts(tmp_path)
        assert prompts == _load("prompts.json")
        assert menus == _load("menus.json")
        assert _pre_m61s4_values(_pre_m61s2_values(_pre_m43_values(effective_values()))) == _load("values.json")
    finally:
        monkeypatch.setenv("KRONK_CONFIG_DIR", good)
        config_loader.start()
        ts_config.start()


def test_pins_read_the_shipped_defaults_not_a_live_directory():
    import config_loader
    from tool_service import config_loader as ts_config
    shipped = (HERE.parent / "config").resolve()
    assert Path(os.environ["KRONK_CONFIG_DIR"]).resolve() == shipped
    assert config_loader.config_dir().resolve() == shipped
    assert ts_config.config_dir().resolve() == shipped
    assert not (shipped / ".git").exists(), "the repo's config/ is never a live directory"


def test_loader_defaults_equal_the_shipped_files():
    """Every value the shipped files set equals the loader's built-in
    default, file by file, in both services."""
    import config_loader
    from tool_service import config_loader as ts_config
    shipped = config_loader.load(HERE.parent / "config")
    builtin = config_loader.defaults()
    assert shipped.prompts == builtin.prompts
    assert shipped.tuning == builtin.tuning
    assert shipped.lead_in == builtin.lead_in
    assert shipped.voice == builtin.voice
    assert ts_config.load(HERE.parent / "config").music == ts_config.defaults().music


# ── writer (once, before the move) ───────────────────────────────────────────

def _write():
    import subprocess
    import tempfile
    if any((FIXTURES / f).exists() for f in ("prompts.json", "menus.json", "values.json")):
        sys.exit(f"refusing to overwrite pinned fixtures in {FIXTURES}")
    FIXTURES.mkdir(parents=True, exist_ok=True)
    prompts, menus = render_prompts(Path(tempfile.mkdtemp(prefix="m21pins-")))
    dump = lambda o: json.dumps(o, indent=1, sort_keys=True, ensure_ascii=False) + "\n"  # noqa: E731
    (FIXTURES / "prompts.json").write_text(dump(prompts))
    (FIXTURES / "menus.json").write_text(dump(menus))
    (FIXTURES / "values.json").write_text(dump(effective_values()))
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                          cwd=HERE.parent).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "orchestrator", "tool_service"],
                           capture_output=True, text=True, cwd=HERE.parent).stdout.strip()
    (FIXTURES / "README.md").write_text(
        "# M21 step 1 pins\n\n"
        f"Written by `tests/.venv/bin/python tests/test_m21_pins.py --write` at commit\n"
        f"`{head}`{' (orchestrator/ and tool_service/ had uncommitted changes!)' if dirty else ''},\n"
        "before any code of the config move. Do not regenerate: tests/test_m21_pins.py\n"
        "compares the rendering after the move against these files.\n\n"
        f"- prompts.json: {len(prompts['variants'])} rendered system-prompt variants (sha256)\n"
        f"  and the base text for {len(prompts['base_text'])} agents\n"
        f"- menus.json: {len(menus)} tool menus\n"
        "- values.json: tuning values in effect\n")
    print(f"wrote {FIXTURES}: {len(prompts['variants'])} variants, {len(menus)} menus")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        _write()
    else:
        sys.exit("usage: tests/test_m21_pins.py --write")
