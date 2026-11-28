"""llama.cpp's prompt-cache split, recorded per generation (sprint M9).

Since work item M42 the source is llama.cpp's own `timings` on the finish
chunk (llm._stream_body; LiteLLM drops it from the include_usage chunk):
input = prompt_n + cache_n, cached = cache_n, output = predicted_n. Each
agent round records it on its `agent_round` event and as
`kronk.cached_tokens` on its generation span, so the M9 bench (and
Grafana) can read cache reuse per generation. A round whose stream
carried no timings records the counts as unknown (None) and says so.
docs/sprint/M9-criteria.md criterion 2; docs/sprint/M42-criteria.md rulings.
"""
import json
import logging
from unittest.mock import patch

import pytest

import agents
import telemetry

pytestmark = pytest.mark.usefixtures("no_network")


def _model(timings):
    async def stream(messages, model, tools=None):
        yield {"token": "hi"}
        if timings is not None:
            yield {"timings": timings}
        yield {"finish_reason": "stop"}
    return stream


def _rounds(caplog):
    out = []
    for r in caplog.records:
        msg = r.getMessage()
        if '"agent_round"' in msg:
            out.append(json.loads(msg))
    return out


@pytest.mark.parametrize("timings,counts", [
    ({"prompt_n": 10, "cache_n": 90, "predicted_n": 3, "prompt_ms": 5.0, "predicted_ms": 40.0}, (100, 90, 3)),
    ({"prompt_n": 100, "cache_n": 0, "predicted_n": 3}, (100, 0, 3)),
    ({"prompt_n": 100, "predicted_n": 3}, (None, None, 3)),       # no cache figure: input unknown too
    ({"prompt_n": 100, "cache_n": "x", "predicted_n": 3}, (None, None, 3)),
    (None, (None, None, None)),                                   # no timings at all
])
@pytest.mark.asyncio
async def test_agent_round_event_carries_the_cache_split(caplog, timings, counts):
    caplog.set_level(logging.INFO, logger="kronk.events")
    with patch("agents.llm.stream", new=_model(timings)), patch("agents.metrics.record") as rec:
        evs = [e async for e in agents.run_stream(agents.COORDINATOR, "q", [])]
    assert [e["text"] for e in evs if e["type"] == "token"] == ["hi"]
    (rnd,) = _rounds(caplog)
    assert (rnd["prompt_tokens"], rnd["cached_tokens"], rnd["completion_tokens"]) == counts
    assert rnd.get("timings_missing") is (True if timings is None else None)
    kw = rec.call_args.kwargs                       # metrics.record: unknown, not 0
    assert (kw["prompt_tokens"], kw["completion_tokens"]) == (counts[0], counts[2])


@pytest.mark.asyncio
async def test_generation_span_carries_the_cache_split():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    telemetry.enable_for_tests(exporter)
    timings = {"prompt_n": 15, "cache_n": 2001, "predicted_n": 40, "prompt_ms": 31.5,
               "predicted_ms": 610.2, "draft_n": 30, "draft_n_accepted": 22}
    try:
        root = telemetry.start_pipeline("pipeline.test", "q")
        with patch("agents.llm.stream", new=_model(timings)), patch("agents.metrics.record"):
            [e async for e in agents.run_stream(agents.COORDINATOR, "q", [])]
        telemetry.end_pipeline(root)
    finally:
        telemetry.ENABLED = False
    gen = next(s for s in exporter.get_finished_spans() if s.name.startswith("llm."))
    assert gen.attributes["gen_ai.usage.input_tokens"] == 2016          # prompt_n + cache_n
    assert gen.attributes["kronk.cached_tokens"] == 2001
    assert gen.attributes["gen_ai.usage.output_tokens"] == 40
    # prompt_ms / predicted_ms go on as integer ms (M42 fix 1, B1)
    assert {k: gen.attributes[f"llama.{k}"] for k in timings} == {**timings, "prompt_ms": 32, "predicted_ms": 610}
    assert "kronk.timings_missing" not in gen.attributes


@pytest.mark.asyncio
async def test_a_round_without_timings_is_flagged_not_filled():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    telemetry.enable_for_tests(exporter)
    try:
        root = telemetry.start_pipeline("pipeline.test", "q")
        with patch("agents.llm.stream", new=_model(None)), patch("agents.metrics.record"):
            [e async for e in agents.run_stream(agents.COORDINATOR, "q", [])]
        telemetry.end_pipeline(root)
    finally:
        telemetry.ENABLED = False
    gen = next(s for s in exporter.get_finished_spans() if s.name.startswith("llm."))
    assert gen.attributes["kronk.timings_missing"] is True
    assert not any(k.startswith(("gen_ai.usage.", "llama.")) or k == "kronk.cached_tokens" for k in gen.attributes)
