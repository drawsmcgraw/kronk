# Coordinator model bench — m45-b12844-verbose-cache (2026-11-29_063327)


## Direct sets: gemma-4-e4b

### Cache pairs (report only)

| conversation | send | sent | cache_n | prompt_n | total | cached share | prompt_ms |
|---|---|---|---|---|---|---|---|
| home | 1 | 2026-11-29T11:33:29+00:00 | 0 | 3150 | 3150 | 0.0 | 923.446 |
| coordinator | 1 | 2026-11-29T11:33:30+00:00 | 0 | 1467 | 1467 | 0.0 | 424.35 |
| home | 2 | 2026-11-29T11:34:29+00:00 | 0 | 3150 | 3150 | 0.0 | 905.805 |
| coordinator | 2 | 2026-11-29T11:34:30+00:00 | 0 | 1467 | 1467 | 0.0 | 420.973 |
| home | 3 | 2026-11-29T11:35:29+00:00 | 0 | 3150 | 3150 | 0.0 | 907.056 |
| coordinator | 3 | 2026-11-29T11:35:30+00:00 | 0 | 1467 | 1467 | 0.0 | 426.823 |


Base rule (2026-09-03): beat the incumbent on correctness, or tie and win >=2x on gen tok/s. Hard-set rule: docs/plans/MODEL_BENCH_GEMMA4_26B_PLAN.md. `leaks` counts runs where deliberation or raw tool-call syntax reached `content`.
