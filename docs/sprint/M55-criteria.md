# M55 pass criteria: the patch run re-asks a failing replay sentence before rolling back, judges telemetry without the voice replay, and quotes the failing test

Source: leftovers #163 and #165 (M53), queued by Drew 2026-12-07: "yes,
queue B". #163: "Grafana is telemetry, not in the voice path, yet every
component is gated on the voice replay; a one-off row failure on a
component that cannot reach voice rolls it back. Candidate: gate non-voice
components (grafana, tempo) on health and stack checks only, or re-run a
failing row once before rolling back." #165: "the reason is the suite's
last stderr line (a pytest deprecation warning), stdout with the failing
test is dropped (upgrades.py run_tests -> t.tail(300)) … Fix: keep the
suite's output in the run's log and quote pytest's FAILED lines and
summary (tenet 7)." The item's title takes both halves of #163.

Handoff line: the monthly patch run re-asks a replay sentence that fails
once before it rolls back, judges telemetry components on their health
alone, and quotes the failing test when the suite fails.

Plan doc: this file. **Tier 1** (tooling: `scripts/upgrades.py`,
`scripts/upgrade_rules.toml`, `docs/features/upgrade-cadence.md`; no
production request runs through them, no image carries them; the timer
runs them from the working tree). Small item: no design review, no test
agent by default.

## What the premise check found (coordinator, 2026-12-07)

Three rollbacks on 2026-12-07, none of them the upgrade's fault:

- **Grafana on a replay flake.** `data/upgrades/runs/20261207T131652Z-minor.log`
  13:31:20Z: `FAILED: live replay: 1 row(s) passed before and fail now:
  eval-shuffle-the-anime-bangers-playlist-on-sonos`, then `rolling back
  grafana to 13.2.4`. Grafana is a telemetry container
  (`kronk-telemetry`); no voice or chat request passes through it. The
  next run (13:53Z) applied the same 13.2.6 cleanly.
- **litellm on an unnamed suite failure.** `20261207T135305Z-minor.log`
  14:12:55Z: `FAILED: offline corpus failed: asynchronous fixtures to
  function scope. Set the default fixture loop scope explicitly …` with
  `warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))`
  on the next line. That is `verify()`'s `t.tail(300)`
  (`scripts/upgrades.py:1985`): stdout and stderr joined, stderr last, so
  the last 300 characters are pytest's deprecation warning and the
  FAILED line and summary are cut off. The suite passed at the same
  commit afterwards; which test failed is unknown. The baseline's decline
  (`:3451`, `t.tail(200)`) has the same fault.
- **litellm on one replay row.** `20261207T142242Z-minor.log` 14:37:34Z:
  `live replay: 1 row(s) passed before and fail now:
  eval-what-s-playing-on-the-kitchen`. The same replay flakes on v1.88.1
  (decision #166, closed by Drew: leave production on v1.88.1, January
  retries).
- **How a regression is judged.** `verify()` (`:1966`) runs image,
  health, HA's checks, then the suite, then `run_replay(retry=True)`, and
  `replay_regressions()` (`:1868`) counts every row that passed in the
  baseline and fails now, flappers excepted. One failure of one row rolls
  the component back. `Ops.replay()` already takes `ids` (the K5 retry
  uses it), so a re-ask of named rows needs no change to
  `voice_replay.py`.
- **Replay size.** 173 rows a replay (141 pass, 22 xfail, 5 skip, 3 fail,
  2 xpass in grafana's); a full replay takes about 3 minutes (baseline
  13:20:57Z to 13:23:57Z). One re-asked row takes seconds.
- **Which components are telemetry.** In `scripts/upgrade_rules.toml`
  `tempo` and `grafana` are the only `deploy = "compose"` components, both
  in project `kronk-telemetry`. Nothing marks them as off the voice path.

## Scope

1. **Re-ask before rolling back.** When the live replay in `verify()`
   finds regressed rows, the run replays those rows once more (by id,
   same dry-run path, its own result file); a row is a regression only if
   it fails both times. A row that passes on the re-ask is logged and
   named in the notice.
2. **Telemetry is judged without the voice path.** A component the rules
   mark as off the voice path is verified by image, health and its
   stack's checks only: no suite, no replay. When every component a run
   would apply is so marked, the run takes no baseline (suite or replay).
3. **The suite's failure names the test.** When the suite fails, in the
   baseline or in `verify()`, its whole output is kept beside the run's
   log, and the reason quotes pytest's FAILED/ERROR lines and its summary
   line.

## Out of scope

- Retrying a failed suite. A suite failure still fails the verify; it is
  only named.
- Re-asking at the baseline, or changing the flappers list.
- The house check before the baseline (leftover #162).
- HA's verify (players, `voice_replay --check-only`): unchanged.
- Applying grafana 13.2.7 or litellm v1.88.6 now. December is done;
  January's run takes them (Drew, 2026-12-07, decision #166).

## Decisions (coordinator)

- **The mark is a rules key**, one source of truth: `verify = "stack"`
  on a component means image, health, stack checks; absent or `"full"`
  is today's behaviour. `load_rules()` refuses any other value. Set on
  `tempo` and `grafana`, with a comment saying why (telemetry: no voice or
  chat request passes through it). Not inferred from `deploy = "compose"`.
- **Re-ask every regressed row, once, no cap.** A broad regression still
  fails: most of its rows fail again. A re-ask that cannot complete (exit
  2 or 3, a player change, no readable result) leaves every row it was
  asked as a regression; the reason says the re-ask did not complete and
  why. A re-asked row whose status is anything but `pass` or `xpass`
  counts as failing again.
- **Files.** The re-ask writes `<stamp>-replay-<name>-reask.json` beside
  the other replay files, under label `upgrade-<name>-reask`; its
  pipeline runs are the run's own (`_own_runs`), so the house check sets
  them aside. A failed suite's output goes to `<stamp>-suite-<label>.txt`
  in the runs directory (`baseline` or the component name); a passing
  suite's output is not kept.
- **The quote.** Up to 8 FAILED/ERROR lines from pytest's short summary,
  then pytest's final summary line (`N failed, M passed …`). When pytest
  printed neither (a collection crash, a timeout, run_tests.sh failing
  before pytest), the reason is the last lines of stdout, never stderr's
  last line alone, and says the file to read. One line in the run's log
  per FAILED line; the reason in the notice is cut as today.
- **Dry run.** `--dry-run` prints, per component it would apply, how it
  would be verified (`full: suite and replay` or `stack: image, health,
  stack checks`), and whether a baseline would be taken.

## Pass criteria

1. **Re-ask.** With the replay stubbed, a run where one row regresses
   and passes on the re-ask keeps the component, and the log and the
   notice name the row as "failed once, passed when asked again". A row
   that fails on the re-ask rolls the component back, and the reason says
   it failed twice. A re-ask that exits 3, or returns a player change, or
   writes no readable result rolls back with that cause in the reason.
   Only the regressed rows are re-asked (the stub sees their ids and no
   others), once.
2. **Telemetry.** With `verify = "stack"` on a component, `verify()` for
   it runs neither the suite nor the replay, and a replay or suite stub
   that would fail does not roll it back; a failing health check still
   does. A run whose plans are all `stack` components runs no baseline;
   a run with one `full` component among them still does, and the
   `stack` components in it still skip the suite and replay. An unknown
   `verify` value is refused by `load_rules()` with the component named.
   `tempo` and `grafana` carry `verify = "stack"` in the rules file; no
   other component does.
3. **Suite quote.** With `run_tests()` stubbed to return pytest's real
   output shape (a short summary with a FAILED line, the summary line,
   and a deprecation warning on stderr), the verify's reason and the
   baseline's decline quote the FAILED line and the summary line, not the
   warning, and the output is in `<stamp>-suite-<label>.txt`. With output
   that has no FAILED line (a crash before pytest), the reason quotes the
   end of stdout and names the file. The 14:12:55Z text above, fed
   through as a fixture, yields a reason with no warning text in it.
4. **Live, read-only.** `scripts/upgrade_minor.sh --dry-run
   --ignore-month` lists grafana and litellm (or what is pending) with
   their verify mode and says whether a baseline would be taken; it
   writes nothing (`data/upgrades/status.json` unchanged before and after;
   tree clean). One re-ask by hand on dev: `python3 scripts/voice_replay.py
   --label m55-reask --id eval-what-s-playing-on-the-kitchen --out <scratch>`
   writes one row with a status, in dry-run (check `MUSIC_DRY_RUN=1` on
   dev first). No real patch run.
5. **Docs.** `docs/features/upgrade-cadence.md` says how verify differs
   for `stack` components, the re-ask, and where a failed suite's output
   is kept; the header of `scripts/upgrades.py` agrees.
6. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   code before the build.

## Wall-clock waits

None. The by-hand re-ask (criterion 4) takes under a minute; the suite
about four.
