# M53 build report: the patch run does not decline on its own replay's noise, and says why when it declines

Build agent, 2026-12-07. Criteria: `docs/sprint/M53-criteria.md`. Evidence:
`docs/incidents/INVESTIGATION_2026-12-07_patch_run_declines.md`.

## Files changed

- `scripts/voice_replay.py`
  - Scope 1: `replay_row()` takes `claimed` (a set the run keeps across
    rows). After an executed row it reads HA's
    `assist_pipeline/pipeline_debug/list` for the target pipeline once, as
    before, and records every run at or after the row's `run-start` that
    no earlier row claimed, in time order, as `pipeline_run_ids`.
    `pipeline_run_id` is the first of them (always present in the record;
    `[]` and `None` when no run was found).
  - Scope 2: `snapshot_diff(a, b, aside=None)` sets aside a change whose
    state before or after is `unavailable` or `unknown` (new
    `AVAILABILITY_STATES`), unless the state after is in `ACTIVE_STATES`.
    A change set aside is appended to `aside` once per distinct change and
    printed in one line: `voice_replay: set aside <entity>: <before> ->
    <after> (availability, not something the replay can cause)`. Every
    caller passes the run's list: before a row against the baseline
    (`replay_row`), after a row, the end of the run (`replay`), the
    `--history` path (before and after each request, end of run) and
    `--answers` (end of run). Each result file lists them in
    `players.set_aside`. Without a list (the old two-argument call) the
    change is set aside silently.
  - Module docstring: the player check and the run-id fields.
- `scripts/upgrades.py`
  - Scope 1: `_own_runs()` claims every id in a row's `pipeline_run_ids`,
    falling back to `pipeline_run_id` for a row without the list.
  - Scope 3: `_replay_stopped(out, r)`: an exit-3 replay's reason is its
    JSON's `meta.stopped`, else `r.tail(200)`. Used in both exit-3 paths of
    `run_replay()` (the baseline's no-retry path and the verify path's
    "stopped N times" path), cut to 300 characters.
  - Scope 4: `record_night(ops, m, why)` appends `{"date": <local date>,
    "why": <cut to 120>}` to `months.<month>.nights` on every declined or
    not-started night: the blocked decline (rollback failed / out of
    step), the `run_declines` decline, the baseline decline
    (`_baseline_declined`), and a night whose components were all not
    started (`_not_started_why`: components sharing a reason named
    together). `nights_text(m)` renders them oldest first, `12-01 cause;
    12-02 cause`, within 700 characters, cutting each night's cause so
    every date shows. `month_ended_empty()` adds `Each night: …` to its
    body; the "never found a quiet moment" month-end notice (a month whose
    last night was a `run_declines` decline) adds the same. When notices
    are sent is unchanged.
- `tests/test_m53_patch_run_noise.py` (new, 17 tests).
- `docs/features/upgrade-cadence.md`, `docs/features/voice-regression-corpus.md`,
  `docs/incidents/INVESTIGATION_2026-12-07_patch_run_declines.md` (scope 5;
  the investigation also gets the correction below).
- `docs/bench/voice_replay_2026-12-07_115938_m53-check.json` (criterion 2's
  result).

## Tests (criterion 1) and how each failed on today's code

Run against HEAD's `scripts/voice_replay.py` and `scripts/upgrades.py`
(the two files stashed, the new test file kept): 13 failed, 4 passed.

| Test | On today's code |
|---|---|
| `test_an_availability_change_is_set_aside_and_printed_once[idle-unavailable]`, `[unavailable-off]`, `[unknown-idle]` | `AssertionError: assert [{'after': {'...ia_player.x'}] == []` (the two-argument call reports the change) |
| `test_a_real_player_change_still_counts[unavailable-playing]`, `[idle-playing]`, `[playing-paused]` | pass: a guard, these count today and must still count |
| `test_a_row_runs_when_a_player_went_unavailable_since_the_baseline` | `TypeError: replay_row() got an unexpected keyword argument 'aside'` |
| `test_a_row_records_every_run_it_started_and_the_next_row_does_not_claim_them` (three new runs on row 1, one of them after row 2's start; row 2 gets only its own) | `TypeError: replay_row() got an unexpected keyword argument 'aside'` (no claim set, no `pipeline_run_ids`) |
| `test_own_runs_claims_every_id_in_the_list_and_falls_back_to_the_single_id` | `AssertionError: assert {'01A', '01D'} == {'01A', '01B', '01C', '01D'}` |
| `test_held_runs_that_are_all_the_replays_are_not_the_households` (`house_busy()`, held ids all in the rows' lists, HA's list moved past them) | `assert ["voice_trace...run's replay"] == []` |
| `test_an_exit_3_decline_quotes_the_replays_stop_reason` | the summary quoted `skipped m4b-fetch…oken request carries no URL\nvoice_replay: wrote …`, not `meta.stopped` |
| `test_an_exit_3_with_no_stop_reason_in_its_json_falls_back_to_its_output` | pass: a guard (today's behaviour is the fallback) |
| `test_a_month_of_seven_declines_sends_one_notice_listing_seven_dated_causes` (December as it happened: house busy 12-01 to 12-04 and 12-06, replay stopped 12-05 and 12-07; one notice; seven dates in order) | `IndexError: list index out of range` (no `Each night:` in the body) |
| `test_seven_nights_never_quiet_list_each_night_in_their_one_notice` | `IndexError: list index out of range` |
| `test_a_not_started_night_is_recorded_with_its_components_named_together` | `KeyError: 'nights'` |
| `test_a_change_set_aside_without_a_list_prints_nothing` | `AssertionError: assert [{'after': {'...y_id': 'm.x'}] == []` |
| `test_the_list_fits_the_cut_and_every_date_shows` | `AttributeError: module 'upgrades_m18' has no attribute 'nights_text'` |

The two `replay_row` tests fail on the missing interface rather than an
assertion: today's code has no claim set and no list to assert on.

Existing upgrade and replay tests (`tests/test_m18_*.py`,
`tests/test_voice_replay.py`): 498 passed with the change, unchanged.

## Criterion 2: the live dry-run replay on dev, once

Before: `docker exec kronk-tool_service-dev-1 printenv MUSIC_DRY_RUN` → `1`;
`/dev/api/status` → `music_dry_run True`.

`python3 scripts/voice_replay.py --label m53-check`, 11:59:38Z to 12:02:55Z,
exit 1 (row failures; not stopped):

```
voice_replay: {'pass': 140, 'xfail': 22, 'skip': 5, 'fail': 4, 'xpass': 2}; executed 75, checked read-only 93; players unchanged (16 checked)
```

No availability change came up: no `set aside` line, `players.set_aside`
is `[]`, `meta.stopped` absent.

Tracer comparison (`docker logs --since 2026-12-07T11:59:30Z
kronk-voice_tracer-1`, read at 12:04:05Z, after its last batch for the
window at 12:03:26; `voice run <id> (<pipeline>): intent` lines):

| | count |
|---|---|
| tracer runs in the window | 36, all `(kronk-dev)` |
| claimed (in the union of the rows' `pipeline_run_ids`) | 36 |
| unclaimed | 0 |
| rows' `pipeline_run_ids`, union | 75 ids for 75 executed rows, none claimed twice |
| voice_tracer's state file `held` at 12:04 | 18, all claimed |

The tracer logs fewer runs than the replay made (36 of 75): it reads
HA's 10-run debug list once a minute and the replay runs about 25 a
minute.

### What the live data says about the cause (correction to the investigation)

No row in this replay started more than one run. The 12-07 baseline
(`data/upgrades/runs/20261207T083351Z-replay-baseline.json`) shows the
mechanism: 63 executed rows, 46 distinct `pipeline_run_id`s; ten ids
were shared by 2 to 5 rows (`01M97TFP1EDT3T67TM7XE49EZP`: five rows,
`eval-what-song-is-this` through `eval-skip-the-current-song`, latencies
0.02 to 0.03 s). The old rule compared run timestamps against the row's
`run-start` cut to the second, so every row starting in the same second
took that second's earliest run, an earlier row's, and its own run went
unclaimed. Each of the six unclaimed ids in the investigation sits next to
such a row. Claiming each run once across rows (scope 1) fixes this
whatever the reason a run is unclaimed.

Estimate for today's replay under the old rule (each row's start taken as
its first run's ULID time cut to the second): 58 distinct ids for 75 rows,
17 runs unclaimed, 4 of them among the tracer's 36. With the change: 0.
The criteria's "some rows start more than one run" was the investigation's
inference; the decision ("claim by the replay, once per run") stands
unchanged. Added to the investigation doc.

### Row results

The 4 failures are row results, not the guard or the run ids (the row
comparison code is unchanged): `eval-what-song-is-playing-in-the-kitchen`
(failed in the 12-07 baseline too), `inc-1119-get-a-grit-aerosmith-basement`
and `inc-1204-sea-monster-album-office` (failed in the 12-05 m48-post
replay; checked read-only, HA trigger catchall), and
`m19-hey-ask-kronk-whats-playing` (passed 12-05 and 12-07; today called
`['coordinator:ask_music', 'music:play_music', 'music:play_music']`, the
dev model's routing). A patch-run baseline that fails a row is not a
decline; a row that passed in the baseline and fails after an upgrade is.

## Criterion 3: `scripts/upgrade_minor.sh --dry-run`

12:04:13Z, about a minute after the replay, exit 0. The dry run takes no
baseline (no replay), so it has no rows to claim from; what it shows,
verbatim:

```
12:04:21Z voice_tracer: set aside 10 held run(s) on kronk-dev or from this run's replay
12:04:21Z nginx: set aside 75 request(s) on the dev path (/dev/) and 0 of this run's own (User-Agent kronk-upgrade/20261207T120413Z-7cdd8096901d)
12:04:21Z a real run now would DECLINE: outside the night window 02:00-05:00 local (now 07:04): the timer tries the next night; working tree not clean (5 path(s): scripts/upgrades.py, scripts/voice_replay.py, docs/bench/voice_replay_2026-12-07_115938_m53-check.json, docs/upgrades/2026-12-07-vetting.md, tests/test_m53_patch_run_noise.py); voice_tracer holds 8 run(s) in the correction window that are not on kronk-dev or from this run's replay
12:04:21Z dry run: nothing written, nothing changed, nothing sent
```

The 18 held runs were all this replay's (all 18 in its `pipeline_run_ids`);
10 were still in HA's 10-run list, 8 had rolled off it. With no baseline
the dry run cannot claim those 8, so it reports them as the household's.
In a real run the baseline replay's rows are claimed before the per-component
house check, which is where 12-01 to 12-04 and 12-06 went "not started";
`test_held_runs_that_are_all_the_replays_are_not_the_households` covers
that check. The pre-baseline check (`run_declines`) has only HA's list to
go on, so a real run started within the correction window of a replay
(about 2 minutes here: held 12:00:51, emitted 12:02:36) declines on it.
At 03:30 nothing else runs `kronk-dev`.

## Suite

`./scripts/run_tests.sh`: `9228 passed, 3 skipped, 64 xfailed in 235.05s (0:03:55)`

## Not settled / for the coordinator

- **"Within the body's existing cut."** Read as: the list of nights lives
  under the existing 700-character cut, each night's cause shortened so
  all dates show (7 nights: about 90 characters each). The month-end body
  keeps its `Reasons:` (the last night's, cut 700) and adds `Each night:`
  after it, so the body can grow by up to about 715 characters. Dropping
  `Reasons:` for the list would have cut the last night's specific cause
  (an existing F7 test asserts it in full). The last night appears in both.
- **The "never found a quiet moment" notice** (a month whose last night
  is a `run_declines` decline) is a month with nothing applied that does
  not go through `month_ended_empty()`; it gets the same `Each night:`
  list. Its title, id and timing are unchanged.
- **Criterion 4, timing.** A real run started within about 2 minutes of a
  live replay declines on the replay's held runs at the pre-baseline
  check (a dry run replays nothing, so a dry run followed by the real run
  is fine). Outside 02:00-05:00 local, `--ignore-month` alone declines
  "outside the night window"; `--ignore-window` exists
  (`scripts/upgrades.py:5`).
- `docs/upgrades/2026-12-07-vetting.md` appeared untracked in the tree
  during the build (criterion 4's file, not this build's); left as found,
  not committed, so the tree is clean except for it.
