# M52 build report: config_check.py writes no .pyc into release directories

Build agent, 2026-12-06. Criteria: `docs/sprint/M52-criteria.md`.

## What changed

- `scripts/config_check.py`: the child runs as `sys.executable -I -B -c
  _CHILD ...` (`-B` added beside `-I`, line 56). Docstring: "Reads only"
  kept, now naming `-B` as the reason no `__pycache__`/`.pyc` lands in the
  release directory. Nothing else in the check changed: same output lines,
  exit codes and environment.
- `tests/test_m52_config_check_bytecode.py` (new): builds a release-shaped
  copy (`orchestrator/`, `tool_service/` from the repo) and a live-shaped
  copy (`config/`) in `tmp_path`, both with
  `shutil.ignore_patterns("__pycache__", "*.pyc")`; asserts both start
  bytecode-free; runs `config_check.py --code <copy> --dir <copy>` as a
  subprocess, as `deploy_tag.sh` does; asserts exit 0, last line `valid`,
  and no `__pycache__` or `.pyc` anywhere under either copy. Uses the
  `no_network` fixture; no docker.
- `docs/features/config-directory.md`, "What a deploy does": one sentence
  that the validation writes nothing in the release directory (the child
  runs with `-B`).
- `docs/incidents/INVESTIGATION_2026-12-06_observer_side_effects.md`,
  finding 2: "Fixed by M52" line.

## Criterion 1: the test, with -B out and in

`-B` removed from `scripts/config_check.py` (sed, then restored):

```
>       assert _bytecode(code) == [], "the check wrote bytecode into the release copy"
E       AssertionError: the check wrote bytecode into the release copy
E       assert ['orchestrato...313.pyc', ...] == []
E
E         Left contains 10 more items, first extra item: 'orchestrator/__pycache__'
E         Use -v to get more diff

tests/test_m52_config_check_bytecode.py:46: AssertionError
FAILED tests/test_m52_config_check_bytecode.py::test_config_check_writes_no_bytecode_into_the_release_or_live_copy
1 failed in 0.32s
```

With `-B`:

```
1 passed in 0.30s
```

The existing config_check tests (`tests/test_m21s2_deploy.py`,
`tests/test_m43_music_agent.py`) are unchanged and pass in the suite run
below.

## Criterion 2: live check against a real release and the production live directory

Scratch: `/tmp/claude-1000/s/131694149432/scratchpad/m52/`, two runs
(`fixed`, `control`), each with `code/` = `rsync -a --exclude __pycache__
--exclude '*.pyc'` of `../kronk-releases/item-M51/orchestrator` and
`tool_service`, and `live/` = `rsync -a --exclude .git` of
`../kronk-config/prod/`. Before either run, `find` for `__pycache__`/`.pyc`
across both runs' copies: 0. The control script is a scratch copy of
`config_check.py` with `-B` removed.

Fixed:

```
== fixed: tests/.venv/bin/python scripts/config_check.py --code /tmp/claude-1000/s/131694149432/scratchpad/m52/fixed/code --dir /tmp/claude-1000/s/131694149432/scratchpad/m52/fixed/live
orchestrator: warning: config/prompts/music.md: file is missing; the built-in default prompt is in effect (save it on /settings to write the file)
valid
exit 0
== find __pycache__/.pyc in fixed copies
(end find)
```

Control (`-B` removed):

```
== control (-B removed): tests/.venv/bin/python /tmp/claude-1000/s/131694149432/scratchpad/m52/config_check_noB.py --code /tmp/claude-1000/s/131694149432/scratchpad/m52/control/code --dir /tmp/claude-1000/s/131694149432/scratchpad/m52/control/live
orchestrator: warning: config/prompts/music.md: file is missing; the built-in default prompt is in effect (save it on /settings to write the file)
valid
exit 0
== find __pycache__/.pyc in control copies
control/code/orchestrator/__pycache__
control/code/orchestrator/__pycache__/config_files.cpython-313.pyc
control/code/orchestrator/__pycache__/config_loader.cpython-313.pyc
control/code/orchestrator/__pycache__/events.cpython-313.pyc
control/code/orchestrator/__pycache__/prompt_defaults.cpython-313.pyc
control/code/orchestrator/__pycache__/telemetry.cpython-313.pyc
control/code/tool_service/__pycache__
control/code/tool_service/__pycache__/__init__.cpython-313.pyc
control/code/tool_service/__pycache__/config_files.cpython-313.pyc
control/code/tool_service/__pycache__/config_loader.cpython-313.pyc
(end find)
```

The control's set is exactly the set the premise check found in
`../kronk-releases/item-M51/` (orchestrator: `config_loader`,
`config_files`, `prompt_defaults`, `events`, `telemetry`; tool_service:
`__init__`, `config_loader`, `config_files`). The live copy got no
bytecode in either run.

Nothing was written outside scratch: files under
`../kronk-releases/item-M51` newer than 2026-12-06 09:58, before and after
both runs: `before=0 after=0`; `git -C ../kronk-config/prod status
--porcelain`: 0 lines. The existing `__pycache__` in the release
directories was not touched (out of scope).

The `music.md` warning is production's live state (the prompt file is
absent; M43's built-in default is in effect), the same in both runs, and
not a problem for the check.

## Suite

`./scripts/run_tests.sh -q`:

```
9211 passed, 3 skipped, 64 xfailed, 6 warnings in 234.26s (0:03:54)
```

## Could not settle

Nothing.
