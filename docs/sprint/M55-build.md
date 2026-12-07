# M55 build report: the monthly patch run re-asks a replay sentence that fails once before it rolls back, judges telemetry components on their health alone, and quotes the failing test when the suite fails

Build agent, 2026-12-07. Criteria: `docs/sprint/M55-criteria.md`.

## Files changed

- `scripts/upgrades.py`
  - Suite quote (criterion 3): `suite_quote(out)` returns pytest's
    FAILED/ERROR lines and its final summary line (`N failed, M passed …
    in Xs`, with or without the `=` rule; `no tests ran in …`) from stdout.
    `suite_failed(ctx, t, label)` writes the whole output (exit code,
    stdout, stderr) to `runs/<stamp>-suite-<label>.txt`, logs one
    `suite: <line>` per FAILED/ERROR line and the summary, then
    `suite exit <rc>; output in <path>`, and returns the reason: up to 8
    FAILED/ERROR lines (`SUITE_QUOTE_LINES`), each cut to 120 characters,
    `and N more` past 8, the summary line, `output in <path>`. With
    neither: `exit <rc>[ (timed out)| (could not start)], no pytest
    summary in its output; stdout ends: <last 3 lines> | stdout was
    empty; read <path>`. Stderr is never in the reason. Used by
    `verify()` (label = component name) and the baseline (label
    `baseline`); `Result.tail()` is no longer used for either.
  - Telemetry (criterion 2): `VERIFY_MODES = ("full", "stack")`,
    `verify_mode(comp)` (default `full`). `load_rules()` refuses any other
    value: `component <name>: verify = '<v>', not one of ('full', 'stack')`.
    `verify()` returns after image, health and HA's checks for a `stack`
    component, logging `verify = stack: image, health and stack checks
    only (no suite, no replay)`. `needs_baseline(todo)`: the baseline runs
    unless every planned component is `stack`; otherwise the log says
    `baseline: none (every component to apply is verify = stack: no
    suite, no replay)`.
  - Re-ask (criterion 1): `reask(ctx, label, ids)` replays the regressed
    rows once by id under label `upgrade-<name>-reask` into
    `runs/<stamp>-replay-<name>-reask.json` and returns (failed again,
    passed when asked again, why it did not complete). Exit 2, exit 3
    (quoting `meta.stopped` as `run_replay` does), a row with
    `player_change`, an unreadable result, or a row missing leaves every
    asked row failed, with the cause. Any status but `pass`/`xpass` is a
    failure. Its rows go through `_own_runs` (also on every early return).
    `verify()` re-asks after `replay_regressions()` (flappers are already
    excepted, so never re-asked). Outcomes:
    - all pass: kept; log `replay row <id>: failed once, passed when asked
      again`; `ctx.replay_note` (the kept outcome's detail, so the notice)
      gets `live replay: N row(s) failed once, passed when asked again: <ids>`;
    - some fail again: `live replay: N row(s) passed before and failed
      twice (asked again once): <ids>` (plus the once-only rows, if any);
    - did not complete: `live replay: N row(s) passed before and fail now:
      <ids>; the re-ask did not complete (<cause>)`.
  - Dry run: the `would do` header no longer claims one verify for all;
    each component gets `    verify full: suite and replay` or
    `    verify stack: image, health, stack checks`, then `baseline: would
    take one (offline corpus, live replay) before any change` or
    `baseline: none would be taken (every component to apply is verify =
    stack)`.
  - Header: steps 5 and 6 say the baseline is skipped for an all-stack
    run, what `stack` verifies, the re-ask and its file, and where a
    failed suite's output goes.
- `scripts/upgrade_rules.toml`: `verify = "stack"` on `tempo` and `grafana`
  with the comment "Telemetry: no voice or chat request passes through it,
  so it is verified by image, health and its stack's checks only; no suite,
  no voice replay (M55)."; a `verify` entry in the key list at the top.
- `docs/features/upgrade-cadence.md`: step 7 (no baseline for an all-stack
  run; the suite quote), step 8's verify bullet (stack components, the
  re-ask, its file and label, its outcomes), "Reading a run's log" (the
  re-ask and suite files), a new "A failed suite" subsection (what is kept,
  logged and quoted; the dry run's verify lines), two blog hooks.
- `tests/m18_helpers.py`: `rules()` takes `verify_as_filed=False` and drops
  each component's `verify` unless asked. See "Decided here", 1.
- `tests/test_m55_patch_run_verify.py`: new, 24 test functions, 35 cases.

## Evidence per criterion

### 1. Re-ask

Tests (FakeOps, replay stubbed per label):

- `test_a_row_that_fails_once_and_passes_when_asked_again_keeps_the_component`:
  row-b fails once, passes on the re-ask; tempo is kept on 3.1.2; the log
  has `replay row row-b: failed once, passed when asked again`; the notice
  body names row-b and the phrase; the only re-ask call is
  `("replay", "upgrade-tempo-reask", False, ("row-b",))`; the
  `-replay-tempo-reask.json` file exists.
- `test_a_row_that_fails_again_rolls_back_and_says_it_failed_twice`: rolled
  back to 3.1.1, the detail and the notice say `failed twice` and name
  row-b; one re-ask.
- `test_a_reasked_row_with_any_status_but_pass_or_xpass_failed_again`
  (error, skip, xfail, no status) and `test_an_xpass_on_the_reask_counts_as_passing`.
- `test_only_the_regressed_rows_are_asked_again`: row-a and row-c regress,
  row-b passes throughout; the stub sees `("row-a", "row-c")` once.
- `test_a_flapper_is_not_asked_again` (guard).
- `test_a_reask_that_cannot_complete_rolls_back_with_its_cause`: exit 3
  (the cause is the result's `meta.stopped`), exit 2, a player change, a
  file that is not JSON, exit 124 with no file, a result with no row for
  the asked id. Each rolls back; the detail has `the re-ask did not
  complete`, the cause and the row.
- `test_the_reasks_own_runs_are_the_runs_not_the_households`: after
  tempo's re-ask (whose fake rows leave held runs in voice_tracer), grafana
  still starts and is kept: the house check set the re-ask's runs aside.

### 2. Telemetry

- `test_the_rules_file_marks_tempo_and_grafana_stack_and_nothing_else`:
  the raw TOML has `verify` on exactly `{"tempo": "stack", "grafana":
  "stack"}`; `load_rules()` agrees.
- `test_an_unknown_verify_value_is_refused_with_the_component_named`:
  `component tempo: verify = 'quick', not one of ('full', 'stack')`.
- `test_a_stack_component_runs_no_suite_and_no_replay_and_failing_ones_do_not_roll_it_back`:
  with the suite failing and a replay that would regress, tempo (as filed)
  is kept on 3.1.2; no `run_tests` call and no replay call at all (no
  baseline); the log has `baseline: none` and `verify = stack`.
- `test_a_stack_component_with_a_failing_health_check_still_rolls_back`:
  `http://localhost:3200/ready: HTTP 500` rolls it back.
- `test_one_full_component_among_stack_ones_takes_the_baseline_and_the_stack_ones_still_skip`:
  grafana full, tempo stack; replay labels are exactly
  `["upgrade-baseline", "upgrade-grafana"]`, `run_tests` twice (baseline,
  grafana); both kept. A replay stub that refuses any `upgrade-tempo*`
  label proves tempo was never replayed.
- `test_the_rollbacks_own_check_is_unchanged_for_a_stack_component` (guard).

### 3. Suite quote

The fixture is pytest's `-q` shape (progress dots, FAILURES block, `short
test summary info`, one FAILED line, `1 failed, 4988 passed, 22 skipped, 3
warnings in 231.40s (0:03:51)`) with the 14:12:55Z pytest-asyncio
deprecation warning on stderr, reconstructed in full from the log's two
lines. The real suite's last line today has the same shape (`9309 passed,
3 skipped, 64 xfailed, 6 warnings in 237.49s (0:03:57)`, below).

- `test_a_failed_suite_in_verify_quotes_the_failed_line_and_the_summary_and_keeps_the_output`:
  the rollback detail and the notice carry the FAILED line and the summary
  and no warning text; `<stamp>-suite-tempo.txt` holds stdout and stderr
  whole; the log has `suite: FAILED …` and `suite exit 1; output in <file>`.
- `test_a_failed_baseline_suite_declines_quoting_the_failed_line_and_the_summary`:
  `last_run.summary` starts `offline corpus fails before any change: `,
  carries both lines, no warning; `<stamp>-suite-baseline.txt` written.
- `test_the_1412_failure_fed_through_yields_a_reason_without_the_warning`:
  stdout empty (it was dropped on 12-07 and is unknown), stderr the
  warning: the reason says `no pytest summary in its output; stdout was
  empty`, names the file, and holds none of `warnings.warn`,
  `PytestDeprecationWarning`, `fixture loop scope`.
- `test_a_crash_before_pytest_quotes_the_end_of_stdout_and_names_the_file`:
  a conftest ImportError (exit 4): the reason quotes `ModuleNotFoundError:
  No module named 'fastembed'`, says `exit 4, no pytest summary in its
  output`, names the file, no warning.
- `test_the_reason_keeps_the_failed_line_the_summary_and_the_file_inside_the_notices_cut`:
  state under `data/upgrades` as in production, a 300-character FAILED
  line, `rollback()`'s 300 cut: the test id, the summary and `output in
  data/upgrades/runs/<stamp>-suite-litellm.txt` all survive.
- `test_a_suite_timeout_says_so`, `test_more_than_eight_failed_lines_quote_eight_and_log_every_one`
  (8 quoted, `and 3 more`, 11 log lines),
  `test_suite_quote_reads_pytests_short_summary_and_final_line` (the `-q`
  shape, a collection ERROR with the `=`-ruled `1 error in 0.52s`, `no
  tests ran`, nothing).

### Dry-run lines

- `test_the_dry_run_says_each_components_verify_and_that_no_baseline_would_be_taken`
  (two `verify stack` lines, `baseline: none would be taken …`, no status
  file, no runs dir) and
  `test_the_dry_run_says_a_baseline_would_be_taken_for_a_full_component`.

### New tests against the code before the build

The new test file and the new `tests/m18_helpers.py` copied into a
throwaway `git worktree` at `2ae8aa4` (removed after):

```
32 failed, 3 passed in 1.12s
```

The three that pass before the build are guards on behaviour that must not
change: `test_a_flapper_is_not_asked_again`,
`test_a_stack_component_with_a_failing_health_check_still_rolls_back`,
`test_the_rollbacks_own_check_is_unchanged_for_a_stack_component`.

### 4. Live, read-only

Dev pair before the replay:

```
kronk-orchestrator-dev-1: 1
kronk-tool_service-dev-1: 1
```

(`docker exec <c> printenv MUSIC_DRY_RUN`.)

`scripts/upgrade_minor.sh --dry-run --ignore-month`, exit 0. Only litellm
is pending tonight: grafana is on 13.2.6 since the 13:53Z run (13.2.7 is
younger than `min_age_days`), tempo has nothing newer. The relevant lines:

```
23:57:09Z   tempo                      3.1.1                  CURRENT   no newer release inside the minor line
23:57:09Z   grafana                    13.2.6                 CURRENT   newer minor releases exist, none taken yet
23:57:09Z   litellm                    v1.88.1                UPGRADE   v1.88.1 -> v1.88.6 (released 2026-08-11, 118 days; registry 2026-08-09); vetted: 1 carried (GHSA-g5ff-637f-6q2m)
23:57:09Z would do, in order (each its own commit):
23:57:09Z   litellm: docker-compose.yml: v1.88.1 -> v1.88.6; commit 'upgrade: litellm v1.88.1 -> v1.88.6'; docker pull ghcr.io/berriai/litellm:v1.88.6 (digest checked); git tag upgrade-<run time>-litellm; deploy_tag.sh deploy it (a full production redeploy; rollback: pin back, deploy upgrade-20261207T131652Z-searxng, another)
23:57:09Z     verify full: suite and replay
23:57:09Z baseline: would take one (offline corpus, live replay) before any change
23:57:09Z a real run now would DECLINE: outside the night window 02:00-05:00 local (now 18:57): the timer tries the next night; working tree not clean (5 path(s): docs/features/upgrade-cadence.md, scripts/upgrade_rules.toml, scripts/upgrades.py, tests/m18_helpers.py, tests/test_m55_patch_run_verify.py); media_player.upper_shield is playing; media_player.upper_shield_2 is playing
23:57:09Z dry run: nothing written, nothing changed, nothing sent
```

The `stack` line is not shown live because no stack component is pending;
the dry-run tests cover it. Writes nothing:

```
a3a956683b4e66cb07249dfc57754ed0  data/upgrades/status.json    (before)
a3a956683b4e66cb07249dfc57754ed0  data/upgrades/status.json    (after)
```

`data/upgrades/runs` held 26 files before and after; `git status --short`
showed only this build's five paths, as before the dry run.

One re-ask by hand on dev, `python3 scripts/voice_replay.py --label
m55-reask --id eval-what-s-playing-on-the-kitchen --out <scratch>/m55-reask.json`,
exit 0:

```
voice_replay: pipeline kronk-dev → http://localhost/dev/voice, dry-run on, 1 rows (172 not selected)
  s skip  skipped    eval-what-s-playing-on-the-kitchen
voice_replay: {'skip': 1}; executed 0, checked read-only 0; players unchanged (16 checked)
  skipped eval-what-s-playing-on-the-kitchen: fuzzy local match (HassClimateGetTemperature) while a player is active; not executed
voice_replay: wrote /tmp/claude-1000/s/370057973385/scratchpad/m55-reask.json
```

One row, status `skip`, dry-run on, players unchanged. The Shields were
playing (the dry run above names both), so the replay skipped the row
rather than executing it. See "Not settled", 1.

No real patch run was made.

### 5. Docs

`docs/features/upgrade-cadence.md` and the header of `scripts/upgrades.py`
as listed above; they say the same: stack = image, health, stack checks;
no baseline for an all-stack run; re-ask once by id, own file and label,
regression only if it fails twice; failed suite output in
`runs/<stamp>-suite-<baseline|name>.txt`, reason quotes FAILED/ERROR lines
and the summary, never stderr.

### 6. Suite

`./scripts/run_tests.sh -q -p no:cacheprovider`:

```
9309 passed, 3 skipped, 64 xfailed, 6 warnings in 237.49s (0:03:57)
```

## Decided here (the criteria did not)

1. **The old tests keep tempo as their full-verify stand-in.** With
   `verify = "stack"` on tempo and grafana, 25 existing tests failed: they
   use tempo/grafana (the only compose components in the fake house) to
   exercise the baseline, the suite and the replay. Rather than move 25
   tests to a Kronk-stack component, `rules()` in `tests/m18_helpers.py`
   drops `verify` by default and takes `verify_as_filed=True` for the file's
   own values; the M55 tests use it, and one test reads the rules file
   itself. Those 25 now pass unchanged.
2. **FAILED lines are cut to 120 characters in the reason** (whole in the
   log and the file), and the file is given as `output in <path>`, so one
   FAILED line, the summary and the path fit `rollback()`'s 300-character
   cut (tested). With more FAILED lines the summary and path fall off the
   notice; the log has every line.
3. **The kept file's layout**: `exit <rc>`, `--- stdout ---`, stdout,
   `--- stderr ---`, stderr. If it cannot be written, the reason says so
   and stdout and stderr go into the run's log instead.
4. **A timeout or a missing interpreter** is named in the no-summary
   reason: `exit 124 (timed out)`, `exit 127 (could not start)`.
5. **A re-ask with a row missing** (fewer rows than asked, any exit) is
   "did not complete", like the K5 retry's completeness rule.
6. **Dry-run wording** is the criteria's verbatim (`verify full: suite and
   replay`); full also checks image, health and stack, as the header says.

## Not settled

1. **A `skip` on the re-ask counts as failing again.** The criteria's
   decision: anything but `pass`/`xpass` is a failure. The live re-ask
   above shows how a `skip` happens: voice_replay skips a fuzzy-match row
   while a player is active. In the first replay a `skip` is never a
   regression (`replay_regressions` counts only `fail`); on the re-ask it
   rolls the component back. The house check declines a run while a player
   plays, so this needs a player to start between the replay and the
   re-ask (seconds apart). Built as decided; the coordinator may want
   `skip` on the re-ask to read as "did not complete" with the cause
   instead of "failed twice". The rollback either way; only the stated
   reason differs.
2. The litellm failure at 14:12:55Z stays unnamed: its stdout was never
   kept. The next failure will name itself.
