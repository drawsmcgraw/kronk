# M42 fix 1: integer llama.cpp ms, verify lag, LLM rounds by agent

Fix agent `m42-fix`, round 1, 2026-11-28, on top of `10f6113`. Job list:
the ruling "on the test" in `M42-criteria.md` (B1, S1, S2/N1, S3, N2, N5,
N3, the two baselines). Commits: `1ec04a0` (verdict anchor, below),
`fb8b75b` (code, tests, doc), `cb0ff5e` (baselines), this report. Not
deployed. Dev pair rebuilt once, one request sent.

## Findings

| Finding | What changed | Test that covers it |
|---|---|---|
| **B1** float ms, panel empty | `orchestrator/agents.py`: `_end_generation` writes `llama.prompt_ms` and `llama.predicted_ms` as `round()`ed int ms (`_INT_MS`, `_timing_attr`); every other `llama.*` figure is as llama.cpp sent it. The panel's queries are unchanged. | `test_b1_llama_ms_figures_are_ints_on_the_span` (type is `int` on the span); `test_b1_music_panels_quantile_only_ints_or_duration` (every `quantile_over_time` on the Music dashboard reads `duration` or an int attribute; the tokens/s panel is on `avg_over_time`); `test_b1_speech_to_playing_figure_is_an_int`; `test_m9_cache_tokens.py::test_generation_span_carries_the_cache_split` now expects 32 / 610 for 31.5 / 610.2 |
| **S1** slow call flagged same-item | `voice_tracer/convert.py` `kronk_music`: the flag compares verify end with the `play_media` call's end (falls back to the span's start when no call is in the trace). The live tracer and the report share it. | `test_s1_a_slow_play_call_is_not_a_same_item_suspect` (17,190 ms call, verify 1,004 ms after: not flagged; 8,000 ms after: flagged) |
| **S2, N1** `verify` contains `play_call` | `scripts/music_stages.py`: a `verify_lag` stage (verify end minus the call's end) on the Kronk path; `STAGE_NOTES` in the report's meta and printed at the top of the summary: verify contains play_call (do not add them), and the blueprint's verify is 0 ms because `play_media` returns after the player changed. Doc stage table says the same. | `test_s2_verify_lag_is_verify_end_minus_call_end`; Modern Times row asserts `verify_lag` 1,004; `test_n5_s2_summary_prints_wrong_successes_and_the_verify_note` |
| **S3** nested rounds share a label | `music_stages.kronk_stages`: `llm_<agent>_round_<n>` from the nearest `agent.*` ancestor; `llm_round_any` (every call) kept in the report summary and added to the bench summary. | `test_s3_llm_rounds_are_labelled_by_agent` (coordinator → `ask_home` → home: `llm_coordinator_round_1` 2,200 and `llm_home_round_1` 5,000, separate in both summaries); Modern Times row now `llm_home_round_1` |
| **N2** `no_wait` unexplained | `convert.blueprint_music`: `no_wait:already_running` when `bp.script_execution` is `failed_single`, else `no_wait`. `docs/features/music-measurement.md` lists every reason the report emits, each with its meaning. | `test_n2_a_blueprint_that_was_already_running_says_so`; `test_n2_the_doc_lists_every_no_playing_reason` |
| **N5** count not printed | The summary prints "Suspected wrong successes on track and album requests: N." per path. | `test_n5_s2_summary_prints_wrong_successes_and_the_verify_note` |
| **N3** misspelled transcript | Doc, Limits: "destiny waving" against "Destiny Waiving" reads `none`, a suspect that isn't. The S1 limit line is also corrected. | doc only (`test_n2_the_doc_lists…` reads the same file) |

Each new test fails on `10f6113`'s code: floats on the span; the 18.2 s
span flagged; no `verify_lag` stage; `llm_round_1` labels; `no_wait`; no
printed count.

## B1 on Tempo (read-only)

Dev pair rebuilt per CLAUDE.md (`docker compose --profile dev up -d
--build tool_service-dev orchestrator-dev`; only `orchestrator-dev`
recreated, 16:16:07 UTC; production up 15 h before and after;
`MUSIC_DRY_RUN=1`). One request, 16:16:16 UTC, `/dev/api/chat`: "What is
the temperature in the living room?" → "I do not have access to the
individual room temperatures inside the house. I can provide the outdoor
temperature if you would like." Trace `145af6f30add4fc36186b06191ea104e`,
three `llm.gemma-4-e4b` spans, now `intValue`:

```
llama.prompt_ms 1263  llama.predicted_ms 713   llama.prompt_n 2117
llama.prompt_ms 2302  llama.predicted_ms 2343  llama.prompt_n 3844
llama.prompt_ms 150   llama.predicted_ms 799   llama.prompt_n 93
```

The panel's two queries from `music.json`, service pointed at
`kronk-orchestrator-dev` (the ruling allows dev spans for this check),
`/api/metrics/query_range`, last 4 min, step 60 s:

```
{ resource.service.name = "kronk-orchestrator-dev" && name =~ "llm\\..*" } | quantile_over_time(span.llama.prompt_ms, .5, .9)
series 2 | {'p': 0.5} [2048] | {'p': 0.9} [4096]
{ resource.service.name = "kronk-orchestrator-dev" && name =~ "llm\\..*" } | quantile_over_time(span.llama.predicted_ms, .5, .9)
series 2 | {'p': 0.5} [1024] | {'p': 0.9} [4096]
```

Over the last 15 min, holding the bench's and the test agent's float spans
too, the same two queries also return 2 series each. My first queries,
within a minute of the request, returned 0 series while `/api/search`
already found the trace; that was the metrics path's lag, not the mix.

Tempo's quantiles over an attribute come back as power-of-two bucket
bounds (1,263 / 2,302 / 150 → p50 2048, p90 4096). The panel shows the
order of magnitude, not the ms; the report's nearest-rank figures are the
exact ones. Not changed: the ruling asks for series.

## Not done, for the coordinator

- **The panel the ruling names is not the faulty one.** "LLM generation
  tokens/s by model" (Stages dashboard) already reads
  `avg_over_time(span.kronk.tokens_per_sec)`, which works on floats:
  production, last 48 h, 1 series (682.19). The e2e line that tried
  `quantile_over_time` on that attribute was not the panel's query, so it
  needs no change and got none. The test pins it to `avg_over_time`. The
  Stages panel that has B1's fault is **"LLM time to first token by
  model"**: `quantile_over_time(span.kronk.ttft_ms, .5, .95)`, and
  `kronk.ttft_ms` is `round(…, 1)`, a float (`orchestrator/telemetry.py`
  `_Obs.end`). Production, last 48 h: **0 series**. It predates M42 and the
  ruling's words don't cover it, so I left it. The fix is the same one
  line (an int `ttft_ms`), or the panel on `avg_over_time`.
- **N2's premise.** The e2e said one of the two `no_wait` runs was
  `failed_single`. Both are: `01M7WY35…` (2026-11-20, blueprint trace
  `8a884be1…`) and `01M8H2BW…` (2026-11-28, `2a837c84…`), each
  `blueprint.run` 0.1 ms, one step (`trigger/7`), `bp.script_execution`
  `failed_single`. The baseline now reads `no_wait:already_running: 2`.

## Baselines

- **Production**, `docs/bench/music_stages_2026-11-28_prod-baseline.{json,md}`:
  the fixed report, `--since 2026-11-17 --until 2026-11-28`, at `fb8b75b`.
  Same 105 voice runs by tier, same 47 music-run ids. What moved: the S1
  flag on `01M7XBQSXA4V…` is gone (0 flagged); `verify_lag` hand-off
  p50 1,003 / p90 1,004 (n 20), kronk 1,003 / 1,004 (n 2); hand-off
  `llm_home_round_1` n 28 p50 4,568 and `llm_coordinator_round_1` n 3
  p50 3,191 (was one `llm_round_1` n 31); blueprint
  `no_wait:already_running` 2; wrong successes on track and album printed
  (0 on every path: no tracer verdicts before the deploy).
- **Dev bench**, `docs/bench/music_stages_2026-11-28_dev-baseline.{json,md}`:
  not rerun. The saved rows carry their trace ids, so each row's stages
  were recomputed from Tempo with the fixed `kronk_stages`, with no request
  to Kronk. The script asserted every row's new stages equal the old ones
  but for the LLM label: 100 of 100. `meta.restaged` and a line in the
  summary say so; the bench's own commit (`6cf45fa`), verdicts, replies and
  latencies are as they were. `llm_coordinator_round_1` n 26 p50 2,183,
  `llm_home_round_1` n 96 p50 2,556, `llm_round_any` n 122. The one-off
  re-stage script is not committed (it reads the two saved files once).

## Suite

The first full run on the fix diff failed one test, the same way at clean
`10f6113` (checked with the diff stashed):

```
FAILED tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict
E       AssertionError: assert ['M42-e2e.md'] == []
1 failed, 8733 passed, 3 skipped, 62 xfailed, 6 warnings in 227.76s (0:03:47)
```

`M42-e2e.md` opened with a sentence that matches no `VERDICT_FORMS`
anchor. On the operator's call, `1ec04a0` adds `Verdict: FAILS` under its
title and nothing else. That commit's targeted run showed `2 failed, 182
passed` because I ran it with the file still uncommitted; the tree-vs-HEAD
test reads an uncommitted step file as gone (the build report's note).
Rerun after the commit: `184 passed`.
Full suite before the code commit `fb8b75b`:

```
===== 8734 passed, 3 skipped, 62 xfailed, 6 warnings in 227.25s (0:03:47) =====
```
