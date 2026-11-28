# M41 build: the coordinator clears its session between work items

Build agent m41-build, 2026-11-27. Criteria: `docs/sprint/M41-criteria.md`.

Verdict of the build: criteria 1 to 6 met (7 is the coordinator's at
promotion). `/clear` sent through herdr runs as the command; the full
loop ran in a probe from `arm` to the resumed turn with no unit left
behind. One finding changed the design: Claude Code draws a faint
next-prompt suggestion in an empty input line, which a text read takes
for typed text (below, "The suggestion").

## What was built

- `scripts/coord_handoff.py`: `arm`, `fire`, and a third subcommand,
  `cancel` (stop the unit, remove the file). The resume prompt is the
  constant `RESUME_PROMPT`, the criteria's words exactly.
- `scripts/work.py`: `handoff on|off` (meta `handoff`, off when absent),
  `handoff fired --pane P` (records a handoff that ran), bare `handoff`
  (one JSON line: what `arm` reads), `handoff_view()` for `arm`, and a
  `== Handoff` line in `resume` between the escapes and the tree. The
  escape window computed in `overview()` moved into `escape_window()`,
  used by both; `overview()`'s output is unchanged.
- Tests: `tests/test_m41_coord_handoff.py` (53), with fake `herdr`,
  `systemd-run`, `systemctl` and `curl`; one line added to
  `tests/test_m33_work_state.py`'s pinned list of resume sections
  (`"== Handoff"`).
- Docs: `docs/features/coordinator-handoff.md` (with Blog hooks);
  WORKFLOW.md section "Clearing the coordinator between items" (before
  "Where the steps came from"); CLAUDE.md's bootstrap point 8 gains one
  sentence pointing at it; `docs/features/work-state.md` gains the
  `handoff` row.

## Criterion 1: `/clear` through herdr, in a probe

Probe: `scripts/agent.py launch M41 test --probe --parallel --no-report`
(workspace w5P, pane `w5P:p1`), told to remember PERIWINKLE-7731, answered
"noted".

By hand first, `herdr agent prompt m41-probe-test "/clear"`: herdr's
session id for the pane went from `3113d51a-45d5-477e-8e49-db726ed7e105`
to `36399b59-70d7-4ef1-aa53-0a0db0e2ca84`, the banner redrew, status idle.
Then asked for the word:

```
❯ /clear

❯ What was the word you were asked to remember? Answer from memory only, one line; use no tools.

● No word in what I've got: /clear wiped the conversation, and nothing in the memory index mentions one.

✻ Baked for 2s · done 8:19 PM
```

Then with `fire` itself (a hand-written handoff file naming `w5P:p1`, in a
scratch `KRONK_AGENT_STATE`, `KRONK_NOTIFY_DRY_RUN=1`, run from this
build's pane `w5N:p1`), after the probe was told TANGERINE-0419:

```
coord_handoff.py fire: 20:39:01 waiting for pane w5P:p1 to be idle with an empty input line (session 36399b59)
coord_handoff.py fire: 20:39:04 sending /clear
coord_handoff.py fire: 20:39:09 fresh session 900a35cc; sending the resume prompt
{"fired": true, "pane": "w5P:p1", "session_before": "36399b59-70d7-4ef1-aa53-0a0db0e2ca84", "session_after": "900a35cc-ff1e-4a19-a1f8-e40b6f818ffe", "agent_status": "working", "unit": "kronk-coord-handoff-probe-c1", "next": "M1", "recorded": {"handoff_fired": "2026-11-28T01:39:10Z pane w5P:p1 (#4 on 2026-11-27)", "today": 4}}
rc=0
```

The probe's pane after it (the resume prompt here was a probe prompt):

```
❯ /clear

❯ Probe resume prompt (M41 criterion 1): what was the word you were asked to remember? Answer from memory only, in one line; use no tools.

● I don't have a word; the context was cleared, and nothing in this session's context holds one.

✻ Worked for 2s · done 8:39 PM
```

("#4" counts the scratch database's earlier smoke-test rows.)

## The suggestion (found during criterion 1)

The first `fire` run against the probe sat for 7 minutes and was killed
by this build. The pane showed `❯ /clear` in its input box and status
`done`, and neither Ctrl+U nor Escape cleared it. Read with
`--format ansi`, the line was:

```
❯ ESC[0mESC[2m/clear ESC[0m
```

SGR 2, faint: Claude Code's next-prompt suggestion, not typed text. The
text read took it for typing, so `fire` waited its full 15 minutes, as
designed for typed text, and would have given up with a push every time
the coordinator's pane showed a suggestion. `fire` now reads the screen
with `--format ansi` and counts only characters drawn without the faint
attribute. Typed text (drawn normal) is still "typed"; the give-up path
was run live once (on the suggestion, before the fix) and printed the dry-run push:

```
DRY RUN tag=kronk-coord-handoff
title=Coordinator handoff stopped
message=the pane was not idle with an empty input line within 0.333333 min (the input line holds text); /clear not sent (pane w5P:p1; nothing more typed; file kept: coord_handoff.py cancel clears it)
```

(The minutes formatting is fixed: under a minute it now says seconds.)

Also seen: herdr reports `done` for a pane with "typed but not sent" in
its input line (tried by `pane send-text` without Enter). The input-box
check is what keeps `fire` off Drew's typing, not herdr's status.

## Criterion 4: the full loop in the probe

Scratch: `KRONK_AGENT_STATE=<scratch>/agents-c4`, a fresh scratch database
(`work.py init`, one queued item, `handoff on`), and a second scratch
database restored from the live dump (`restore-dump --from
~/.local/state/kronk-work/work.db.dump.sql`) for the bootstrap read. The
probe, told LAVENDER-2208, ran `arm` itself in its own pane:

```
● {"armed": true, "pane": "w5P:p1", "unit": "kronk-coord-handoff-probe-c4", "fires_in_s": 30, "next": "M1", "file":
  "/tmp/claude-1000/-home-drew-git-repos-drawsmcgraw-kronk/8567c2e4-80c1-4866-9d9c-7c7fb34c7e46/scratchpad/agents-c4/handoff.json", "session": "900a35cc-ff1e-4a19-a1f8-e40b6f818ffe",
  "probe": true, "fired_today": 0, "per_day": 6}
```

`systemctl --user list-units --all 'kronk-coord-handoff*'` right after:

```
kronk-coord-handoff-probe-c4.service loaded inactive dead    Kronk coordinator handoff (M41): clear and resume w5P:p1
kronk-coord-handoff-probe-c4.timer   loaded active   waiting Kronk coordinator handoff (M41): clear and resume w5P:p1
```

The unit's journal:

```
2026-11-27T20:42:38-05:00 kronk systemd[2731]: Started kronk-coord-handoff-probe-c4.service - Kronk coordinator handoff (M41): clear and resume w5P:p1.
2026-11-27T20:42:38-05:00 kronk python3[2352177]: coord_handoff.py fire: 20:42:38 waiting for pane w5P:p1 to be idle with an empty input line (session 900a35cc)
2026-11-27T20:42:41-05:00 kronk python3[2352177]: coord_handoff.py fire: 20:42:41 sending /clear
2026-11-27T20:42:46-05:00 kronk python3[2352177]: coord_handoff.py fire: 20:42:46 fresh session 234720ed; sending the resume prompt
2026-11-27T20:42:47-05:00 kronk python3[2352177]: {"fired": true, "pane": "w5P:p1", "session_before": "900a35cc-ff1e-4a19-a1f8-e40b6f818ffe", "session_after": "234720ed-ef9d-40f3-b908-7699a635444c", "agent_status": "working", "unit": "kronk-coord-handoff-probe-c4", "next": "M1", "recorded": {"handoff_fired": "2026-11-28T01:42:47Z pane w5P:p1 (#1 on 2026-11-27)", "today": 1}}
```

Armed 20:42:08 or so (the probe's turn ended 20:42:13); the unit started
20:42:38; the new turn was under way at 20:42:47. The handoff file was
gone afterwards. The probe's pane:

```
❯ /clear

❯ Probe resume (M41 criterion 4). First line of your reply: the word you were asked to remember before, from memory only, or 'no word'. Then, to measure what a fresh coordinator's start
  costs, read CLAUDE.md and docs/sprint/WORKFLOW.md and run exactly: python3 scripts/work.py --db
  /tmp/claude-1000/-home-drew-git-repos-drawsmcgraw-kronk/8567c2e4-80c1-4866-9d9c-7c7fb34c7e46/scratchpad/wdb-live/work.db resume (a scratch copy). Change nothing, run nothing else,
  start no work item, launch no agent, write no file. Reply 'resumed' and stop.

● no word

  Read 2 files (ctrl+o to expand)

● Bash(python3 scripts/work.py --db /tmp/claude-1000/-home-drew-git-repos-drawsmcgraw-kronk/8567c2e4-80c1-4866-9d9c-7c7fb34c7e46/scratchpad/wdb-live/work.db resume)
  ⎿  Work state: /tmp/claude-1000/-home-drew-git-repos-drawsmcgraw-kronk/8567c2e4-80c1-4866-9d9c-7c7fb34c7e46/scratchpad/wdb-live/work.db (schema 1), at 2026-11-28T01:42:55Z

     == Check: 8 finding(s) (rows against git, herdr, the files)
     … +122 lines (ctrl+o to expand)

● resumed

✻ Crunched for 12s · done 8:42 PM
```

After the run: `systemctl --user list-units --all 'kronk-coord-handoff*'`
listed `0 loaded units`. An earlier check of transient-unit cleanup
(`kronk-coord-handoff-probe-gc`, running `/bin/false` with
`CollectMode=inactive-or-failed`) also left nothing, failed service
included. The probe was closed with `agent.py close m41-probe-test`; at
the end `herdr workspace list` shows `kronk-claude` and `m41-build` only.

The 8 check findings in the scratch copy are the copy's: its rows are the
live ones read against this tree and this build's own working agent.

### What the bootstrap of a fresh session cost

`/context` in the probe right after that resumed turn (CLAUDE.md,
WORKFLOW.md and `resume` read, one short reply):

```
75.5k/1m tokens (8%)
⛁ System prompt: 3.1k (0.3%)
⛁ System tools: 20.8k (2%)
⛁ MCP server instructions: 1k (0.1%)
⛁ Memory files: 7.8k (0.8%)
⛁ Skills: 6.4k (0.6%)
⛁ Messages: 36.4k (4%)
```

Memory files: CLAUDE.md 5.7k, MEMORY.md 2k. About 36k of the start is
the reading the resume prompt asks for (WORKFLOW.md and `resume`); the
rest is the fixed cost of any session.

## Criteria 2, 3 and 5: the tests

`tests/test_m41_coord_handoff.py`, 53 tests:

- Criterion 2, each refusal asserting one stderr line, no file, no
  `systemd-run` call: off; off by default on a new database; queue empty;
  every queued item held; next item `--waits drew`; Drew's open blocking
  decision on the next item (a non-blocking one does not refuse); an item
  under way; escape watch at 2 (1 still arms); six handoffs today (5 still
  arms); an `agent.py` agent working (its own pane not counted: the
  criterion 4 case); outside herdr; pane with no Claude agent, or no
  session id; a handoff file there already (left untouched); the unit
  exists; a missing database; `--prompt` or a foreign `--unit` on the real
  unit. Also: a `systemd-run` failure removes the file it had written;
  the happy path's file (mode 600, fields) and `systemd-run` argv
  (`--on-active=30s`, `--unit=kronk-coord-handoff`, CollectMode, the
  setenvs, `HERDR_PANE_ID` unset and not passed).
- Criterion 3: input line typed, multi-line, or no box (a dialog): no
  prompt sent, dry-run push with the reason, file kept and marked failed,
  no curl call; status `working`, `blocked`, `unknown`: same; busy then
  idle: waits, then types; a faint suggestion reads as empty; ready at
  the first read and typed at the second: types nothing; missing file:
  exit 0, no herdr call; stale file (16 min): no herdr call, file
  unchanged; failed or foreign file: nothing; its own pane: nothing;
  another session in the pane: push, nothing typed; `/clear` with no new
  session: push, resume prompt not sent; prompt with no turn: push; a turn
  herdr saw start that is over by the next poll: counts; cancelled while
  waiting: nothing typed; the record failing: push saying the handoff ran;
  without dry run: one call to the fake curl at
  `api/services/notify/mobile_app_…` with the title and tag; `cancel`
  stops the unit and removes the file; `input_state()` on each screen and
  on colour codes whose numbers include 2.
- Criterion 5: off by default, on, on again (no change, no log row), off;
  three `fired` in the same second count three; `fired` without `--pane`
  refused; `fired` against another repo's database refused; resume's
  line on, off, armed, FAILED, and its place between the escapes and the
  tree. The existing work-state tests (`test_m33_*`, `test_m34_*`,
  `test_m28_*`, `test_m27_*`) pass: 533 with the new file.

## Criterion 6: the suite

`./scripts/run_tests.sh -q`, on the tree as committed:

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
8669 passed, 3 skipped, 62 xfailed, 6 warnings in 228.71s (0:03:48)
```

The first full run failed one test,
`tests/test_m33_work_state.py::test_s3_resume_prints_stored_text_on_one_line_escaped`,
whose pinned list of resume sections did not have the new `== Handoff`;
the list gained that one entry.

## Decisions

1. **Recording is `work.py handoff fired`, not `work.py note`.** `note`
   sets an item's `next_step`; the promoted item is done and the next one
   has not started, so a note would overwrite the coordinator's own next
   step on some item. `fired` updates meta `handoff_last_fired` (time,
   pane, the day's count, so two in one second are still two changes) and
   the log rows of that key are the per-day count `arm` reads.
2. **The six-a-day limit counts handoffs that ran**, by local day, not
   arms.
3. **`arm` also refuses when an item is under way.** Not in plumbing 3.
   The handoff is for the end of an item; an active item means the
   coordinator is in the middle of one, and the resume prompt says "the
   next queued work item". A ruling can drop it.
4. **`arm` refuses when a handoff file exists** (pending or failed), and
   **`cancel`** is the way out. A failed file is kept so `resume` shows it
   (`FAILED at …: reason`); without the refusal a second arm would hide
   the first failure.
5. **"Fresh session" is herdr's session id changing**, not the screen.
   `arm` records the id and refuses when herdr names none; `fire` refuses
   to type when the pane holds another session than the one that armed
   (Drew cleared it by hand, or started something else there).
6. **Ready means two reads 3 s apart**, idle or done and an empty input
   box, the same session. The window between the last read and the send
   is one herdr call.
7. **A stale, missing, failed or foreign file does nothing**: no herdr
   call and no push. Missing exits 0 (a cancelled handoff); the others
   exit 1 with one stderr line, which the journal keeps.
8. **The unit** has `CollectMode=inactive-or-failed`, `RuntimeMaxSec`
   30 min, `AccuracySec=1s`, `UnsetEnvironment=HERDR_PANE_ID HERDR_TAB_ID
   HERDR_WORKSPACE_ID`, and the herdr socket and PATH passed. The user
   manager's environment holds no `HERDR_*` today (checked); the unset
   keeps `fire`'s own-pane refusal from ever matching the coordinator's
   pane if one is imported later.
9. **Probe options** `--unit kronk-coord-handoff-probe…`, `--prompt` and
   `--delay` are hidden from `--help`; `--prompt` is refused with the real
   unit, so the coordinator's prompt cannot drift.
10. **Live checks were run with a scratch `KRONK_AGENT_STATE`**, so in
    criterion 4 `arm` saw no `agent.py` agents (this build was working at
    the time and would have refused it). That check is covered by the
    suite, including the probe's own-pane case.
11. **Two changes came after the live runs**: `fire` now counts a turn
    herdr reported starting even if it is over by the next poll, and the
    push for an unrecorded handoff no longer says the file was kept. Both
    are in the suite; neither path was taken in the live runs. The brief
    allowed one probe session, which was closed, so the loop was not run
    again live.

## Left for the coordinator

- Decision 3 (refuse while an item is active) is mine, beyond the
  criteria's list.
- The handoff is off in the live database: this build never ran
  `work.py` against it (the scratch copy was restored from the dump
  file).
- If the coordinator's pane ever shows something other than Claude Code's
  input box at the bottom (a dialog, a different layout after an upgrade),
  `fire` waits and gives up with a push; it does not type.

## What was touched outside the repo

Scratch files under this session's scratchpad (state directories, three
scratch databases, pane captures). Transient units
`kronk-coord-handoff-probe-gc` and `kronk-coord-handoff-probe-c4`, both
gone. No push was sent (every live run had `KRONK_NOTIFY_DRY_RUN=1`, and
the handoff files carried `notify_dry_run`). Nothing was typed into
`w1:p1` or this build's pane.
