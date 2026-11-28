# Feature: the coordinator clears its session between work items (`scripts/coord_handoff.py`)

**Shipped:** work item M41 (2026-11-27 build). **Origin:** Drew,
2026-11-27: "what i actually need you to do is '/clear' your session
before picking up work items so we save on token burn", and, on the
coordinator's plan, "I like the systemd idea. It should use option 1 -
clear and resume on every work item." Criteria and evidence:
`docs/sprint/M41-criteria.md`, `M41-build.md`. How the coordinator uses
it: `docs/sprint/WORKFLOW.md`, "Clearing the coordinator between items".

## What it does

At the end of each work item the coordinator arms a one-shot transient
systemd unit and ends its turn. The unit types `/clear` into the
coordinator's own herdr pane, checks a fresh session came up, and types
the resume prompt, so the next item starts in a fresh session that reads
its state from the work-state database (`docs/features/work-state.md`).

A Claude Code session cannot run `/clear` on itself (only the person at
the prompt types it), session-scoped cron and wakeups fire inside the same
session, and `claude -p` cannot ask Drew anything. herdr drives panes from
outside, and `systemd-run --user --on-active` gives a timer and service
that are never installed and are gone once they have run.

| Command | Does |
| :-- | :-- |
| `coord_handoff.py arm [--reason T]` | the coordinator's last step of an item: checks, writes the handoff file, starts `kronk-coord-handoff` 30 s out |
| `coord_handoff.py fire` | what the unit runs: wait for the pane, `/clear`, check, resume prompt, record |
| `coord_handoff.py cancel` | stop the unit if it is loaded and remove the file |
| `work.py handoff on\|off` | the switch, in the work-state database (meta `handoff`); off by default |
| `work.py handoff` | what `arm` reads, as one JSON line |

`work.py resume` prints a "== Handoff" line: on or off, the last handoff,
and the handoff file's state (none, armed, or FAILED with the reason).

## arm

Refuses, writing nothing and starting no unit, when: the handoff is off;
an item is under way; the queue has no item that can start next (empty,
all held, or each waits on an unpromoted item); that item waits on Drew
(`waits_on` is `drew`, or Drew owes an open decision on it marked
`--blocks`); the escape watch has tripped (two escapes in the last ten
promoted items, the same count `resume` prints); six handoffs have been
recorded today (local day); an agent `agent.py` launched is working (the
caller's own pane is not counted); the caller is not in herdr
(`HERDR_ENV`, `HERDR_PANE_ID`); its pane hosts no Claude session herdr
names a session id for; a handoff file is there already (pending or
failed); the unit exists. A `systemd-run` failure removes the file it had
just written.

The handoff file, `~/.local/state/kronk-agents/handoff.json` (beside
`agent.py`'s state; `KRONK_AGENT_STATE` moves both), mode 600, holds the
pane, the herdr socket, the Claude session id herdr reports, the time, the
reason, the resume prompt, the unit name, the database and the next item.

The unit gets `PATH` (with herdr's directory), `HOME`,
`HERDR_SOCKET_PATH`, and `KRONK_AGENT_STATE`, `KRONK_WORK_DB` and
`KRONK_NOTIFY_DRY_RUN` when set, and has `HERDR_PANE_ID` and its siblings
unset. It is started with `CollectMode=inactive-or-failed` (a failed run
leaves no unit behind) and a 30-minute `RuntimeMaxSec`.

The resume prompt is one constant, `RESUME_PROMPT`. `--unit
kronk-coord-handoff-probe…` and `--prompt` exist for probes (the build's
criteria 1 and 4); `--prompt` is refused with the real unit name.

## fire

1. The file must be there, readable, the script's, not marked failed,
   armed under 15 minutes ago, and name a pane other than the caller's own
   `HERDR_PANE_ID`. Otherwise it does nothing: no herdr call, no push.
2. Waits up to 15 minutes for the pane to be ready at two reads 3 s
   apart: herdr says `idle` or `done`, the session id is the one that
   armed, and the input box is empty. Not ready in time: a push.
3. Sends `/clear` with `herdr agent prompt`.
4. Waits up to 90 s for herdr to report a new session id, idle, with the
   input box empty. Not: a push, and the resume prompt is not sent.
5. Sends the resume prompt and waits up to 30 s for `working` or
   `blocked`. Not: a push.
6. Deletes the file and records the handoff (`work.py handoff fired`: an
   update of meta `handoff_last_fired`, whose log rows are the day's
   count).

Any failure from step 2 on keeps the file, marks it failed with the
reason and time, types nothing more, and sends one push through
`scripts/lib/notify.sh` (tag `kronk-coord-handoff`) naming what stopped
it. `KRONK_NOTIFY_DRY_RUN=1` prints the push instead. Each step is a line
on stderr, so `journalctl --user -u kronk-coord-handoff` shows the run.

### The input box

herdr's status alone does not protect Drew's typing: a pane with text
typed and not sent reads `done`. `fire` reads the screen with
`herdr pane read --source visible --format ansi` and finds Claude Code's
input box, the last two full-width `─` rules with the `❯` line between
them. It is empty when that is the only line and nothing after `❯` is
drawn without the faint attribute (SGR 2). Claude Code draws its
next-prompt suggestion faint in an empty box; the first probe run read a
faint `/clear` suggestion as typed text and waited out its whole limit.
No box on screen (a permission dialog, say) is not ready.

## Measured (the build's probe, 2026-11-27)

- `/clear` sent by `herdr agent prompt` runs as the command; herdr's
  session id for the pane changes.
- `fire` to the resume prompt's turn: 9 s (3 s settle, 5 s for the new
  session).
- A fresh coordinator after reading CLAUDE.md, WORKFLOW.md and `work.py
  resume`: 75.5k tokens in context (`/context`: messages 36.4k, system
  tools 20.8k, memory files 7.8k, skills 6.4k, system prompt 3.1k).

## Limits

- Words Drew said that are not in a file or the database are lost by a
  clear. WORKFLOW.md has the coordinator record them before it arms.
- The input-box reading is Claude Code's screen layout (v2.1.332). If the
  layout changes so the box is not found, `fire` reads "no input box on
  screen", waits, and gives up with a push: it fails safe.
- Agents' sessions are not cleared (each step is a fresh agent already).

## Blog hooks

- "A session can't /clear itself": the fix is a process outside the
  session that types the command, and checks it by the session id, not
  the screen.
- herdr's `done` with half a sentence in the input box: agent status is
  not the same as "safe to type".
- The ghost in the prompt: a faint next-prompt suggestion that read as
  typed text and held the first probe run for its full wait. Fixed by
  reading the screen with its attributes.
- Transient units as a one-shot scheduler: nothing installed, nothing
  left, refused if one of the name exists.
