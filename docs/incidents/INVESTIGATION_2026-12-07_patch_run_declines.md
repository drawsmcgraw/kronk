# Investigation 2026-12-07: the monthly patch run declined every night of December

Status: root causes found; fixed by M53 (`docs/sprint/M53-criteria.md`,
`docs/sprint/M53-build.md`).

## Symptom

HA push to Drew's phone, 2026-12-07 03:40 local:

> Kronk upgrade: this month's patch run applied nothing
> 7 attempts in 2026-12; applied nothing: the baseline (offline corpus,
> live replay) could not be taken. Reasons: live replay cannot run: replay
> could not complete (exit 3: stopped by the player or dry-run check):
> skipped m4b-fetch-and-run-on-the-mirror: typed link; a spoken request
> carries no URL voice_replay: wrote /home/drew/git-repos/drawsmcgraw/…

Drew read it as "something went wrong with the backup last night". The
backups were fine (below); this is `kronk-upgrade-minor.service`
(`scripts/upgrade_minor.sh` → `scripts/upgrades.py`, M18).

## What was checked and ruled out

- Weekly recordings archive, 2026-12-07 01:07: exit 0, `Moved 57
  recording(s) (7.7 MB); 91 remain local`, voice-run record
  `voice_runs-2026-12-07.db (245 runs, 0 labels, 1.5 MB) written and read
  back`. On the share: 113 recording files (the run's own count), the
  `.db` at 1,536,000 bytes. The `#recycle` folder at the share root is the
  Synology recycle bin (`docs/features/backups.md`, Drew 2026-11-21).
  Monthly config tar: next due the 10th. Stale check ok 12-05, 12-06.
- Home Assistant's own backup: never configured (all `backup` sensors
  `unknown` since 2026-11-18).
- The failed `kronk-music-canary.service` (2026-12-06 07:01, YouTube
  Music) predates M50 and is unrelated.

## Timeline (patch run, local time)

| Night | Outcome (journal) |
|---|---|
| 12-01 03:36 | baseline taken; `not started: house busy: voice_tracer holds 2 run(s) in the correction window that are not on kronk-dev or from this run's replay` |
| 12-02 03:37 | same, 3 runs |
| 12-03 03:30 | same, 5 runs |
| 12-04 03:33 | same, 5 runs |
| 12-05 03:39 | `declined: live replay cannot run … (exit 3 …)`; replay `stopped`: `media_player.xbr_49x800d` `unavailable` → `off` after `plan-orbital-station-youtube` |
| 12-06 03:38 | house busy, 6 runs |
| 12-07 03:33 | `declined … (exit 3 …)`; replay `stopped`: `media_player.sonos_move_derp_2` `idle` (Lovetalk) → `unavailable` after `m19-ask-kronk-search-the-web` |

The voice-run record (`~/.local/state/kronk-voice/voice_runs.db`) has no
run in any of these windows: nobody spoke.

## Root causes

1. **House check counts the replay's own extra runs as the household's**
   (12-01 to 12-04, 12-06). `house_busy()` → `_held_not_ours()`
   (`scripts/upgrades.py:1305`) sets aside a held run when its id is a
   replay row's `pipeline_run_id` (`_own_runs`, :1685) or is in HA's
   `pipeline_debug/list` for `kronk-dev`. Some rows start more than one
   pipeline run; HA keeps only the last 10 runs per pipeline, so by the
   time the check runs (about 3 minutes after the replay) the extras are
   in neither set. Evidence, 12-07's replay (`data/upgrades/runs/
   20261207T083351Z-replay-baseline.json` against `kronk-voice_tracer-1`'s
   log, 08:30–09:00Z): the tracer held 28 runs, all `(kronk-dev)`; 6 are
   no row's `pipeline_run_id` (`01M97TFECF1TNN9GBGYPRG0JJH`,
   `01M97TFJ92Q1PCRRQ7JYGA9CEJ`, `01M97TFJBAGGQ5ZBCCTW9FMBX0`,
   `01M97THDWQS2C2V5YP2N46SJ8K`, `01M97THDYH5E0Q7ADQ3FWD3VMF`,
   `01M97TJ9QKHCAVA33KQF5XVJMV`), three of them music plays. That matches
   the 2–6 "household" runs of the other nights. The tracer's state file
   (`data/voice_tracer_state.json`) lists held ids only, no pipeline. The
   tracer's logs for 12-01 to 12-06 are gone (container recreated by M51's
   deploy, 2026-12-06 14:57), so those nights are inferred, not shown.
2. **The replay's player guard stops on a device dropping on or off the
   network** (12-05, 12-07). The guard treats any change of any
   `media_player` between rows as a possible real action. A TV going
   `unavailable` → `off` and a battery Sonos Move going `idle` →
   `unavailable` are availability changes the replay cannot cause.
3. **The push names the wrong cause** (tenet 7). It quotes the replay's
   last stderr line (`skipped m4b-fetch-and-run-on-the-mirror: typed
   link…`), not the replay's `stopped` reason, and it says nothing of the
   five house-busy nights.

## Hypotheses

- A household voice run at 03:40 (ruled out: the voice-run record is
  empty in every window).
- Held runs on another pipeline (ruled out for 12-07: all 28 are
  `kronk-dev`).

## Effect

No patch was applied in December. The seventh attempt was the month's
last (`max_attempts`; `month_ended_empty`, `scripts/upgrades.py:3140`
sets the month done), so nothing more runs until January unless
`scripts/upgrade_minor.sh --ignore-month` is run. Without a fix, January
declines the same way. Nothing in production is broken. The report
shows patch releases waiting (lockfiles, report-only; images per
`scripts/upgrade_rules.toml`).

## Fix

Fixed by M53: the replay claims every `kronk-dev` run once across rows
(`pipeline_run_ids`), the player check sets availability changes aside,
an exit-3 decline quotes the replay's `meta.stopped`, and the month-end
notice lists each night's cause.

Correction found in the build (M53 build report): on 12-07 the unclaimed
runs came less from rows starting several runs than from rows sharing an
id. 63 executed rows carried 46 distinct `pipeline_run_id`s: rows that
ran a few hundredths of a second apart started in the same second, the
old rule compared against the row's start cut to the second, and each
such row took the earliest run of that second, an earlier row's, leaving
its own unclaimed. Claiming each run once covers both.

Originally: Candidate: one work item in the upgrade tooling: the
replay records every `kronk-dev` run started during a row as its own; the
player guard ignores transitions to or from `unavailable`/`unknown`; the
notice quotes the stop reason and each night's cause.

## What would have caught it sooner

By design a month of declines sends one notice, after the last attempt
(F7; the nights before log "nothing was changed or tried; no notice").
That notice carries only the last night's reason, so the five house-busy
nights were invisible from the phone. A notice listing each night's
cause would have pointed at both faults on 12-07.
