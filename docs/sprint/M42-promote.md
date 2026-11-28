# M42 promotion checks

Coordinator, 2026-11-28. Tag `item-M42` at `ecbcf7b` (build `fbf9bb6`,
fix 1 `fb8b75b`). Deployed with `scripts/deploy_tag.sh deploy item-M42`
at about 16:38 UTC: nginx, orchestrator, tool_service, litellm, searxng
and voice_tracer recreated from the tag. Home Assistant and Music
Assistant were not touched.

| Check | Result |
| :-- | :-- |
| Suite on the tagged tree | `===== 8734 passed, 3 skipped, 62 xfailed, 6 warnings in 227.07s (0:03:47) ======` |
| Before the deploy | no Music Assistant player playing or buffering (four Shields on TV apps, not MA); no `assist_satellite` busy |
| Plan | live config valid against item-M42's schema; the one shipped-default difference (`music.yaml` `stripped_request`, absent from production's live file, read as false either way) predates M42 |
| Deploy script's own checks | `ok /api/status`, `ok /api/chat (shim)`; every `kronk` container `tag item-M42` |
| Both shims | "What is the weather tomorrow?" on `/api/chat` and `/voice/api/chat`: both answered with tomorrow's forecast (partly sunny, high 59°F) |
| Criterion 2 on production | the `llm.gemma-4-e4b` span of that request: `llama.prompt_n` 2112, `llama.prompt_ms` 1250, `llama.cache_n` 0, `llama.predicted_n` 65, `llama.predicted_ms` 539, `llama.draft_n` 72, `llama.draft_n_accepted` 40; `gen_ai.usage.input_tokens` 2112 = 2112 + 0, output 65; ms figures are ints |
| Voice tracer | `connected to HA; pipelines=['Home Assistant', 'kronk', 'Full local assistant', 'kronk-dev']`, healthy; state file loaded (2000 run ids) |
| Report once over production, today | `music_stages.py report --since 2026-11-28 --until 2026-11-29`: 8 voice runs (kronk 2, blueprint 3, blueprint_then_kronk 1, ha_local 2); the Modern Times hand-off joined, `llm_home_round_1` 4533, `music.resolve` 591, verify 1055 |
| Criterion 9, live music run | **not yet seen.** No music request reached production after the deploy while the item was open; agents make no sound and the coordinator plays nothing on the house's speakers. Left over (below): the first real music run after 16:38 UTC must carry the hand-off join, `music.speech_to_playing_ms` with source `player_state` (Kronk path) or `bp_wait` (blueprint), a verdict, and data in the three live-only Music panels |

The baseline M43 and M44 start from (`docs/bench/music_stages_2026-11-28_prod-baseline.md`,
production 2026-11-17 to 2026-11-28, 47 music runs): end of speech to
playing, blueprint p50 1,752 / p90 5,020 ms (13 runs); hand-off p50 8,365
/ p90 13,498 ms (18 runs). On the hand-off the largest stage is the home
agent's first LLM round (p50 4,568 ms); the Kronk verify's own poll lag is
p50 1,003 / p90 1,004 ms (n 20), the 1 s sleep before its first look. Dev
bench (`docs/bench/music_stages_2026-11-28_dev-baseline.md`): 100 rows,
row latency p50 2.92 s / p90 6.77 s; 51 rows lost their tool side to the
offline `satellite1` (leftover #112).

Rollback: `scripts/deploy_tag.sh deploy item-M37`, the tag the `kronk`
containers ran before. Nothing
stored changed: the voice-run record and its exporter were not touched;
the new figures are span attributes in Tempo.

## Testing cost

- Design review: one agent, 10.8 minutes. Found what happens: LiteLLM
  v1.88.1 drops llama.cpp's `timings` with `include_usage` (the probe
  confirmed it), which moved M42 to tier 3; the hand-off join held 28 of
  28.
- Build: one agent; suite `8725 passed`.
- Test round 1: one agent, about 30 minutes with the production report
  and the 11-minute dev bench. Found one thing that happens (B1: the LLM
  timings panel could never show data, Tempo returns no series for a
  float quantile) and three misleading readings of the report (S1 to S3),
  all fixed in fix round 1.
- Fix round 1: one agent; suite `8734 passed`.
- Narrow retest (tier 3): one agent, about 15 minutes. Found nothing that
  happens; three notes.
- One fix round in all; no second round ordered.

## Left over

- #112 (coordinator): bench rows with no room fall to the offline
  `satellite1`; M43's before-bench settles the room.
- #113 (coordinator): the Stages dashboard's "LLM time to first token by
  model" panel has B1's fault on `kronk.ttft_ms` (predates M42).
- The first live music run after the deploy (criterion 9), recorded as a
  leftover with this promotion.
- `M42-e2e2.md` N8: "Suspected wrong successes: 0" over data from before
  the deploy means nothing was measured; it reads true from now on. No
  work.
