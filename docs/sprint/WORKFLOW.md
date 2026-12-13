# Work-item workflow: coordinator, build agent, test agent

How the refactor sprint (2026-11-15 to 2026-11-21, items M1 to M23) was
run, revised 2026-11-24 (last section), written down so a later session
runs the next item the same way. Use it when Drew orders a piece of work
as a work item, or asks for "an Opus agent" to build or investigate
something.

"Sprint" was the name for that one run through a long backlog and is not
used for new work. A piece of work run this way is a work item. The
directory `docs/sprint/`, the item numbers and the old
`sprint-<item>` tags keep their names; new tags are `item-<item>`.

A small fix that needs neither a build agent nor a test agent does not
need this: the session makes it inline under CLAUDE.md's "Definition of
done". The rule below that the coordinator writes no code starts when an
item's criteria file is committed and ends when it is recorded as
promoted (`work.py promote`). A
fix to an item under way is never the inline kind.

## Roles

| Role | Model | Flags | Where |
|---|---|---|---|
| Coordinator | the session Drew talks to | | its own herdr pane |
| Build agent, fix agent | Opus 5.5 (`claude-opus-5-5`) | `--effort high --dangerously-skip-permissions` | its own herdr workspace |
| End-to-end test agent | Opus 5.5 (`claude-opus-5-5`) | `--effort medium --dangerously-skip-permissions` | its own herdr workspace |
| Design reviewer (large items, and every tier 3 item), investigator | Opus 5.5 (`claude-opus-5-5`) | `--effort medium --dangerously-skip-permissions` | its own herdr workspace |

Test, review and investigate agents ran Fable 5.2 at effort medium until
2026-11-26, when Drew moved them to Opus 5.5 at effort medium for the
Fable token use ("change the workflow to use Opus at medium effort for
future runs"). The test agent is still a fresh agent each round, so its
reading is not anchored on the builder's; the model is now the same.

The coordinator investigates, writes the criteria and the briefs, rules on
findings, deploys, and reports to Drew. It does not build the item, and it
writes no code into the repo at any point, the time after the last test
included. Its own commits are the criteria, rulings, the promotion's checks
and docs. The test agent is always a different agent from the builder, and
a fresh one each round, so its reading is not anchored on the builder's.

One agent runs at a time. They share one working tree.

## Steps for one item

1. **Investigate.** Before any criteria, the coordinator checks the
   premise of the order against the running system: the containers and
   units (CLAUDE.md, "Verify, don't trust the docs"), the logs, the traces,
   the incident doc. The criteria file states what was checked and what
   was found. A premise that does not hold goes back to Drew before
   anything is built.
2. **Pass criteria.** The coordinator writes `docs/sprint/<item>-criteria.md`:
   source (Drew's words, the incident doc), what the investigation found,
   scope, what is out of scope, numbered pass criteria, and any condition
   Drew set, quoted with its date. The criteria file is the item's plan
   doc in the sense of `ROADMAP.md`'s docs lifecycle; the feature doc in
   `docs/features/` is still written or updated when the item ships, and
   a criterion says so. It ends with a handoff line: one plain
   sentence that becomes the subject of the build commit and the first
   words of the promotions entry. Commit it.

   The coordinator decides plumbing (names, storage, which module, which
   test) and records each decision in the criteria file. A question goes to
   Drew only when two readings of his order lead to different features, or
   when the step is his by rule (CLAUDE.md, "Ground rules"). It is asked
   in plain words with a recommendation.
3. **Design review, for a large item.** Large means any of: it touches the
   pipeline, routing, the shims or the agent loop; it deletes or moves
   data; it installs a host unit or timer; it needs an HA or MA change;
   the coordinator expects more than one build session. A fresh reviewer
   reads the criteria and the code they name, and writes
   `docs/sprint/<item>-review.md`: criteria that cannot be checked,
   criteria that contradict each other or Drew's conditions, cases the
   scope leaves undecided, a simpler design if it sees one. It changes
   nothing else. The coordinator checks each claim against the code and
   revises the criteria before the build. A small item skips this step.
4. **Build.** A build agent in a new workspace. Its brief names the files
   to read first, the jobs in order, the guard rails (below), and the
   report it writes: `docs/sprint/<item>-build.md`. It commits its work
   and its report and leaves the tree clean.

   One build session has one narrow goal and one clear stop. An item with
   separable parts is split into steps, each with its own criteria, build
   and test (M21 step 1 and step 2 were run this way). Agents ask Drew nothing; a
   question goes in the report and the agent stops.
5. **Test.** A test agent in a new workspace (tier 1: only when the
   table below calls for one). Its brief gives it the
   criteria and the build report, not the coordinator's opinion of the
   build. It tests on the dev pair and by reading production; it writes
   `docs/sprint/<item>-e2e.md` with a verdict per criterion and commits it.
6. **Fix loop.** On a failure: a fix agent (`<item>-fix1.md`), then a new
   test agent (`<item>-e2e2.md`). At most three failed fix rounds, then
   stop and report to Drew. The coordinator may rule on a finding instead
   of sending it back (ship a feature switched off, accept a stated
   limit); the ruling goes in the criteria file and the next brief.

   A fix, however small, is still a fix agent's, never the coordinator's.
   Whether a fresh test agent checks it depends on the item's tier
   (below). A should-fix finding that is not worth a round is left over,
   and it is recorded as a leftover (`work.py matter add leftover`).
7. **Promote.** The coordinator runs the suite, tags `item-<item>`, runs
   `scripts/deploy_tag.sh plan <tag>` then `deploy <tag>`, verifies live
   (CLAUDE.md, "Definition of done"), writes the checks it made to
   `docs/sprint/<item>-promote.md`, commits it, and records the promotion
   with `work.py promote <item> --tag … --deployed yes|no` (the checks'
   path is its `--verified`). A deploy with no item is recorded with
   `work.py promote --label "…" --tag … --verified PATH`. What is left
   over goes in as leftovers and decisions. If Drew orders something
   shipped that no test agent saw, `--untested` names it. Since work
   item M34 (2026-11-26) `/work` shows promotions from the database;
   `docs/sprint/PROMOTIONS.md` is frozen and nothing is added to it.
8. **Close.** Each agent's workspace is closed once its report is
   committed. Only the coordinator's workspace stays.

## How much testing an item gets (Drew, 2026-11-24)

The suite (`./scripts/run_tests.sh`, about four minutes) runs on every
code change: the build or fix agent that changes code runs it before it
commits (CLAUDE.md, "Definition of done"), and the coordinator runs it
once on the tree it tags. Test and review agents change no code and do
not run it; the coordinator's run before the tag stands for them. While
they work, agents run the tests that touch their change. What is sized
to the item is the work around it (and "Measure once", below). The coordinator names the tier in the criteria file, by
the widest thing the item touches.

| Tier | What it is | Review | Test | After a fix round |
|---|---|---|---|---|
| 1 | Tooling, docs, a config or model swap; nothing a request to production runs through | none | none by default: the build's own live check of the item's premise and the suite are the test; a test agent only when the build reports something it could not settle | the coordinator reads the fix's diff against the ruling and the suite's result, and says so in the promotion's checks |
| 2 | A page or a feature on production that is not in tier 3 | when step 3 calls it large | one test agent | as tier 1; a fresh narrow test only when the fix reaches beyond its findings (a new path, another file's behaviour) |
| 3 | The pipeline, routing, the shims, the agent loop, voice, or anything that moves, migrates or deletes stored data | always | a test agent | always a fresh test agent, narrow: the diff, the criteria it touches, the suite |

In tier 1 and 2 the coordinator grades a test's findings itself; the
brief's "blocker" list is a guide, and a finding with no effect in use is
a should-fix whatever the list says.

**The watch on this rule.** Drew: "let's be observant going forward. If
we create a lot of bugs, we'll need to go back to full testing for
everything". An *escape* is a fault found after promotion, in an item
that was promoted under tier 1 or 2, that a second test round or a design
review of that item would plausibly have caught. Each one is recorded
where the item's promotion is recorded, with what would have caught it.
At the second escape within any ten promoted items, or at the first one
that broke voice, chat or stored data, the coordinator stops using the
tiers, runs every item as tier 3, and tells Drew in the same report. Only
Drew turns the tiers back on. The count of escapes is part of the
start-of-session report.

Why: M28 (a 730-line helper that no production request touches) got a
build, a full test, a fix round and a second full test; its two
"blockers" were a workspace left behind when a disk is full and a
gitignored cache file.

### What a test is for, and when the rounds stop (Drew, 2026-11-26)

Drew, after M30 took nine test rounds and five fix rounds in one night:
"are you wasting a lot of time with testing corner cases?" and, on the
coordinator's three proposals, "Yes, be more thoughtful about testing so
we don't waste tokens on corner cases". These hold in every tier and
come before the table's last column where they differ.

1. **Ordinary use first.** A test brief tells the agent to spend its
   first effort on what the house actually does with the thing: the
   phrases people say, a conversation of more than one turn, the page
   as someone opens it, the command as the coordinator types it. Then
   the criteria. Hunting for a way to break it comes last and is
   bounded by the brief.
2. **A blocker is something that happens.** A brief does not say "any
   way X can ever be wrong is a blocker". A finding is a blocker when
   it occurs in the live data or in ordinary use, loses or damages
   stored data on a path someone will take, or breaks voice or chat.
   The coordinator grades every finding by that, in every tier, and
   asks the test agent for the evidence either way (how often in the
   live data; what a person would have to do to reach it).
3. **One fix round by default.** After it, the tier's check of that fix
   (tier 3: a fresh narrow test of the diff). Whatever that check finds
   is graded by point 2: what does not happen in live data or ordinary
   use is a leftover, recorded, and no round is ordered for it.
4. **A second fix round needs a finding that passes point 2. A third
   needs a reason the coordinator states to Drew** in the report where
   it orders the round.
5. **The coordinator says what the testing cost** in the promotion's
   report: test rounds, fix rounds, and which of them found something
   that happens.

Why: of M30's 5.5 hours about two went on cases absent from the data
(a recording link that needs a week's outage or a read cut at a day
mark; ways a test written to do so could get past the suite's guard; a
backfill fault that matched none of 113 runs), ordered by briefs that
called any wrong row a blocker and checked by a fresh adversarial agent
after every fix. The same morning Drew hit a fault in a plain two-turn
chat ("play that album") that no test had ever tried. The first fix
round of each step did find things that happen; the later ones mostly
did not. The escape watch above is the check on this rule too: a fault
after promotion that a dropped round would have caught is an escape.

### Measure once (Drew, 2026-11-27)

Drew, after a night of items: "Most of your time creating new features
is in testing. Why?", and on the coordinator's answer, "Update the
workflow testing rules". These hold in every tier, with the two
sections above.

1. **One agent measures live.** The build agent makes the change, runs
   the tests that touch it and the suite, and checks on dev only what
   it cannot build without (the premise of the item, as M41's first
   criterion was). The live counts on dev are the test agent's alone.
   In tier 1, where no test agent runs by default, the build's check
   and the suite are the test. At promotion the coordinator repeats one
   sample on production, not the set.
2. **Small counts.** A criterion asks for three tries, not ten, unless
   what it measures is a rate (a model's error rate, a cache hit
   rate), and then it says why the number. A soak is minutes, not tens
   of minutes; an outage of an hour or a run of a day only when the
   criterion is about that duration.
3. **Wall-clock waits are named in the criteria file** with their
   cost (ten pairs a minute apart is twelve minutes), so the
   coordinator sees what it is ordering.
4. **A review measures only what decides the design.** Figures the
   build or the test will produce again are left to them.

Why: in the night of 2026-11-26 and 27 a test agent took about as long
as the build it tested (M32 steps 2 and 3: 89 minutes of tests against
88 of builds and fixes; M38 18 against 20), and the coordinator's own
checks came on top. The same cache figures of M37 were measured by the
review, the build, the test and at promotion; the suite ran more than
thirty times, about four minutes each; criteria asked for ten of ten
where three would have shown the same. The first full test of each M32
step found faults that happen; M38's test and the narrow retests found
none.

`/work` (work item M27, `docs/features/work-page.md`) shows this workflow's
state, read every minute from the step files in `docs/sprint/`, the
promotions log, git, and the names and statuses `herdr agent list` gives.
Two habits are therefore load-bearing: an agent is named `<item>-<role>`
(`m27-build`, `m27-test2`, `m27-fix1`; review, build, test or fix), or it
is shown under "Other agents" and not on its item; and a finished agent's
workspace is closed, or the item shows it as "done, workspace still
open". The coordinator's own pane is the one unnamed agent in the repo;
it is shown as "coordinator: working" or "idle".

## Start of every working session

Run `python3 scripts/work.py resume` first (work item M33,
`docs/features/work-state.md`). The state of every item, the ordered
queue, the leftovers and the decisions owed to Drew are in one SQLite
database outside the repo (`~/.local/state/kronk-work/work.db`), written
only through `scripts/work.py`; `scripts/agent.py` records each agent's
step itself. `resume` prints, in this order: what `check` found (rows
against git, herdr and the files), what is under way with its computed
stage and agent, the queue, the decisions Drew owes, the open leftovers,
the escape count within the last ten promoted items, the tree, the agents
`agent.py` knows, and the last five writes.

Settle each `check` finding with the command it prints before anything
else. Then do the two sweeps `resume` does not cover: in Grafana, the
voice runs marked as corrected since the last session
(`docs/features/voice-capture.md`); and every `ROADMAP.md` entry that
waits on something outside the repo (an upstream release, a merge),
checked against its source, saying what moved. Report to Drew what needs
a decision, with the escape count.

Each open leftover is fixed (inline when it is a small fix to nothing
under way, by a fix agent otherwise), proposed to Drew for `ROADMAP.md`,
or closed with how (`work.py matter close <id> --how …`). A list nobody
reads is worse than no list.

**The queue and the state are changed only through the tool**, as things
happen, not at the end of a session: a session can stop at any moment
(on 2026-11-24 an API error stalled the coordinator for eight hours) and
the next one starts from what is recorded.

- An order from Drew: write and commit the criteria file, then `work.py
  add` (it allocates the number) and `work.py step add <item> criteria`.
  Order: `move`, `hold`, `unhold`, `drop --why`, `after`.
- Before an item's first agent: `work.py start <item>`.
- After each step: `work.py note <item> --next "…"` with what the next
  session should do, and `--waits` when it waits on Drew, on another
  item or on something outside.
- A ruling on a test: the ruling in the criteria file, and `work.py
  grade` when the coordinator grades against the report's verdict.
- A question asked of Drew: `work.py matter add decision --owner drew …`
  when it is asked. **When Drew answers, record the answer (`work.py
  matter close <id> --how "Drew, <date>: …"`) before acting on it.**
- A promotion: the checks in `docs/sprint/<item>-promote.md`, committed,
  then `work.py promote <item> --tag item-<item> --deployed yes|no`.
  Leftovers: `work.py matter add leftover --owner drew|coordinator`. An
  escape: `work.py matter add escape --item <the promoted item>`.
- Never paste multi-line text into the tool; it refuses a newline.

Since work item M34 (2026-11-26) `/work` is drawn from the database's
dump (`scripts/work_export.py` reads `work.db.dump.sql`, which every
write refreshes), so what the tool records is on the page within a
minute and nothing is written twice.

## Clearing the coordinator between items

Since work item M41 (2026-11-27; `docs/features/coordinator-handoff.md`)
the coordinator starts each item in a fresh session, to save the tokens a
long session carries (Drew, 2026-11-27: "'/clear' your session before
picking up work items so we save on token burn"). A session cannot type
`/clear` into itself, so it arms a one-shot unit that does it from outside
through herdr. It is off by default; Drew switches it.

**When the coordinator arms it.** After `work.py promote`, with the item's
workspaces closed (`agent.py list` shows none working), everything Drew
said that is not in a file recorded (`work.py note`, `matter add`), and the
tree clean. A clear loses whatever was only in the session. Then, as the
last tool call of the turn:

```bash
python3 scripts/coord_handoff.py arm --reason "M<n> promoted"
```

and a short final message, and the turn ends. Nothing runs after it.
`arm` refuses, writing nothing and starting no unit, when the handoff is
off, when an item is under way, when the queue has no item that can start
next, when that item waits on Drew (its `--waits drew`, or a decision of
his with `--blocks`), when the escape watch has tripped (two escapes in
the last ten promoted items), after six handoffs in one day, when an agent
`agent.py` launched is working, outside herdr, and when a handoff file is
there already. A refusal is not an error: report the item as usual and
stop.

**What happens.** 30 s later the unit (`kronk-coord-handoff`, transient,
gone once it has run) waits up to 15 minutes for the coordinator's pane to
be idle with an empty input line, so it never types over Drew; then it
types `/clear`, checks herdr reports a new session id, and sends the
resume prompt (`RESUME_PROMPT` in the script): read CLAUDE.md, run
`work.py resume`, run the next queued item by this file, arm the handoff
at its promotion. The fresh session does exactly that: the steps of
"Start of every working session", then the item at the head of the queue.
The handoff is recorded (`resume` prints "== Handoff" with the last one).

**How Drew turns it on and off.** `python3 scripts/work.py handoff on`, and
`off`. To stop one already armed: `python3 scripts/coord_handoff.py
cancel`, or start typing in the coordinator's pane (the unit waits, then
gives up with a push).

**When a push says it stopped.** The push names what stopped it (the pane
was busy or had text in it for 15 minutes, `/clear` gave no fresh session,
the resume prompt started no turn, or the handoff was not recorded).
Nothing more was typed. `resume` shows the handoff as FAILED with the
reason, and `journalctl --user -u kronk-coord-handoff` has each step.
Look at the pane, clear the cause, run `coord_handoff.py cancel` to remove
the file, then either type `/clear` and the resume prompt by hand or tell
the session to go on.

## Where the steps came from

The steps for investigation and design review, the one-goal rule for a
build session, the handoff line, the session-start sweep, and the rule
that the coordinator writes no code, were added 2026-11-24 from a
comparison with the build workflow of another system (Aurora, a personal
assistant built on Claude Code). The receipts in this repo:

- M1b removed the hot tub monitor on a plan that said it was broken. It
  had been working since 2026-10-24. Drew reversed the removal the next
  day. (Step 1.)
- M16 and M18 each took four tests and three fix rounds. Design problems
  were found in test rounds. (Step 3.)
- On M9, M12, M13, M16, M18, M22 and M23 the coordinator changed code
  after the last test. Each change was named as untested, and stayed
  untested. (The coordinator rule; step 6.)
- The "Held or left over" column holds dozens of notes with no owner.
  (The session-start sweep.)

Considered in the same comparison and not adopted:

- **A context cap in every brief** (the agent stops at about 200K tokens
  of context). Cut by Drew, 2026-11-24: the number was the other system's,
  no build session here has been measured, and it is not known that an
  agent can read its own context size. The one-goal rule stands in its
  place.
- **A separate attack agent for guards.** The test agent already attacks
  (M3), and the coordinator grades what it finds. The other system's own
  trial found that a cold attacker always finds something.
- **A drop box the assistant writes defect notes into.** It needs a model
  that can write a useful defect note; the local models cannot. The
  code-written signals (the corrected-run mark, failed traces) are read in
  the session-start sweep instead.

Four changes from the comparison need a build. Drew admitted all four to
`ROADMAP.md` on 2026-11-24 ("Build workflow: agent isolation and code
gates", under Next), where their order and open questions are kept: auto
permission mode in place of skipped permissions, a git worktree per
agent, a land gate in code, and release as code. Until each one ships,
the steps above stand as written.

What this workflow has that the other system lacked, and should keep: the
fresh test agent every round, criteria committed before the build, the
cap on fix rounds, and the promotions log. At least 9 of the 24 tested
items of the 2026-11 run failed their first independent test with a green suite.

## Launching an agent in herdr

Use `scripts/agent.py` (work item M28, `docs/features/agent-tool.md`).
Each subcommand is one step the coordinator chooses to take; none of them
runs the whole life of an agent. Each answers in one line of JSON on
stdout (`peek` prints the pane as text); a refusal or a herdr error is one
line on stderr and exit 1. The coordinator must be inside herdr. The brief
goes in a file in the session scratchpad, not on the command line, and
does not carry the guard rails: `launch` appends the section below, whole,
read from this file at launch, and there is no option to leave it out.

```bash
S=<scratchpad directory>
A=scripts/agent.py
$A launch M24 build --brief $S/m24-build.txt --report docs/sprint/M24-build.md
$A status m24-build           # where the agent and its work stand
$A wait m24-build             # run in the background; exit 0 done, 2 time limit, 3 stopped, 1 error
$A peek m24-build             # the last 40 lines of its pane
$A prompt m24-build --file $S/m24-followup.txt
$A wait m24-build --expect-commit   # after a follow-up that asks for a commit
$A close m24-build            # once its report is committed
$A list                       # every agent the tool launched and still knows
```

**Exit 3 is not "the agent stopped".** An agent that ends its turn while a
background shell of its own runs (a bench, the voice replay) shows as
`done` in herdr, and `wait` exits 3 after `--idle-limit` (300 s) though the
agent resumes when the shell ends. On every exit 3: `peek` first. If the
pane's footer shows a shell still running, wait again with a longer idle
limit (`$A wait <name> --idle-limit 1800`, in the background) and nothing
else; if no shell runs and the work is not done, it stopped, and the
coordinator acts. Never hand-roll a waiter: a `pgrep -f '<pattern>'` loop
matches its own command line and never ends (M56, 2026-12-12: the
coordinator's waiter sat for a day after the build had committed). Every
background wait ends in a notification the coordinator reads; a wait that
cannot end is a bug.

The role sets the model: `build` and `fix` run Opus 5.5 at effort high;
`test`, `review` and `investigate` run Opus 5.5 at effort medium; all
with permissions skipped. `--model` and `--effort` override. The name is
`<item>-<role>`, with `--round N` adding the number from round 2 on
(`m24-test2`; fix round 1 is `m24-fix`, round 2 `m24-fix2`), which is the
name `/work` reads a stage from. An `investigate` agent is shown under
"Other agents". `--probe` names an agent `<item>-probe-<role>`, which
`/work` does not put on the item, for trying the tool itself.

`build`, `fix`, `test` and `review` launch with `--report PATH` (the
file the agent commits; not a directory) or `--no-report`; without either
the launch is refused. `launch` refuses, changing nothing, when an agent
or workspace of that name exists, when another agent the tool launched is
`working` (`--parallel` allows it, for an investigation beside a build),
when the brief or the guard rails section is missing or empty, when the
brief holds a NUL byte, and when its state directory cannot be written.
The coordinator's own pane and agents started by hand are not in the
tool's state and do not count. An agent of the tool's name in a pane
other than the one it launched is `gone` to `status`, `wait`, `list` and
`close`.

`done` in `status` and `wait` is: herdr says `idle` or `done`, `git status
--porcelain` is empty, and the report named with `--report` (at launch,
`status` or `wait`) is in HEAD and was added or changed since the launch.
`wait` exits 3 when the agent is `blocked` or gone, or has sat idle for
five minutes (`--idle-limit`) with that not true: an agent that stopped
early or stopped to ask. The coordinator then peeks and decides. The
default time limit is 3 h (`--timeout`, seconds). Exit 1 is a refusal or
herdr failing three polls running. Git is read with optional locks off,
so a poll never makes an agent's commit fail.

A follow-up does not reset `done`: a report committed in the first round
still counts. `prompt` records HEAD as it sends; `status` then shows
`report.changed_since_prompt`, and `wait --expect-commit` waits for a
commit of the agent's since the last prompt. `agent_commits` is the
commits since launch without a `Claude-Session:` trailer, which the
coordinator's commits carry and the agents' do not; `commits_since`
counts both. `agent_commits` is `null` where no recent commit carries the
trailer.

Things that went wrong, and what to do:

- A prompt sent to an agent that has sat idle for a long time may not
  arrive (it was compacted). `prompt` checks the status moved to
  `working` and sends once more if not; its answer says `"sent": "once"`
  or `"twice"`. If it is still not working after two, peek before sending
  anything else.
- Read the agent's report from the committed file, not from the pane.
- `close` closes only the workspace the tool recorded at launch, and
  refuses while the agent is `working` unless `--force`.

## Guard rails in every brief

Agents run with permissions skipped, so the brief is the only fence. Every
brief carries these, in full:

- No deletion of data outside the repo unless Drew ordered it for this
  item. No changes to Music Assistant's settings. No firmware changes to
  pucks. No change on the MagicMirror Pi or any managed host. Stop and ask
  when a step is not reversible.
- Never `docker compose down -v`; never `--remove-orphans`. No
  `docker compose` typed in the working tree against the production
  `kronk` project. Agents do not run `scripts/deploy_tag.sh deploy|seed`,
  `scripts/upgrade_minor.sh` or `scripts/upgrades.py`; the coordinator
  deploys.
- No restart of Home Assistant, Music Assistant, production containers,
  llama units, LiteLLM or the wyoming units. Install, enable or start no
  systemd unit; touch no timer and nothing under `~/.config/kronk`.
- Never scan or discover on the LAN; no `.local` lookups; no request to
  any LAN address other than this host's loopback and the Docker network.
- No request to production chat routes, production tool_service music
  routes, HA's `kronk` pipeline, or production's `/ops/exec`,
  `/magicmirror/update`, `/fetch`, `/http_check`, `/config/reload`; no
  state-changing request to production `/settings`. Test on the dev pair.
- Make no sound. Music Assistant read commands only. Before any dev music
  request, check that `MUSIC_DRY_RUN=1`; never turn dry-run off. A test that
  sends nothing to a speaker (dry-run requests, the music bench, the voice
  replay) runs while players play (Drew, 2026-12-04); never pause, stop or
  change a player that is playing. No STT or wake-stage run (audio capture
  is on). Do not run `scripts/pipeline_bench.sh`.
- Leave the Shields alone, always (Drew, 2026-11-28): no command of any
  kind to `media_player.upper_shield`, `upper_shield_2`, `shield` or
  `shield_2` (or the TVs behind them), through HA, adb or anything else.
  Reading their state is fine.
- Send no notification to anyone's phone. A by-hand backup run carries
  `--no-notify` and `--dest <scratch>`; `/mnt/nas-backup` is really
  mounted.
- Do not edit `.env`, `.env.dev`, `./data` or the live config directories
  by hand. Never print a secret (the HA token, the MA token, the Grafana
  login, `KRONK_BACKUP_PASSWORD`, anything from `auth.db`). No household
  transcript text beyond the corpus and the incident being worked.
- Literal paths in any `rm`. No symlinks to repo data or secrets in
  scratch. Tests open no sockets. Temporary git repos set the user per
  repo. Finish background jobs before replying. Leave the git tree clean.
- No new special-case routing rule unless captured data shows the same
  failure several times.

## Git

Agents commit and tag locally, and should (Drew, 2026-11-26: "agents can
commit. agents SHOULD commit."); so does a session for code it writes
inline (CLAUDE.md, "Git"). The coordinator commits its own files: criteria,
rulings, promotion checks, docs, and changes to this file and to
CLAUDE.md that Drew has agreed (Drew, 2026-11-24). Since the merge of 2026-11-21 the working tree stays
on `main`, clean: the monthly patch run expects that branch
(`~/.config/kronk/upgrade.env`) and declines on a dirty tree. Nobody but
Drew pushes. Commits made by the coordinator or an agent end with the
attribution lines the session is given.

## Reporting to Drew

Each item ID gets a one-sentence description beside it; Drew has not
memorised the table. Failures are quoted, not summarised. What is Drew's
to do (a push, a spoken test, a decision) is listed last.
