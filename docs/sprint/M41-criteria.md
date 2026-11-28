# M41 pass criteria: the coordinator clears its session between work items

Source: Drew, 2026-11-27: "what i actually need you to do is '/clear'
your session before picking up work items so we save on token burn",
then, on the coordinator's plan (a one-shot systemd unit that clears the
coordinator's pane and resumes it): "I like the systemd idea. It should
use option 1 - clear and resume on every work item. Your plan makes
sense."

Handoff line: at the end of each work item the coordinator arms a
one-shot unit and ends its turn; the unit types `/clear` into the
coordinator's own herdr pane and then a resume prompt, so every item
starts in a fresh session that reads its state from the work-state
database.

Plan doc: this file. Tier 1 (tooling: no request to production runs
through it). One test agent; after a fix round the coordinator reads the
diff.

## What the investigation found (coordinator, 2026-11-27)

- A Claude Code session cannot run `/clear` on itself: it is a built-in
  command only the person at the prompt types. Session-scoped cron and
  wakeups fire inside the same session; cloud scheduled agents cannot
  reach this host (tenet 1); `claude -p` cannot ask Drew questions or
  wait on background agents.
- herdr drives panes from outside: `herdr agent prompt`, `herdr agent
  wait`, `herdr pane read`, `herdr pane send-text`, `send-keys`;
  `scripts/agent.py` already briefs agents this way. The coordinator's
  session runs in pane `w1:p1` (`HERDR_PANE_ID`), socket
  `HERDR_SOCKET_PATH`.
- `systemd-run --user --on-active=… --unit=…` makes a transient one-shot
  timer and service: nothing installed, gone after it runs, refused if a
  unit of that name exists.
- All the state a fresh coordinator needs is in `work.db`
  (`work.py resume`), CLAUDE.md and WORKFLOW.md. Standing words from
  Drew that are not in the files are lost by a clear unless recorded
  (`work.py note`, a matter).
- Not known: whether `/clear` sent by `herdr agent prompt` runs as the
  command in Claude Code's input. Criterion 1 settles it before anything
  else is built on it.

## Plumbing (coordinator's decisions)

1. `scripts/coord_handoff.py`, two subcommands:
   - `arm` (the coordinator runs it as its last step of an item): refuses
     unless the handoff is switched on (point 3), the coordinator is in
     herdr, and no agent `agent.py` launched is working. Writes
     `~/.local/state/kronk-agents/handoff.json` (pane, socket, time,
     reason, the resume prompt) and starts `systemd-run --user
     --on-active=30s --unit=kronk-coord-handoff` with the environment
     herdr needs. One line of JSON on stdout; a refusal on stderr, exit
     1.
   - `fire` (the unit runs it): the file is fresh (under 15 minutes) and
     names a pane that exists; waits up to 15 minutes for the pane to be
     idle with an empty input line (`herdr pane read`), so it never
     types over Drew; sends `/clear`; waits for idle; checks the pane
     shows a fresh session; sends the resume prompt; deletes the file;
     records the handoff (`work.py note`). Any failure: the file kept,
     nothing more typed, a push to Drew's phone through
     `scripts/lib/notify.sh` saying what stopped it.
2. The resume prompt: "Resume as the coordinator: read CLAUDE.md, run
   python3 scripts/work.py resume, and run the next queued work item by
   docs/sprint/WORKFLOW.md. At its promotion, arm the handoff
   (scripts/coord_handoff.py arm)." Kept in one place in the script.
3. On and off in the work-state database, by `work.py` (its `meta`
   table, or a column if the build finds `meta` wrong for it; the
   database's single-writer rule holds): `work.py handoff on|off`, and
   `resume` prints the state. Off by default. `arm` refuses when off,
   when the queue is empty, when the next item waits on Drew, when the
   escape watch has tripped, and after six handoffs in one day.
4. WORKFLOW.md gains a section: when the coordinator arms the handoff
   (after `work.py promote`, the item's workspaces closed, and anything
   Drew said recorded), what the fresh session does first, how Drew
   turns it on and off, and what to do when a push says it stopped.
   CLAUDE.md's bootstrap points at it in one line.

## Criteria

1. First, in a probe: a scratch herdr workspace running a fresh Claude
   Code session (`agent.py launch … --probe`, or by hand), told a word
   to remember; `fire` against that pane clears it (asked for the word
   after, it does not have it) and the resume prompt arrives as a new
   turn. Pane text quoted. If `/clear` does not run as a command, stop
   and report.
2. `arm` refuses, writing nothing and starting no unit, in each case of
   plumbing 3 and when an agent is working; tests in the suite with a
   fake herdr and a fake `systemd-run`.
3. `fire` never types into a pane that is not idle or whose input line
   is not empty; waits, then gives up with a push (dry run in the
   suite, `KRONK_NOTIFY_DRY_RUN=1`); a stale or missing file does
   nothing.
4. The probe's full loop: `arm` in the probe session with handoff on,
   the unit runs 30 s later, the probe is cleared and resumed, the
   handoff noted; `systemctl --user list-units 'kronk-coord-handoff*'`
   shows nothing left behind.
5. `work.py handoff on|off` and `resume`'s line; the database's tests
   still pass.
6. The suite passes; last lines quoted.
7. By the coordinator at promotion: WORKFLOW.md's section read against
   what was built; the handoff left off; Drew turns it on.

## Out of scope

- Clearing agents' sessions (they are fresh each step already).
- Anything on the voice or chat path.
- Measuring the token saving beyond the bootstrap cost the probe shows.

## Rulings

- 2026-11-27, coordinator, on `M41-build.md`'s decisions: all stand.
  Decision 3 (`arm` refuses while an item is under way) is taken: the
  handoff belongs after `work.py promote`, and a multi-step item hands
  off only at its last step.
