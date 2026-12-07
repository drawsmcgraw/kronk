# M54 promotion checks

Item: the monthly patch run looks up every version it would apply in OSV,
PyPI and GitHub's advisories, holds back any with a finding and names it
to Drew, and `upgrades.py vet` does the same by hand.

Tag `item-M54` on 3975c66. Not deployed: the change is in
`scripts/upgrades.py` and `scripts/upgrade_rules.toml`, which the timer
runs from the working tree; no image carries them, `orchestrator/` is
untouched. Tier 1.

## Checks (coordinator, 2026-12-07)

- **Diff read against the criteria** (`git diff f4d713e..3975c66`):
  sources parsed and refused by `load_rules()`; `Web.post_json()` refuses
  any URL but `https://api.osv.dev/v1/query`; one `vet()` unit called by
  `_minor_run()` (after the month's adjustments, before the plan block,
  dry run included) and by the `vet` subcommand; held goes to
  `held_back` with `vetting:`, attention `vetting:<name>`, the notice
  once; not vetted is recorded per night and never marks the month done.
  The build's own decisions (`M54-build.md`, "Decided here") are within
  the criteria's intent; accepted.
- **Suite on the tagged tree:** `9274 passed, 3 skipped, 64 xfailed, 6
  warnings in 236.74s (0:03:56)`. The build's 46 new tests fail on the
  pre-build code (46 failed, per the build report).
- **Live (criterion 3):**
  - `python3 scripts/upgrades.py vet litellm v1.107.0` → rc=1, `FINDING
    malicious: MAL-2026-2144 (PYSEC-2026-2): Malicious code in litellm
    (PyPI)` and `FINDING gone from PyPI: PyPI has litellm 1.88.1 and not
    1.107.0`; `lookups: 4 request(s) to api.osv.dev, pypi.org`.
  - `scripts/upgrade_minor.sh --dry-run` → rc=0, "nothing to upgrade
    this month; no notice" (litellm done this month, grafana 13.2.7 13
    days old, SearXNG builds 1 day old), so no vet line tonight; the vet
    inside the run is shown by the tests. `data/upgrades/status.json` md5
    `a3a956683b4e66cb07249dfc57754ed0` before and after; tree clean.

## Testing cost

Tier 1: no test agent. One build session (about 14 minutes), no fix
rounds. The build's live check and the suite were the test.

## Left over

- OSV answers `{}` for a version it does not know, as for a clean one: a
  wrong version form in a Go mapping (tempo, grafana) would read clean.
  PyPI-mapped components are covered by the gone-from-PyPI check. A
  per-run "the source knows this package" check would close it.
- The first real vet inside a run is January's (2027-01-01 03:30): its
  log should carry a vet line per `UPGRADE` plan.
