# M55 promotion checks

Item: the monthly patch run re-asks a replay sentence that fails once
before it rolls back, judges telemetry components on their health alone,
and quotes the failing test when the suite fails.

Tag `item-M55` on 43c03f8. Not deployed: the change is in
`scripts/upgrades.py` and `scripts/upgrade_rules.toml`, which the timer
runs from the working tree; no image carries them, `orchestrator/` is
untouched. Tier 1.

## Checks (coordinator, 2026-12-08 UTC)

- **Diff read against the criteria** (`git diff 2ae8aa4..43c03f8`):
  `verify = "stack"` validated in `load_rules()` and set on tempo and
  grafana only; `verify()` returns after image, health and stack checks
  for a stack component; `needs_baseline()` skips the baseline only when
  every planned component is stack; `reask()` replays only the regressed
  rows, once, by id, under `upgrade-<name>-reask`, claims its runs through
  `_own_runs` on every path, and treats exit 2/3, a player change, an
  unreadable or incomplete result as "did not complete"; `suite_failed()`
  keeps the output in `runs/<stamp>-suite-<label>.txt` and quotes
  FAILED/ERROR lines and the summary from stdout, never stderr, in both
  the verify and the baseline decline. The build's own decisions
  (`M55-build.md`, "Decided here": the test helper drops `verify` by
  default, 120-character FAILED lines in the reason, the kept file's
  layout, timeout and could-not-start named, a missing row is
  incomplete) are within the criteria's intent; accepted.
- **Ruling on the build's "Not settled" 1:** a `skip` on the re-ask
  counts as failing again and is reported as "failed twice". The outcome
  (rollback) is right; only the wording is off, and it needs a player to
  start in the seconds between the replay and the re-ask while the house
  check declines a run with any player playing. Left over, no round.
- **Suite on the tagged tree:** `9309 passed, 3 skipped, 64 xfailed, 6
  warnings in 236.77s (0:03:56)`. The build's new tests: 32 of 35 fail on
  the pre-build code; the 3 that pass are guards on unchanged behaviour.
- **Live sample (criterion 4), repeated once:**
  `scripts/upgrade_minor.sh --dry-run --ignore-month` → litellm
  `v1.88.1 -> v1.88.6`, `verify full: suite and replay`, `baseline: would
  take one (offline corpus, live replay) before any change`, `dry run:
  nothing written, nothing changed, nothing sent`.
  `data/upgrades/status.json` md5 `a3a956683b4e66cb07249dfc57754ed0`
  before and after; tree clean. No stack component is pending tonight
  (grafana is on 13.2.6, 13.2.7 is under `min_age_days`; tempo current),
  so the `verify stack` line is shown by the tests only. The build's
  by-hand re-ask on dev wrote one row (`skip`: a fuzzy local match while
  the Shields played), dry-run on, players unchanged.

## Testing cost

Tier 1: no test agent. One build session (about 25 minutes), no fix
rounds. The build's live check and the suite were the test.

## Left over

- A `skip` on the re-ask is reported as "failed twice"; it should read as
  "did not complete" with the cause (`M55-build.md`, "Not settled" 1).
- The first real re-ask, stack verify or named suite failure is January's
  run (2027-01-01 03:30): read its log for them.
