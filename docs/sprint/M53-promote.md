# M53 promotion: the patch run does not decline on its own replay's noise, and says why when it declines

Tag `item-M53` (tree at `722f39d`), not deployed as its own release: the
change is in `scripts/voice_replay.py` and `scripts/upgrades.py`, which run
from the working tree; no image carries them. Production moved during
criterion 4 to `upgrade-20261207T131652Z-searxng` (the patch run's own
tag; `deploy_tag.sh status`), which differs from `item-M51` in the
searxng pin and in paths that do not reach the Kronk containers.
Coordinator's checks.

## Before the tag

- The build's diff read against the criteria: scopes 1 to 5 as written
  (`docs/sprint/M53-build.md`). 17 new tests in
  `tests/test_m53_patch_run_noise.py`, each shown failing on the code
  before the build.
- Correction from the build: on 12-07 the unclaimed runs came mostly from
  rows sharing a run id (start time cut to the second), not from rows
  starting several runs. Claiming each run once covers both. The
  investigation doc carries it.
- Build's live check (criterion 2): 36 tracer `kronk-dev` runs in the
  replay's window, 36 claimed, 0 unclaimed.
- Suite on the tree tagged: `9228 passed, 3 skipped, 64 xfailed, 6
  warnings in 235.83s`.

## Live (criterion 4), once

1. `scripts/upgrade_minor.sh --dry-run`, 2026-12-07 11:54Z and again
   13:16Z: the same three images (grafana 13.2.4 -> 13.2.6, searxng
   2026.11.9-57ff753ad -> 2026.11.23-a7163d091, litellm v1.88.1 ->
   v1.88.6); lockfiles report only.
2. Vetting of every version, `docs/upgrades/2026-12-07-vetting.md`: all
   three clean, nothing held back.
3. Named to Drew: two full production redeploys (searxng, litellm), no
   HA restart. Drew: "Upgrade it now."
4. `scripts/upgrade_minor.sh --ignore-month --ignore-window`, run
   `20261207T131652Z`, exit 1 (`done: rolled_back`). It took its
   baseline (offline corpus, live replay: no decline on its own runs) and
   started every component:
   - grafana: `FAILED: live replay: 1 row(s) passed before and fail now:
     eval-shuffle-the-anime-bangers-playlist-on-sonos`; `rolled back and
     verified: grafana 13.2.4`. The row's `player` check failed: the
     model dropped "on Sonos Move Derp" and the target fell back to the
     origin's office speaker. The same row passed in the baseline and in
     the litellm replay. Grafana is not in the voice path: a chance
     model failure, not the upgrade (leftover #163).
   - searxng: `verified: searxng 2026.11.23-a7163d091 kept`. Deployed by
     tag; a web search through `/api/chat` afterwards returned results.
   - litellm: `FAILED: replay row m4b-upgrade-the-magic-mirror changed a
     player after it executed` (`media_player.home_assistant_voice_0ac919_media_player`
     `idle` -> `playing`); `rolled back and verified: litellm v1.88.1`.
     A real stop: HA history shows the kitchen puck's satellite
     `listening` at 13:42:41Z and 13:44:56Z, and the voice-run record holds
     a household run at 08:42:41 local. A person was using it.
   - Notice: `Kronk upgrade: 1 upgraded, 2 rolled back`.
   - Every per-component house check set aside only `kronk-dev` runs and
     dev-path requests (18, 23, 18 held runs). None was read as the
     household's.
5. Shims after the run: `/voice/api/chat` "Four.", `/api/chat` "Two plus
   two is four."

The run took its baseline and started its components, which is the
criterion. December is marked done (`attempts: 8`); grafana and litellm
wait for a retry (leftover #164, Drew's timing).

## Testing cost

One build (17 tests, the live replay check, a dry run of the patch run).
No test round, no fix round (tier 1). Escapes: none.

## Left over

- #162: the house check before the baseline knows only HA's 10-run list.
  A by-hand run therefore waits a few minutes after any replay.
- #163: a non-voice component (grafana) is gated on the voice replay, so
  a chance row failure rolls it back.
- #164: grafana 13.2.6 and litellm v1.88.6 are still to apply.
- Decision #161 closed: Drew wants the advisory check automatic, queued
  as M54.
