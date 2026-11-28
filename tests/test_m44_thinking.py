"""Work item M44 step 1: the music agent's model calls are sent with
reasoning off, set per agent in the live tuning (docs/sprint/M44-criteria.md,
scope 1 to 4, criteria 1 and 6; rulings at its end).

Covers, offline (no socket: the wire is a stand-in for httpx.AsyncClient
that answers both the LiteLLM stream and tool_service's /music):
  - the request body: the music agent's round 1 and round 2 carry
    chat_template_kwargs {"enable_thinking": false}; the forced-synthesis
    call carries it for another agent set to false in a temporary tuning
    with max_rounds 1; coordinator -> ask_music (run_delegated) carries it
    on the inner calls only; the home agent's body is exactly today's;
  - llm.stream passes the switch only when it is off;
  - the span: both call sites put kronk.thinking on the LLM span;
  - the rollback (criterion 6): thinking.music true in a reloaded tuning
    file sends no chat_template_kwargs;
  - the schema: the shipped file equals the built-in default, the names are
    the agents' (tests/test_config_loader.py, beside max_rounds), and a bad
    value is rejected with file and line.
"""
import asyncio
import copy
import json
import shutil
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

import agents
import config_loader
import llm
import telemetry
from tests.test_m43_music_agent import PLAYED, UNDECIDED

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "config"
OFF = {"enable_thinking": False}


# ── stubs ────────────────────────────────────────────────────────────────────

def _sse(r):
    """One scripted model round as SSE lines: text, or a list of
    (name, args) tool calls; timings on the finish chunk, as llama.cpp
    sends them."""
    lines = []
    if isinstance(r, str):
        lines.append({"choices": [{"delta": {"content": r}}]})
        finish = "stop"
    else:
        for i, (name, args) in enumerate(r):
            lines.append({"choices": [{"delta": {"tool_calls": [
                {"index": i, "id": f"c{i}", "function": {"name": name, "arguments": json.dumps(args)}}]}}]})
        finish = "tool_calls"
    lines.append({"choices": [{"delta": {}, "finish_reason": finish}],
                  "timings": {"prompt_n": 10, "cache_n": 0, "predicted_n": 5}})
    return [f"data: {json.dumps(c)}" for c in lines] + ["data: [DONE]"]


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


class Wire:
    """httpx.AsyncClient stand-in shared by llm and tools (one module): a
    stream() is a model call, answered by the script for the agent whose
    system prompt opens the messages, and its JSON body is recorded; a
    post() is tool_service, answered in order."""

    def __init__(self, scripts: dict, *answers):
        self.scripts = {name: list(rounds) for name, rounds in scripts.items()}
        self.answers = list(answers)
        self.bodies: list[tuple[str, dict]] = []

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def _agent(self, messages):
        system = messages[0]["content"]
        for name in self.scripts:
            prompt = agents.COORDINATOR.system_prompt if name == "coordinator" \
                else agents.AGENTS[name].system_prompt
            if system.startswith(prompt[:60]):
                return name
        raise AssertionError("unexpected agent")

    def stream(self, method, url, json=None):
        body = copy.deepcopy(json)
        name = self._agent(body["messages"])
        self.bodies.append((name, body))
        lines = _sse(self.scripts[name].pop(0))

        class R:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def aiter_lines(self):
                for line in lines:
                    yield line
        return R()

    async def post(self, url, json=None, **kw):
        return _Resp(*self.answers.pop(0))

    def of(self, name):
        return [b for n, b in self.bodies if n == name]


def _run(agent, wire, task="play the song spirit on the water by bob dylan"):
    async def go():
        with patch("httpx.AsyncClient", new=wire), patch("agents.metrics.record"), \
             patch("agents.weather_context", new=AsyncMock(return_value=None)):
            return [ev async for ev in agents.run_stream(agent, task, [])]
    return asyncio.run(go())


def _spoken(events):
    return "".join(e["text"] for e in events if e["type"] == "token")


PLAY = ("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan"})
PICK = ("play_music", {"query": "Spirit on the Water", "artist": "Bob Dylan", "pick": 1})


@pytest.fixture
def cfgdir(tmp_path, monkeypatch):
    """A scratch copy of config/ that the loader reads; the repo's config is
    loaded again afterwards."""
    d = tmp_path / "config"
    shutil.copytree(CONFIG, d)
    monkeypatch.setenv("KRONK_CONFIG_DIR", str(d))
    config_loader.start()
    yield d
    monkeypatch.setenv("KRONK_CONFIG_DIR", str(CONFIG))
    config_loader.start()


def _tuning(cfgdir, block: str):
    """The shipped tuning.yaml with its agent_loop.thinking block replaced."""
    t = cfgdir / "tuning.yaml"
    text = t.read_text()
    start = text.index("  thinking:\n")
    end = text.index("  # A tool called")
    t.write_text(text[:start] + block + text[end:])


# ── the request body (scope 2, criterion 1) ──────────────────────────────────

def test_music_rounds_one_and_two_carry_the_switch():
    wire = Wire({"music": [[PLAY], [PICK]]}, UNDECIDED, PLAYED)
    ev = _run(agents.AGENTS["music"], wire)
    assert _spoken(ev).startswith("Dry run: would play the track Spirit on the Water")
    r1, r2 = wire.of("music")
    assert r1["chat_template_kwargs"] == OFF and r2["chat_template_kwargs"] == OFF
    assert r1["tool_choice"] == r2["tool_choice"] == "required"        # M43, unchanged
    assert r2["messages"][-1]["content"].startswith("[Music candidates:")


def test_the_home_agents_body_is_todays():
    wire = Wire({"home": ["It is sunny."]})
    _run(agents.AGENTS["home"], wire, "what is the weather")
    (body,) = wire.of("home")
    assert set(body) == {"model", "messages", "stream", "tools", "tool_choice"}
    assert body["tool_choice"] == "auto"


def test_coordinator_to_ask_music_carries_it_on_the_inner_calls_only():
    wire = Wire({"coordinator": [[("ask_music", {"query": "play spirit on the water by bob dylan"})]],
                 "music": [[PLAY], [PICK]]}, UNDECIDED, PLAYED)
    ev = _run(agents.COORDINATOR, wire)
    assert _spoken(ev).startswith("Dry run: would play the track Spirit on the Water")
    assert [n for n, _ in wire.bodies] == ["coordinator", "music", "music"]
    (coord,) = wire.of("coordinator")
    assert "chat_template_kwargs" not in coord
    assert [b["chat_template_kwargs"] for b in wire.of("music")] == [OFF, OFF]


def test_the_forced_call_carries_it_for_an_agent_set_off(cfgdir):
    t = cfgdir / "tuning.yaml"
    t.write_text(t.read_text().replace("    music: 2\n", "    music: 2\n    devops: 1\n"))
    _tuning(cfgdir, "  thinking:\n    devops: false\n")
    assert config_loader.reload()["ok"] is True
    # A call to a tool devops is not offered is rejected without running;
    # the one round is spent, so the tool-less forced call follows.
    wire = Wire({"devops": [[("play_music", {"query": "x"})], "Nothing to report."]})
    ev = _run(agents.AGENTS["devops"], wire, "check the services")
    assert _spoken(ev) == "Nothing to report."
    r1, forced = wire.of("devops")
    assert r1["chat_template_kwargs"] == OFF and "tools" in r1
    assert forced["chat_template_kwargs"] == OFF and "tools" not in forced
    assert forced["messages"][-1]["content"] == agents.BUDGET_EXHAUSTED_TEXT
    # music took the built-in default when the block left it out.
    assert config_loader.current().tuning.agent_loop.thinking.for_agent("music") is False


# ── the rollback (criterion 6) ───────────────────────────────────────────────

def test_music_true_in_a_reloaded_tuning_puts_reasoning_back(cfgdir):
    _tuning(cfgdir, "  thinking:\n    music: true\n")
    result = config_loader.reload()
    assert result["ok"] is True
    assert "tuning.yaml:agent_loop.thinking.music: False -> True" in result["changed"]
    wire = Wire({"music": [[PLAY], [PICK]]}, UNDECIDED, PLAYED)
    _run(agents.AGENTS["music"], wire)
    assert [("chat_template_kwargs" in b) for b in wire.of("music")] == [False, False]


# ── llm.stream (scope 2) ─────────────────────────────────────────────────────

def test_llm_stream_passes_the_switch_only_when_off(monkeypatch):
    seen = []

    async def body(messages, model, tools=None, **kw):
        seen.append(kw)
        yield {"token": "x"}
    monkeypatch.setattr(llm, "_stream_body", body)
    monkeypatch.setenv("MODEL_LOCK", "pipeline")

    async def go(**kw):
        return [c async for c in llm.stream([], "m", None, **kw)]
    asyncio.run(go())
    asyncio.run(go(thinking=True))
    asyncio.run(go(thinking=False))
    assert seen == [{}, {}, {"thinking": False}]


# ── the span (scope 3) ───────────────────────────────────────────────────────

def _llm_spans(fn):
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    telemetry.enable_for_tests(exporter)
    try:
        root = telemetry.start_pipeline("pipeline.test", "q")
        fn()
        telemetry.end_pipeline(root)
    finally:
        telemetry.ENABLED = False
    return [dict(s.attributes) for s in exporter.get_finished_spans() if s.name.startswith("llm.")]


def test_the_llm_span_carries_the_value():
    wire = Wire({"coordinator": [[("ask_music", {"query": "play spirit on the water"})]],
                 "music": [[PLAY], [PICK]]}, UNDECIDED, PLAYED)
    spans = _llm_spans(lambda: _run(agents.COORDINATOR, wire))
    assert sorted((a["kronk.round"], a["kronk.thinking"]) for a in spans) == \
        [(1, False), (1, True), (2, False)]


def test_the_forced_calls_span_carries_the_value(cfgdir):
    t = cfgdir / "tuning.yaml"
    t.write_text(t.read_text().replace("    music: 2\n", "    music: 2\n    devops: 1\n"))
    _tuning(cfgdir, "  thinking:\n    devops: false\n")
    assert config_loader.reload()["ok"] is True
    wire = Wire({"devops": [[("play_music", {"query": "x"})], "Nothing to report."]})
    spans = _llm_spans(lambda: _run(agents.AGENTS["devops"], wire, "check the services"))
    assert [(a["kronk.phase"], a["kronk.thinking"]) for a in spans] == \
        [("plan_1", False), ("synthesis_forced", False)]


# ── the schema (scope 1) ─────────────────────────────────────────────────────

def test_shipped_file_equals_the_builtin_default():
    shipped = config_loader.load(CONFIG).tuning.agent_loop.thinking
    assert shipped == config_loader.Thinking()
    assert shipped.for_agent("music") is False
    assert all(shipped.for_agent(n) is True for n in list(agents.AGENTS) + ["coordinator"] if n != "music")
    assert shipped.for_agent("not-an-agent") is True


def _tuning_error(cfgdir, text):
    (cfgdir / "tuning.yaml").write_text(text)
    with pytest.raises(config_loader.ConfigInvalid) as e:
        config_loader.load(cfgdir)
    return [(p.file, p.line, p.message) for p in e.value.problems]


@pytest.mark.parametrize("value", ["'false'", "0", "no-such"])
def test_a_bad_value_names_file_and_line(cfgdir, value):
    (err,) = _tuning_error(cfgdir, f"agent_loop:\n  thinking:\n    default: true\n    music: {value}\n")
    assert err[:2] == ("tuning.yaml", 4)
    assert err[2].startswith("agent_loop.thinking.music: Input should be a valid boolean")


def test_an_unknown_agent_name_names_file_and_line(cfgdir):
    assert _tuning_error(cfgdir, "agent_loop:\n  thinking:\n    musik: false\n") == \
        [("tuning.yaml", 3, "agent_loop.thinking.musik: unknown key")]
