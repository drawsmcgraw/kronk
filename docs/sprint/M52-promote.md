# M52 promotion: config_check.py writes no .pyc into release directories

Tag `item-M52` (tree at `ee765e0`), not deployed: the change is in
`scripts/config_check.py`, which `scripts/deploy_tag.sh` runs from the
working tree, so it is in effect from the commit; no image carries it.
Production stays on `item-M51` (`deploy_tag.sh status`: all six `kronk`
containers "tag item-M51"). Coordinator's checks.

## Before the tag

- The build's diff read against the ruling ("add `-B`, with a test"):
  `-I` became `-I -B` on the child's command line, docstring updated;
  nothing else in the check changed. New test
  `tests/test_m52_config_check_bytecode.py`; the build ran it with `-B`
  removed (`AssertionError: the check wrote bytecode into the release
  copy`, 10 extra items) and with it (`1 passed`). Docs: one sentence in
  `docs/features/config-directory.md`, "Fixed by M52" under finding 2 of
  the observer investigation.
- Suite on the tree tagged: `9211 passed, 3 skipped, 64 xfailed, 6
  warnings in 234.10s (0:03:54)`.

## Live (criterion 3), once

`scripts/deploy_tag.sh plan item-M52`, exit 0:

- `exported item-M52 (ee765e0…) to …/kronk-releases/item-M52` (a fresh
  directory; it did not exist before the plan).
- `--- production live config against item-M52's schema`: the standing
  `config/prompts/music.md` missing warning, then `valid`.
- `find ../kronk-releases/item-M52 \( -name __pycache__ -o -name '*.pyc'
  \) -print`: nothing. Before M52 each plan or deploy left
  `orchestrator/__pycache__/` (5 files) and `tool_service/__pycache__/`
  (3 files) in the release (item-M51, 09:57:05 today).

Shims not checked: nothing was deployed.

## Testing cost

One build (5.4 min, with criterion 2's control run against a copy of
`item-M51` and the production live directory). No test round, no fix
round (tier 1). Escapes: none.

## Left over

None new. The `__pycache__` already in 40 older release directories
stays (inert, no image copies it; deleting it is Drew's order).
