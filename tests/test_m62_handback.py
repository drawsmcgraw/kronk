"""Work item M62: the hand-back (docs/sprint/M62-criteria.md, rulings R1-R12).

An agent the coordinator delegated to through an ask_* tool may call
`escalate`; the coordinator gets the note as a code-marked tool result,
never spoken, and picks again. Once per request, by code.

Criterion 3 (once, by code) and criterion 4 (not spoken), with R8's result
shape and R11's telemetry. Every model is a fake that tells the runs apart
by the tools it is offered; tool_service is stubbed; no sockets.
"""
import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from tests.test_error_style import app, ask  # noqa: F401  (fixture used by name)

import agents  # noqa: E402
import errors  # noqa: E402
import telemetry  # noqa: E402
import tools  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_network")

VOICE = "/voice/api/chat"
NOTE = "I read nothing; the calendar widget's config is outside my tools (ZEBRA-NOTE)."
CAL = "Check the configuration of the calendar widget on the magic mirror"


def _who(tool_defs) -> str:
    """Which run a model call belongs to, from the tools it was offered."""
    names = {d["function"]["name"] for d in (tool_defs or [])}
    if not tool_defs:
        return "forced"                 # the coordinator's forced synthesis
    if "ask_home" in names:
        return "coordinator"
    if "control_music" in names:
        return "home"
    if "remote_exec" in names:
        return "devops"
    if names <= {"play_music", "refresh_music_library", "escalate"}:       # M61-step4: refresh
        return "music"
    return "other"


def _call(name, args, cid="c1"):
    return {"tool_calls": [{"id": cid, "function": {"name": name, "arguments": args}}]}


class Model:
    """llm.stream stand-in. scripts: run name -> list of steps, one per model
    call of that run, each a token string, a tool-call chunk, or "raise".
    Records every call: (run, offered tool names, messages)."""

    def __init__(self, **scripts):
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.calls: list[tuple[str, set, list]] = []

    async def stream(self, messages, model, tools=None, **kw):
        who = _who(tools)
        self.calls.append((who, {d["function"]["name"] for d in (tools or [])},
                           json.loads(json.dumps(messages))))
        steps = self.scripts.get(who) or ["(no script)"]
        step = steps.pop(0) if len(steps) > 1 else steps[0]
        if step == "raise":
            raise RuntimeError("LiteLLM returned 500: scripted failure")
        if isinstance(step, dict):
            yield step
        elif step:
            yield {"token": step}
        yield {"usage": {}}

    def offered(self, who) -> list[set]:
        return [names for w, names, _ in self.calls if w == who]

    def systems(self, who) -> list[str]:
        return [msgs[0]["content"] for w, _, msgs in self.calls if w == who]

    def tool_results(self, who="coordinator") -> list[str]:
        """The tool results the last call of `who` saw, in order."""
        msgs = [m for w, _, m in self.calls if w == who][-1]
        return [m["content"] for m in msgs if m.get("role") == "tool"]


def _drive(model, *, handback=True, style=errors.DEBUG, execute=None, task=CAL):
    async def go():
        with patch("agents.llm.stream", new=model.stream), \
             patch("agents.metrics.record"), \
             patch("agents.weather_context", new=AsyncMock(return_value=None)), \
             patch("agents.tools.execute", new=execute or AsyncMock(
                 return_value=tools.ToolResult("tool ran"))):
            return [ev async for ev in agents.run_stream(
                agents.COORDINATOR, task, [], error_style=style, handback=handback)]
    return asyncio.run(go())


def _text(events) -> str:
    return "".join(e["text"] for e in events if e["type"] == "token")


def _handback_model(after=None, **more):
    """coordinator -> ask_home; home hands back; then `after` (default:
    ask_devops, then an answer); devops answers."""
    return Model(
        coordinator=[_call("ask_home", {"query": CAL})] + (after or [
            _call("ask_devops", {"query": CAL}, cid="c2"),
            "The calendar widget shows the household calendar.",
        ]),
        home=[_call("escalate", {"note": NOTE})],
        devops=["config.js: calendar module, household calendar."],
        **more,
    )


# ── R8: the hand-back reaches the coordinator, marked, not terminal, not failed ──

@pytest.mark.parametrize("style", [errors.DEBUG, errors.FRIENDLY])
def test_handback_reaches_the_coordinator_as_a_marked_tool_result(style):
    model = _handback_model()
    events = _drive(model, style=style)

    assert "escalate" in model.offered("home")[0]
    assert agents.ESCALATION_GUIDANCE in model.systems("home")[0]
    first = model.tool_results()[0]
    # Exactly the code-marked text: no friendly "tell the user it failed"
    # rider (failed=False), not home's empty-reply marker (the note was read).
    assert first == agents.HANDBACK_RESULT_TEXT.format(agent="home", note=NOTE)
    assert "ask_home is not available again" in first
    # Not terminal: the coordinator picked again and devops answered.
    assert model.offered("devops"), "the coordinator did not get to pick again"
    assert not any(e.get("terminal") for e in events if e["type"] == "done")
    assert _text(events) == "The calendar widget shows the household calendar."


# ── criterion 3: once, by code ───────────────────────────────────────────────

def test_a_second_handback_is_not_offered():
    model = _handback_model()
    _drive(model)
    assert "escalate" not in model.offered("devops")[0]
    assert agents.ESCALATION_GUIDANCE not in model.systems("devops")[0]


def test_the_first_delegation_is_offered_the_handback_whichever_agent():
    model = Model(coordinator=[_call("ask_devops", {"query": CAL}), "ok"], devops=["ok"])
    _drive(model)
    assert "escalate" in model.offered("devops")[0]


def test_a_resend_to_the_agent_that_handed_back_is_refused():
    model = _handback_model(after=[
        _call("ask_home", {"query": "what does the mirror calendar show"}, cid="c2"),
        "I couldn't check that.",
    ])
    _drive(model)
    assert len(model.offered("home")) == 1, "home was asked again after it handed back"
    assert model.tool_results()[-1] == agents.HANDBACK_REFUSED_TEXT.format(agent="home")


def test_a_resend_in_the_same_round_is_refused_too():
    model = Model(
        coordinator=[{"tool_calls": [
            {"id": "c1", "function": {"name": "ask_home", "arguments": {"query": CAL}}},
            {"id": "c2", "function": {"name": "ask_home", "arguments": {"query": "the calendar"}}},
        ]}, "Done."],
        home=[_call("escalate", {"note": NOTE})],
    )
    _drive(model)
    assert len(model.offered("home")) == 1
    assert model.tool_results()[-1] == agents.HANDBACK_REFUSED_TEXT.format(agent="home")


def test_no_handback_is_offered_when_the_coordinator_may_not_hand_back():
    """handback=False (a pinned run escalated): no delegated run gets the
    tool, and one that calls escalate anyway is rejected, not handed back."""
    model = Model(
        coordinator=[_call("ask_home", {"query": CAL}), "Home could not say."],
        home=[_call("escalate", {"note": NOTE}), "No calendar tool here."],
    )
    _drive(model, handback=False)
    assert "escalate" not in model.offered("home")[0]
    home_results = [m["content"] for m in [m for w, _, m in model.calls if w == "home"][-1]
                    if m.get("role") == "tool"]
    assert home_results == [agents.TOOL_REJECTED_TEXT.format(tool="escalate", agent="home")]
    assert model.tool_results()[0] == "No calendar tool here."


def test_an_agent_with_no_answer_is_not_offered_the_handback():
    model = Model(coordinator=[_call("ask_music", {"query": "play jazz"}), "ok"],
                  music=[_call("play_music", {"query": "jazz"})])
    _drive(model, execute=AsyncMock(return_value=tools.ToolResult(
        "[Music playing: jazz on the Office speaker]")))
    assert agents.AGENTS["music"].no_answer
    assert model.offered("music")[0] == {"play_music", "refresh_music_library"}        # no escalate


def test_a_round_two_handback_after_continue_turn_reaches_the_coordinator():
    """M61 ruling 1.4: home's play_music answers continue_turn=True; home's
    second round hands back; the coordinator gets the hand-back."""
    model = Model(
        coordinator=[_call("ask_home", {"query": "play Nugivus Radio"}),
                     _call("ask_music", {"query": "play Nugivus Radio"}, cid="c2"),
                     "ok"],
        home=[_call("play_music", {"query": "Nugivus Radio"}),
              _call("escalate", {"note": NOTE}, cid="h2")],
        music=[_call("play_music", {"query": "Nugivus Radio"})],
    )
    results = iter([tools.ToolResult("[candidates: no exact match]", continue_turn=True),
                    tools.ToolResult("[Music playing: Nugivus Radio on the Office speaker]")])
    _drive(model, execute=AsyncMock(side_effect=lambda *a, **kw: next(results)))
    assert [("escalate" in o) for o in model.offered("home")] == [True, True]
    assert model.tool_results()[0] == agents.HANDBACK_RESULT_TEXT.format(agent="home", note=NOTE)
    assert model.offered("music"), "the coordinator did not send the play on"


# ── main.py: what the pipeline passes the coordinator ────────────────────────

def _route(name):
    async def classify(text, history):
        return name
    return patch("orchestrator.main.routing.classify", new=classify)


def test_after_a_pinned_escalation_no_delegation_hands_back_and_home_is_not_banned(app):
    model = Model(
        home=[_call("escalate", {"note": "I have the kWh, not the rate."}), "385 kWh this month."],
        coordinator=[_call("ask_home", {"query": "solar kWh this month"}), "385 kWh, about $77."],
    )
    with _route("home"), patch("agents.llm.stream", new=model.stream):
        out = ask(app, "/api/chat", "how much money did my solar panels make this month")
    assert [("escalate" in o) for o in model.offered("home")] == [True, False]
    assert model.tool_results()[0] == "385 kWh this month."
    assert out == "385 kWh, about $77."


def test_after_a_pinned_error_the_coordinators_delegation_may_hand_back(app):
    model = Model(
        home=["raise", _call("escalate", {"note": NOTE})],
        coordinator=[_call("ask_home", {"query": CAL}), "I asked; home could not."],
    )
    with _route("home"), patch("agents.llm.stream", new=model.stream):
        ask(app, "/api/chat", CAL)
    assert "escalate" in model.offered("home")[1]
    assert model.tool_results()[0] == agents.HANDBACK_RESULT_TEXT.format(agent="home", note=NOTE)


# ── criterion 4: not spoken ──────────────────────────────────────────────────

def test_the_note_is_in_no_event_the_coordinator_yields():
    events = _drive(_handback_model(), style=errors.FRIENDLY)
    assert "ZEBRA-NOTE" not in json.dumps(events)


@pytest.mark.parametrize("path", [VOICE, "/api/chat", "/message", "/v1/chat/completions"])
def test_the_note_never_reaches_the_reply(app, path):
    model = _handback_model()
    with _route("direct"), patch("agents.llm.stream", new=model.stream):
        out = ask(app, path, CAL)
    assert "escalate" in model.offered("home")[0]      # main.py offered the hand-back
    assert "ZEBRA-NOTE" not in out
    assert out == "The calendar widget shows the household calendar."


@pytest.mark.parametrize("path,friendly", [(VOICE, True), ("/api/chat", False)])
def test_no_answer_after_a_handback_names_the_ask(app, path, friendly):
    model = _handback_model(after=[""])            # the coordinator says nothing
    with _route("direct"), patch("agents.llm.stream", new=model.stream):
        out = ask(app, path, "check the mirror calendar")
    want = (agents.FRIENDLY_HANDBACK_NO_ANSWER if friendly else agents.HANDBACK_NO_ANSWER_TEXT)
    assert out == want.format(agent="home", ask=CAL)
    assert "ZEBRA-NOTE" not in out


def test_forced_synthesis_with_nothing_after_a_handback_names_the_ask():
    rounds = agents.prompt_and_rounds(agents.COORDINATOR)[1]
    model = _handback_model(after=[_call("ask_devops", {"query": f"q{i}"}, cid=f"d{i}")
                                   for i in range(rounds - 1)], forced=[""])
    events = _drive(model)
    assert model.offered("forced"), "the run did not reach forced synthesis"
    assert _text(events) == agents.HANDBACK_NO_ANSWER_TEXT.format(agent="home", ask=CAL)


# ── R11: telemetry ───────────────────────────────────────────────────────────

class Span:
    """telemetry span stand-in: records names, attributes and children."""

    def __init__(self, name="root", log=None):
        self.name, self.attrs, self.log = name, {}, (log if log is not None else [])
        self.log.append(self)

    def child_span(self, name, input=None, metadata=None):
        s = Span(name, self.log)
        s.attrs.update({f"kronk.{k}": v for k, v in (metadata or {}).items()})
        return s

    child_generation = lambda self, name, **kw: Span(name, self.log)  # noqa: E731

    def set(self, **attrs):
        self.attrs.update({k: v for k, v in attrs.items() if v is not None})

    def end(self, *a, **kw):
        pass

    def first_token(self):
        pass

    def current(self):
        from contextlib import nullcontext
        return nullcontext()


def _spans(model, record_text=False, **kw):
    root = Span()
    with patch("agents.telemetry.current", new=lambda: root), \
         patch.object(telemetry, "RECORD_TEXT", record_text):
        _drive(model, **kw)
    return root.log


@pytest.mark.parametrize("record_text", [False, True])
def test_handback_span_attributes_without_recorded_text(record_text):
    log = _spans(_handback_model(), record_text=record_text)
    ask_home = next(s for s in log if s.name == "tool.ask_home")
    assert ask_home.attrs["kronk.handback"] is True
    assert ask_home.attrs["kronk.handback.from"] == "home"
    assert ("kronk.handback.note" in ask_home.attrs) is record_text
    assert not next(s for s in log if s.name == "tool.ask_devops").attrs.get("kronk.handback")
    coord = next(s for s in log if s.name == "agent.coordinator")
    assert coord.attrs["kronk.handback.next"] == "ask_devops"


@pytest.mark.parametrize("after,want", [
    (["Home cannot check that; nothing else can either."], "answered"),
    ([_call("ask_home", {"query": "again"}, cid="c2"), "No."], "refused"),
])
def test_what_the_coordinator_did_next(after, want):
    log = _spans(_handback_model(after=after))
    coord = next(s for s in log if s.name == "agent.coordinator")
    assert coord.attrs["kronk.handback.next"] == want
    if want == "refused":
        refused = [s for s in log if s.name == "tool.ask_home"][-1]
        assert refused.attrs["kronk.handback.refused"] is True


def test_no_handback_leaves_no_handback_attributes():
    log = _spans(Model(coordinator=[_call("ask_devops", {"query": "uptime"}), "Up."],
                       devops=["up 3 days"]))
    assert not any(k.startswith("kronk.handback") for s in log for k in s.attrs)
