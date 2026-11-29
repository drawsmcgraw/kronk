# M45 promotion: the gemma server on llama.cpp b12844

Coordinator, 2026-11-29. No tag and no container deploy: nothing that
ships in a release changed (bench script, tests, the `systemd/` reference
copy and docs). The change is the host unit, swapped at 11:46:54 UTC.

## What shipped

- `llama-gemma4-e4b` runs the official b12844 Vulkan tarball (sha256
  `e5b2a641…a90fe`, equal to GitHub's digest) from
  `~/pai/pai_workspace/llama-cpp/llama-b12844-vulkan`. Both unit lines
  (`Environment=LD_LIBRARY_PATH`, `ExecStart`) moved; flags unchanged.
  The installed unit equals `systemd/llama-gemma4-e4b.service` (`3c6e764`).
- `scripts/coordinator_model_bench.py` gains the music, cold-prompt,
  cache-pair, render and reasoning-off sets (`6230f93`, 17 tests).

## The swap

- Quiet-house check at 11:46: puck `0ac919` and `0ab117` idle, `satellite1`
  unavailable, no `media_player` playing; the last server request was the
  build's dev replay at 11:41; production's orchestrator took no chat
  request in the ten minutes before.
- The installed unit copied to the session scratchpad, both lines edited,
  `daemon-reload`, `restart`: `/health` 200 after 4 s.
- `/props` `build_info` `b12844-db1165480`, `total_slots` 4, `n_ctx`
  32768; the nine llama/ggml/mtmd libraries in `/proc/<pid>/maps` all from
  `llama-b12844-vulkan`.
- Production shims, non-music: `/voice/api/chat` ("what is two plus two"
  → "Four."), `/api/chat` ("what is the capital of France" → "Paris is
  the capital of France."), both 200.
- Journal since the swap (to 12:14): one error line, the memory-fitting
  line `M45-build.md` names; no other.
- Rollback: both unit lines back to `llama-b9611-vulkan`, `daemon-reload`,
  `restart` (the old directory is untouched).

## Checks

- Suite on `a459849` plus the test report: `8935 passed, 3 skipped, 62
  xfailed, 6 warnings in 233.35s`.
- Build (`M45-build.md`): every keep line passes, line 1 on the rerun
  (b12844 54/59 against b9611 52/59; first runs 51 against 57, b9611
  itself moving 5 between runs ten minutes apart; ruled noise). Cold
  prompt 3,363 against 1,578 tok/s; generation +4%; music calls 87/87 on
  both; idle 0% busy, 600 MHz on both.
- Test (`M45-e2e.md`, ITEM PASSES): music bench `m45-post` against
  `m43-post3`: no-call rows 3 → 0, regressions 0, coordinator round 1 p50
  2,268 → 1,411 ms, music round 1 p50 1,731 → 1,396 ms, request p50 2.44 →
  1.88 s. Voice replay `m45-post` against `m45-pre`: no new failure;
  executed p50 3.43 → 2.54 s. The M44 typed-play-after-an-exchange hang
  answers in under 3 s. Span timings intact.
- Docs: `README.md` (the server paragraph records b12844 and the A/B),
  `docs/features/model-locks.md` (the re-processing line now needs
  `-lv 4`), `docs/features/voice-pipeline.md` (the no-history cache miss
  is the LiteLLM hook's merge, not llama.cpp).

## Rulings at promotion

- Line 1 of the keep rule read on the rerun, as ruling 1.3 provides.
- The test's notes (a filler `query` "music" beside an artist; the garbled
  Fatboy Slim transcript; one slow misheard row) are resolver and routing
  questions, not the build's; no work in M45.
- Production keep figure: no production music run yet since the swap.
  Read with `music_stages.py report --since 2026-11-29T11:46:54Z`;
  model round p50s against the M44 figures. Recorded as a leftover.

## Testing cost

Design review 1 (found the unit's library line, which would have run the
new binary on the old libraries, and the hook merge behind #107). Build 1.
Test 1 (found nothing that happens). No fix round. Escapes: none.
