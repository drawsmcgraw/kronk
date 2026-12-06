# M52 pass criteria: config_check.py writes no .pyc into release directories

Source: Drew, 2026-12-06: "anytime that we observe any system, we should
never have any side effects" (CLAUDE.md tenet 13), then the observer
audit, `docs/incidents/INVESTIGATION_2026-12-06_observer_side_effects.md`
finding 2, ruled a work item, tier 1: "add `-B`, with a test"; queued as
"start after M51 (clear first)".

Handoff line: config_check.py's child interpreter runs with -B, so a
deploy's config validation writes no bytecode into the release directory.

Plan doc: this file. **Tier 1** (tooling: `scripts/config_check.py` runs
from the working tree under `deploy_tag.sh plan|deploy`; no request to
production runs through it, no image carries it). Small item: no design
review, no test agent by default.

## What the premise check found (coordinator, 2026-12-06)

Read only: the code and the release directories.

- `scripts/config_check.py:54` runs the child as `sys.executable -I -c
  _CHILD <code> <live> <service>`. `-I` ignores `PYTHON*` variables
  (`PYTHONDONTWRITEBYTECODE` included) and nothing sets
  `sys.dont_write_bytecode`, so every import of the release's loaders
  writes `__pycache__/*.cpython-313.pyc` beside the source.
- The only caller is `scripts/deploy_tag.sh:133` (`validate`), which runs
  `$REPO/scripts/config_check.py` from the working tree with
  `tests/.venv/bin/python`, against `--code $RELEASES/<tag>` (the
  production live directory, and `plan` also the release's shipped
  `config/`). No other script runs Python in a release directory.
- `../kronk-releases/item-M51/orchestrator/__pycache__/` holds
  `config_loader`, `config_files`, `prompt_defaults`, `events`,
  `telemetry` `.cpython-313.pyc`, and `tool_service/__pycache__/` holds
  `__init__`, `config_loader`, `config_files`: the loaders' import set,
  all written 2026-12-06 09:57:05 local, the minute of M51's deploy. The
  four newest releases (item-M46 to item-M51) each have the same two
  directories, dated at their deploys; 54 `__pycache__` directories under
  `kronk-releases/` in all.
- The images are unaffected: `orchestrator/Dockerfile` copies `*.py`,
  `tool_service/Dockerfile` names its files. The `.pyc` are inert; they
  are a write into a directory the check is meant only to read.

## Scope

1. **The child writes no bytecode.** `config_check.py` runs the child
   with `-B` beside `-I`. Nothing else in the check changes: same output
   lines, same exit codes, same environment.
2. **A test** that runs `config_check.py` (as `deploy_tag.sh` does: a
   subprocess, `--code` a release-shaped copy, `--dir` a live-shaped copy)
   and finds no `__pycache__` and no `.pyc` anywhere under the code copy
   or the live copy afterwards, and the check's verdict still `valid`.
   The copy of the code must not carry the repo's own `__pycache__` in
   (copy with an ignore). The test fails on today's code (the build
   shows this by running it with `-B` taken out, and says so in the
   report).
3. **Docs.** `docs/features/config-directory.md`, "What a deploy does":
   one sentence that the validation writes nothing in the release
   directory (the child runs with `-B`). The investigation doc's finding
   2 gets a "Fixed by M52" line. `config_check.py`'s docstring keeps
   "Reads only" (now true) and names `-B` as the reason.

Out of scope: removing the `__pycache__` directories already in the 40
release directories (deleting data outside the repo needs Drew's order;
they are inert and no image copies them); any other caller (there is
none); the repo working tree's own `__pycache__` (gitignored, written by
the suite, not an observed system).

## Decisions (coordinator)

- `-B` on the command line, not `sys.dont_write_bytecode = True` inside
  `_CHILD`: the flag holds before the first import, including any the
  interpreter makes at start-up, and it is what the ruling named.
- The test goes in a new file, `tests/test_m52_config_check_bytecode.py`.
  It builds the code copy from the repo's `orchestrator/` and
  `tool_service/` (the files the loaders import) and the live copy from
  the repo's `config/`, both in `tmp_path`. It opens no sockets and runs
  no docker.
- No deploy: the change is in `scripts/`, which `deploy_tag.sh` runs from
  the working tree, so it is in effect from the commit. The promotion is
  recorded `--deployed no`.

## Pass criteria

1. **Test** as scope 2, in `tests/test_m52_config_check_bytecode.py`;
   fails with `-B` removed, passes with it. The existing config_check
   tests (`tests/test_m21s2_deploy.py`, `tests/test_m43_music_agent.py`)
   pass unchanged. Suite passes.
2. **The build's live check (the premise):** a copy of a real release
   directory's `orchestrator/` and `tool_service/` (from
   `../kronk-releases/item-M51`, copied into scratch without its
   `__pycache__`; the release directory itself is not touched) checked
   against a copy of the production live directory with the fixed
   script: `valid`, no `__pycache__` in either copy. And the control: the
   same with `-B` taken out writes the `.pyc`. Recorded in the build
   report.
3. **Live, at promotion (coordinator, once):** tag `item-M52`;
   `scripts/deploy_tag.sh plan item-M52` exports a fresh
   `../kronk-releases/item-M52` and validates; `find
   ../kronk-releases/item-M52 -name __pycache__ -o -name '*.pyc'` prints
   nothing, and plan reports the live config valid.
4. **Docs** as scope 3.

## Testing

Tier 1: no test agent. The build's criterion 2 and the suite are the
test. A test agent only if the build reports something it could not
settle.

## Expected latency

None measurable: the child compiles the loaders in memory on each run
(a few tens of milliseconds, once per deploy).
