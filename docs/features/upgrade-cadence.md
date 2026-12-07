# Upgrade cadence

Sprint item M18 (built 2026-11-18; fix rounds 1 to 3 the same day,
`docs/sprint/M18-fix1.md`, `docs/sprint/M18-fix2.md`, `docs/sprint/M18-fix3.md`). Pins stay; they now move on a schedule.
A monthly run applies patch releases by itself and says what it did; a
quarterly check writes a report on major releases and asks Drew to schedule
them. Build report: `docs/sprint/M18-build.md`. Plan: section "M18. An
upgrade cadence" of `Kronk evaluation findings and implementation plan.md`.
Since M54 (2026-12-07) the monthly run vets every version it would apply
and holds back any with a finding: "Vetting" below
(`docs/sprint/M54-criteria.md`, `docs/sprint/M54-build.md`).

## What is automatic and what waits for Drew

The rules live in one file, `scripts/upgrade_rules.toml`, one entry per pin
with a comment. Drew's mapping (2026-11-15):

| Component | Monthly, automatic | Quarterly report, then Drew's window |
| --- | --- | --- |
| Home Assistant | patch releases inside the pinned month (`2026.5.4` to `2026.5.5`) | a new monthly release |
| LiteLLM, Piper, Tempo, Grafana | patch releases | minor and major releases |
| SearXNG | a newer date build, at least 14 days old (it has no patch scheme; see the rules file) | none |
| nginx, Python base images | patch releases once pinned exactly; today the pins float, so they are skipped and reported | minor and major |
| llama.cpp, wyoming-faster-whisper | nothing | any new build or version, with the benches |
| Python lockfiles | nothing applied: patch releases are listed in the run's log | everything (see below) |
| Music Assistant (and its PO-token helper) | excluded | excluded, until the Pandora work is upstream |

A release is taken only when the project's release list (GitHub) and the
registry both have it and both dates are at least 14 days old. A registry
tag pushed more than 48 hours after its release is a moved (re-pushed) tag:
not taken, and the plan says so. A release whose date cannot be read is not
taken; a tag the registry has and the release list does not is not taken.
Docker Hub gives a push date per tag; ghcr gives none, so the image's build
time (its config's `created`) stands in. Where the registry is the release
list (SearXNG, nginx, the Python bases), there is one date. A version string the rule cannot parse is skipped and
reported (only ASCII digits count, and a part with a leading zero such as
`13.02.6` is not a version, except where a component is `zero_padded`, a
`YYYYMMDD` date); a pin that is not an exact version (`nginx:1.29-alpine`,
`python:3.12-slim`, `pip install uv`) is never changed.

## The monthly run

`systemd/kronk-upgrade-minor.timer` fires at 03:30 on days 1 to 7 of each
month. A night does what it can: a component not started (the house got
busy, the window closed) goes the next night, and the month is done when
every planned component has an outcome or the attempts run out. Step by
step (`scripts/upgrades.py`, `minor_run`):

1. Takes `data/upgrades/lock` and writes its holder into it. While it is
   held, `scripts/deploy_tag.sh deploy` refuses and names the holder; the
   run's own deploys carry its token. The quarterly check waits for the
   same lock. A status file that cannot be parsed stops the run: it is
   never read as empty.
2. If an earlier run finished components and died before its notice, it
   sends that notice now ("… (run <time>, which ended before its
   notice)"). If an earlier run died inside a component, its intent record
   is still in the status file: this run deals with it first (below, "An
   interrupted run").
3. Outside the night window (`night_window`, default 02:00 to 05:00 local)
   it declines without counting an attempt: the timer's boot catch-up
   (`Persistent=true`) at 19:00 does nothing, and the next night's firing
   runs. A missed day 7 is next month's.
4. Counts this month's attempt (at most 7); retries any notice HA did not take.
5. Plans: per component, the newest minor release that passes the rules
   above. Every pin is compared with what its container runs; a pin that is
   not what runs is reported (`MISMATCH`, one notice and a `/services`
   warning a month), never read as `CURRENT`. Then every planned version is
   vetted against the pin in OSV, PyPI or GitHub's repository advisories
   ("Vetting" below): a finding holds the component for the month, a
   lookup with no usable answer leaves it for the next night. Nothing to
   do: stops (a held component is still named to Drew).
6. Declines (and tries again tomorrow) when the household is busy or the
   tree is not ours: see "House busy" below; the last rollback failed or a
   component was left out of step; a deploy is running; the tree is not
   clean; HEAD is detached or not on the expected branch (`main` unless the
   install says otherwise: "Installing the timers"). A check
   that cannot be read (HA down, the probe silent) is a decline, not a pass.
7. Baseline: `./scripts/run_tests.sh` and the live dry-run replay on
   `kronk-dev`. If either cannot run, declines. A run whose every
   component to apply is `verify = "stack"` takes no baseline: none of
   them is judged against it (M55). A failed suite's reason quotes
   pytest's FAILED/ERROR lines (up to 8) and its summary line, and its
   whole output is kept in `data/upgrades/runs/<run time>-suite-baseline.txt`
   (see "A failed suite" below). A replay stopped by its
   player or dry-run check (exit 3) is declined with the replay's own stop
   reason (its result's `meta.stopped`), not its last line of output (M53).
   The replay's player check sets aside a player going `unavailable` or
   `unknown` or coming back from it, unless it comes back playing (M53).
8. One component at a time, in the rules' `order` (telemetry, Piper,
   SearXNG, nginx, LiteLLM, base images, then Home Assistant last, because
   every other replay goes through HA):
   - per-component checks: the night window is still open; no deploy has
     started; for the Kronk stack, production runs from a tag and HEAD
     differs from it only in `inert_paths`; for HA and telemetry, the
     compose file at HEAD has the running container's config hash, and no
     file the container bind-mounts from the working tree changed after
     the container started (paths the service reloads by itself, the
     rules' `live_binds`, aside); for HA, M12's H6 checks and H7b (the
     compose file renders, every bind-mounted path exists); the house busy
     check again;
   - the intent record is written to the status file before each step
     that changes git or what runs, and cleared when the component ends;
   - the pin is edited and committed: `upgrade: <name> <from> -> <to>`;
   - brought up: Kronk stack by `git tag upgrade-<run time>-<name>` and
     `scripts/deploy_tag.sh deploy`; telemetry by `compose pull` and
     `up -d --no-deps`; HA by M12's runbook in code (the running image id
     tagged `kronk/ha-rollback:<from>`, pull, H7b again right before the
     stop, `docker stop -t 120`, `up -d`). The log records the image kept
     for rollback and the digest pulled against the registry's at planning;
   - verified: the image runs, the health checks, the stack's checks (the
     deploy's own; for HA M12's H8 plus H7's mounts, StopTimeout and no
     unclean-shutdown line), the offline corpus, the replay against the
     baseline (a row that passed before and fails now, flappers excepted).
     A component the rules mark `verify = "stack"` (tempo and grafana:
     telemetry, no voice or chat request passes through it) stops after
     the image, the health checks and the stack's checks: no suite, no
     replay (M55). A row that passed in the baseline and fails now is
     asked once more by id (`voice_replay.py --id`, the same dry-run path,
     label `upgrade-<name>-reask`, its own `-replay-<name>-reask.json`);
     it is a regression only if it fails both times (any status but `pass`
     or `xpass` on the re-ask is a failure). A row that passes when asked
     again is logged and named in the notice ("failed once, passed when
     asked again"); one that fails again rolls the component back ("failed
     twice"). A re-ask that does not complete (exit 2 or 3, a player
     change, no readable result, a row missing) leaves every row it was
     asked as a regression, and the reason says why (M55). The re-ask's
     pipeline runs are the run's own, like any replay's.
     Right after `docker stop -t 120` and before the new container is
     created, the stopped container's `State.ExitCode` and
     `State.OOMKilled`: 137 or an OOM kill means HA did not shut down
     inside its grace period, a failed stop. A check whose own read fails
     (that exit code, Music Assistant's start time) is a failed check. In
     a rollback the same reading is reported and the old image is brought
     up all the same: stopping there would leave HA down on the version
     that just failed. A
     replay row that comes back with a player change after it executed is
     a failed verify at once (the replay's guard against a real action). A
     replay stopped by a player with no such row (exit 3) runs again for
     the rows it did not reach, up to three times five minutes apart, and a
     retry counts only when every row it selected has a result; a kept
     upgrade whose replay was retried says so in the notice. HA's "players as before"
     skips the rules' `flapping_players` (the television, both Sonos
     Moves) and does not count a move between idle, off, paused, standby
     and on; any other change fails, as does a player that was available
     and is `unavailable` after the wait. A rollback's check reports a
     player difference in the notice and never fails on it;
   - kept, or rolled back. See "Outcomes".
   Each outcome is written to the status file when the component ends. A
   component not started (the house got busy, the window closed, a
   precondition) goes again the next night; the month is done when every
   planned component has another outcome, or the attempts run out, and
   then the notice lists what never started.
   Just before the run's first change (the first pin commit, after every
   precondition and the baseline have passed) it sends "Kronk upgrade: the
   monthly patch run is under way" with the planned components. That one
   is best effort and never retried; a night that declines or starts
   nothing sends none.
9. One notice through `scripts/lib/notify.sh` when anything was changed or
   tried. A month whose last attempt ends with nothing applied (every
   component not started, or no baseline) also sends one notice and raises
   the warning, naming the reasons, as a month of declines does. Each
   declined or not-started night's cause is kept in the month's record
   (`months.<month>.nights`: date and one line), and that month-end notice
   lists them, oldest first, after the last night's reasons (M53).

It pushes nothing. Tags and commits stay local until Drew pushes.

## Vetting

Work item M54 (2026-12-07; Drew, decision #161: "I need you/kronk vetting
the patches"). It replaces vetting each run's versions by hand
(`docs/upgrades/2026-12-07-vetting.md`).

**Sources.** Each component the run may apply has `advisories` in
`scripts/upgrade_rules.toml`, a list of:

- `osv:<ecosystem>:<package>`: `POST https://api.osv.dev/v1/query` with
  the package, ecosystem and version (one leading `v` dropped: litellm's
  `v1.88.6` is PyPI's `1.88.6`). OSV carries OpenSSF's malicious-package
  feed, PyPA's and GitHub's reviewed advisories and the Go database. For a
  PyPI package the release is also read from
  `https://pypi.org/pypi/<package>/<version>/json`.
- `github-repo:<owner>/<repo>`: the repository's published security
  advisories (`GET /repos/<owner>/<repo>/security-advisories`), for a
  project with no package in OSV.

| Component | Source |
| --- | --- |
| tempo | `osv:Go:github.com/grafana/tempo` |
| grafana | `osv:Go:github.com/grafana/grafana` |
| wyoming-piper | `osv:PyPI:wyoming-piper` |
| searxng | `github-repo:searxng/searxng` |
| litellm | `osv:PyPI:litellm` |
| homeassistant | `osv:PyPI:homeassistant` |

nginx and the Python bases have none: their pins float and are never
applied. Give one a source before making its pin exact. `load_rules()`
refuses a source of any other kind.

**What a finding is.** After planning and the month's own adjustments
(held, done), each `UPGRADE` plan is vetted, the pin against the target,
in a dry run too. A finding is any of:

- **malicious**: an entry for the target whose id or an alias starts `MAL-`;
- **new advisory**: an entry for the target the pin does not have (entries
  matched by id and aliases; a `withdrawn` entry is ignored);
- **gone from PyPI**: PyPI has the pin and not the target, or marks the
  target yanked (PyPI having neither is not a finding);
- **repository advisory**: a published advisory newer than the pin's
  release (its GitHub release, or for SearXNG its Docker Hub tag's push
  date). Commit builds cannot be matched to a range, so any new one waits
  for Drew.

An advisory both the pin and the target have is **carried**: the upgrade
does not add it, so it is not a finding. Carried ids are logged and their
count is on the plan line (`vetted: 1 carried (GHSA-…)`). Holding a target
for the pin's own advisories would keep the same exposure and lose the
fixes.

**Held.** A finding makes the plan `HELD` with the finding in its detail.
It is not applied. The month's `held_back` records it (`vetting: <to>:
<finding>`), so later nights skip it without a lookup. It is named to Drew
once, the night it is first held: as lines in that night's notice when the
run sends one, otherwise in a notice of its own ("Kronk upgrade: held back
<name> <to>: <finding>"), and an `attention` entry (`vetting:<name>`) on
`/services` until `ack`. A month whose every planned component is applied,
rolled back or held is done. The run does not walk down to an older
release: next month re-plans, and Drew decides.

**Not vetted.** A lookup that fails, an answer of a shape the code does not
expect, a pin whose release date cannot be read (`github-repo`), or a
component with no source: the plan is `UNVETTED`. It is not applied that
night, not held, and tried again the next night; the night's record
(`months.<month>.nights`) names it; it never marks the month done. If the
month's last attempt still cannot vet it, the month-end notice says so. A
finding from one source holds even when another source failed.

**By hand.** `python3 scripts/upgrades.py vet <component> <version>
[--from <pin>]`: the same vet, the pin read from the repo unless `--from`
gives one. It prints each source's ids for the pin and the target, the
carried ones, the findings and a verdict, and exits 0 clean, 1 a finding,
2 not vetted. No lock, no status, no notice. Use it for any pin bump made
outside the run (the standing rule: vet every upgrade).

**Lookups.** `api.osv.dev` is an allowed lookup host. The OSV query is the
one POST any lookup makes; `Web.post_json` refuses every other URL, and
every other host stays GET only. The body names a public package and
version, as the GitHub and PyPI URLs already do; the User-Agent is the same
generic one. About two OSV queries and two PyPI reads per planned
component, once a night, cached for the run and counted on the `lookups:`
line.

**What it does not cover.**

- A compromise of an image alone, with no package entry (a re-pushed
  Docker tag of a clean source release). The existing guards stand: both
  dates at least 14 days old, the moved-tag check, and the digest pulled
  checked against the one at planning.
- A compromise not yet in OSV's malicious-package feed. `min_age_days`
  (14) gives the feeds two weeks; both 2026 litellm compromises were
  entered within that.
- Grafana's own advisories. OSV matches the Go module loosely (it has no
  `/v13` path), so Grafana's CVEs are weakly covered (CVE-2026-88943, fixed
  in 13.2.7, does not show); a malicious-package entry would.
- News or web reports with no structured entry, the lockfile report lines
  and the quarterly major report (Drew applies neither unread).

### House busy

"Busy" means the household: a request on production's chat and voice
routes in nginx's log in the last 5 minutes, a satellite not idle or
changed in that time, a media player `playing` or `buffering` (a paused,
idle or `on` player does not decline: Drew's ruling, D4 in the end-to-end
report), or voice_tracer holding a run from the household. The run's own
work is not counted:

- requests under `/dev/` (the dev path, where the replay's runs go);
- requests carrying the run's own User-Agent, `kronk-upgrade/<run
  time>-<random>`, which it hands to `deploy_tag.sh` (`KRONK_CLIENT_UA`)
  for its `/api/chat` check. The value is new every run and appears nowhere
  else, so a household request (HA's aiohttp, a browser, curl by hand,
  another run) never carries it;
- held runs listed in voice_tracer's state file that are on the `kronk-dev`
  pipeline (HA's `pipeline_debug/list`, read-only) or from the run's own
  replays: every run a replay row claimed (`pipeline_run_ids`; each
  `kronk-dev` run at or after the row's start that no earlier row claimed,
  M53), since HA's list keeps only the last 10 runs per pipeline. A dry run
  takes no baseline, so it claims nothing: right after a replay it can
  report the replay's held runs as the household's.

A "Hey Jarvis" request by a person also goes to `/dev/`, but it changes its
satellite's state, which the satellite check counts.

### Outcomes

Each component ends one way, and the notice line puts the state first
(what git has, what runs; "Home Assistant is down" in those words when it
is) and the detail after:

- `upgraded`: kept.
- `rolled back to <from>`: verify failed after something changed; the pin
  is back by a commit, the previous tag deployed or the previous image up,
  and that verified.
- `not applied`: a step failed before anything changed what runs (a tag
  that exists elsewhere, a failed pull, a missing precondition, a tag that
  moved since planning: for the Kronk stack too, whose image is pulled and
  its digest checked before the tag and the deploy). The run reverts its
  own pin commit; nothing is restarted.
- `not started`: a precondition was not met; nothing was committed.
- `ROLLBACK FAILED`: a rollback ran and failed. The run stops; later runs
  decline until `python3 scripts/upgrades.py ack`.
- `OUT OF STEP`: git and what runs could not be put back in step (a revert
  that failed, an uncommitted change). Stops and blocks like a failed
  rollback.

Both keep the component's intent record, marked `blocked`: no recovery
acts on a blocked record, the run declines on it, and the hourly command
can still start a Home Assistant the run had stopped. Only `ack` drops it.

### An interrupted run

A run killed inside a component (a reboot, OOM, `systemctl stop`, the
unit's 4 h timeout) leaves its intent record: the component, from and to,
the step, where HEAD was when the component started, the previous
production tag and the run's own tag (Kronk stack), the config hash before
and after the pin commit (telemetry, HA), HA's previous image id, and
`ha_stopped` once the run itself has issued `docker stop` to HA. Recovery
acts by itself only when the world is exactly what the record says. It is
the only thing the next run does: whatever it ends in, that night's run
stops there (no other component is tried, no attempt is counted).

A read that fails (production's tag, `docker inspect`, git, `compose
config`) is unknown, never a fact: nothing is done, the record is kept,
the warning says "could not read <what>: <error>; will look again", one
notice says the same, and the next firing looks again (the next monthly
firing for a recovery, which is days 1 to 7; the next hour for the hourly
command's start of HA). "Someone else deployed in between" is said only
when production was read running another tag. A record is dropped only
by a finished recovery, by "nothing was out of step", or by `ack`.

Home Assistant down comes first, before the window and month checks: a
stopped `homeassistant` container is started as it is (`docker start`, no
compose, no recreate, no pin or git change). That start needs no tree; it
is the one action a recovery takes off the expected branch or with a
dirty tree. Then the rest below runs on what it finds. A missing container
(a `compose up` cut short) is created on the rollback image with `compose
up` and no stop only when the run's tree checks pass (expected branch, not
detached, clean, no commits the record does not explain, git at either
version), the file at HEAD still gives the config hash the record has for
that pin, no bind-mounted file of the repo changed since the run started,
and M12 H7b passes, whatever the pin on disk says; the pin is put back by a
commit first if git has the new one. If any of these fails, HA stays
absent: OUT OF STEP, "Home Assistant is down". No rollback ever runs
`docker stop` on a container that does not exist or is already stopped.

Then, in order: HEAD detached or on another branch, the working tree not
clean, HEAD carrying commits the record does not explain (anything but the
run's own pin, rollback, revert or a quarterly report), or git at neither
version: OUT OF STEP, nothing touched (a record for a component with no
container comes before these, below).

| Component | Found | Done |
| --- | --- | --- |
| no container (the Python bases) | git at either version | recovered: nothing to recover |
| no container | git at neither | OUT OF STEP |
| Kronk stack | production runs the run's own tag | deploy the recorded previous tag (pin back first if git has the new one), inside the night window with the house quiet, else one notice and it waits; verified |
| Kronk stack | production runs the recorded previous tag, the component runs the old version | pin put back by a commit if git has the new one; nothing restarted |
| Kronk stack | production runs the previous tag, the component runs anything else | OUT OF STEP |
| Kronk stack | production runs another tag | OUT OF STEP: "someone else deployed in between"; the notice names the tags; nothing deployed over a person's deploy |
| Kronk stack | production runs no tag (read, not a tag) | OUT OF STEP, saying so |
| Kronk stack | the previous tag no longer exists | OUT OF STEP |
| Telemetry, HA | the old version runs | pin put back if git has the new one; nothing restarted |
| Telemetry, HA | the new version runs, and the container is the one the run created (its config-hash label), the file at HEAD still gives the hash the record has, no bind-mounted file changed after the start, and (HA) H7b passes | `up -d` of the previous image (HA: stop, `up -d`, by the recorded image id), inside the window with the house quiet; verified |
| Telemetry, HA | the new version runs and any guard fails; a container not running (telemetry); anything else | OUT OF STEP |
| any | any read above fails | unknown: nothing done, the record kept, looked at again next time |
| any | the rollback above fails | ROLLBACK FAILED |

OUT OF STEP and ROLLBACK FAILED keep the record, blocked, until `ack`. A
recovered component is held back for the rest of the month (Drew's call).
The notice says what was found and what was done; "nothing was touched"
only when that is true of the whole recovery ("nothing else was touched"
after HA was started).

Between runs, the hourly `kronk-upgrade-notices` unit looks for a record
left with the lock free. It raises the `/services` warning. It starts a
stopped HA only when the record is Home Assistant's and the run itself
had stopped HA (`ha_stopped`: the steps from the upgrade's or the
rollback's `docker stop` on), blocked or not; for any other record it only
warns. It sends at most one notice per record per state: interrupted, HA
started again, HA start failing, a read that failed. A start that keeps
failing is tried every hour and reported once, and once more when it
works. Its `docker start` gets 2 minutes and HA 4 more to answer (735 s
at worst with every request timing out), the status is written between
the two, and the unit's timeout is 20 minutes. The nightly "rollback waiting" notice is its own and is sent
once whether or not the hourly one came first. It does nothing else: no
deploy, no compose, no pin or git change. `GET /api/upgrades` shows any
unfinished record as a warning (a blocked one as needing `ack`). While
the record exists, `scripts/deploy_tag.sh deploy` refuses (the run's own
deploys pass with its lock token), naming the ways out: `python3
scripts/upgrades.py minor --ignore-window` (recover now; not for a blocked
record) or `python3 scripts/upgrades.py ack`. `plan`, `status` and `seed`
are not affected.

Worst case for HA down after a kill: HA stopped by the run (between its
`docker stop` and its verified start, in the upgrade, the rollback or a
recovery's rollback) is started by the next hourly firing: the timer fires
on the hour with `RandomizedDelaySec=5m`, so about 65 minutes at worst plus
HA's own start, including behind a block. A `docker start` that keeps
failing is retried each hour. A missing HA container is created only by
the monthly run (days 1 to 7; after a kill on the 7th, the 1st of next
month) or a run by hand, and only past the checks above. An HA a person
stopped while the record's step was before the run's own stop is not
started.

### What a Kronk-stack upgrade costs

Every Kronk-stack component upgrade is a full production redeploy:
`deploy_tag.sh deploy` of a new tag changes the release directory, so every
service with a bind mount (orchestrator, tool_service, voice_tracer, nginx,
litellm, searxng) is recreated. A rollback is another. Two Kronk components
in one night can mean four restarts of production. The notice says how many
times production was redeployed.

### What the household check cannot see

- A typed chat request still streaming: nginx writes its log line when the
  request ends, and no satellite is involved.
- Production chat requests spelled oddly (`/dev/../api/chat`, `//api/chat`,
  `/./api/chat`, `/%61pi/chat`, the absolute form): nginx routes them to
  production and the check does not count them. No household client
  sends these.
- Held runs beyond the ten newest of the dev pipeline: HA's
  `pipeline_debug/list` returns the last ten runs of a pipeline, so a run
  sets aside its own replay's runs by the ids in its result files, and
  another session's dev replay inside voice_tracer's correction window
  declines the night.

## The quarterly check

`systemd/kronk-upgrade-major-check.timer` fires on the 8th of January,
April, July and October at 04:30. It writes `docs/upgrades/<date>.md` (the
version table, release-note lines that mention Kronk's integration points,
the Kronk systems behind each, the lockfiles, a proposed order), commits it
when the tree is clean and on the expected branch (otherwise writes it to
`data/upgrades/reports/` and says so), then sends one notice with the
report's path. It upgrades nothing. It waits for the upgrade lock at most
`major_lock_wait_minutes` (20), under its unit's 30-minute timeout, then
gives up and says so. Majors follow
`docs/runbooks/major-upgrade.md`, one component per window. The first
report is `docs/upgrades/2026-11-18.md`.

## Notices when HA is the thing that failed

The notice goes through HA. When HA does not take it, the result is still
visible without HA: `data/upgrades/status.json` keeps the notice, the
`/services` page shows an "Upgrade cadence" card with a warning (from
`GET /api/upgrades`, production's orchestrator, read-only), and
`kronk-upgrade-notices.timer` retries the notice hourly until HA answers
(and acts on an interrupted run's record, above: the warning, one notice
per state, and the start of an HA the run had stopped).
The warning stays until `python3 scripts/upgrades.py ack`. Rollbacks, failed
rollbacks, out-of-step components, interrupted runs, pins that are not what
runs, a month that never found a quiet moment and a month that applied
nothing raise the same warning. The status file is held to one schema
(`orchestrator/upgrade_status.py`: every field's type, non-negative
counts, a depth limit), shared by the script, the API and
`deploy_tag.sh`: a file that cannot be parsed or is off the schema is one
warning, "upgrade status file unreadable", on `/services`, every command
stops on it, and `deploy_tag.sh deploy` refuses. This is the built default; Drew has not chosen it yet (alternatives
in the build report).

## By hand

- What would happen now (any time; reads only, writes and sends nothing):
  `scripts/upgrade_minor.sh --dry-run`, `scripts/upgrade_major_check.sh --dry-run`.
- A real run outside the timer: `scripts/upgrade_minor.sh --ignore-window`
  (the night window is the timer's; the house checks still apply), with
  `--ignore-month` when this month's run is done. A rerun the same day is
  safe: tags are named after the run time, and a tag that already exists is
  reused only when it points at the same commit. A rerun does not bypass a
  failed rollback or an out-of-step block: read the log, fix it, `ack`.
- Pins, what runs, what is newest: `python3 scripts/upgrades.py inventory`.
- Vet a version before bumping a pin by hand: `python3 scripts/upgrades.py
  vet <component> <version> [--from <pin>]` (reads only; "Vetting").
- The status file: `python3 scripts/upgrades.py status`. Clear the warning
  (after reading it): `python3 scripts/upgrades.py ack`. `ack` also clears
  a failed-rollback or out-of-step block and drops an interrupted run's
  record: after it, no recovery and no hourly start acts on that record,
  and what runs is yours to put right. With a record, it first prints what
  git has, what runs and (Kronk stack) production's tag for the record's
  component, and it refuses, unless given `--yes-leave-as-is`, while Home
  Assistant is stopped, absent or unreadable for HA's record, or while
  production runs the run's unverified tag (or its tag cannot be read) for
  a Kronk-stack record. With the flag it clears and says what it left.
- Do not deploy by hand while an interrupted run's record exists
  (`deploy_tag.sh deploy` refuses): recover with `scripts/upgrade_minor.sh
  --ignore-window`, or `ack` first.
- Pause: `systemctl --user stop kronk-upgrade-minor.timer` (until the next
  boot), or `disable --now` (until enabled). To keep one component still,
  set its `minor = "none"` in the rules file and commit.

## Reading a run's log

One file per run: `data/upgrades/runs/<UTC time>-minor.log` (and `-major.log`),
with the replay results beside it (`-replay-<name>.json`, a re-ask's
`-replay-<name>-reask.json`) and a failed suite's whole output
(`-suite-baseline.txt` or `-suite-<name>.txt`; a passing suite's output is
not kept). The log is outside
git on purpose: a log written into the repo would leave the tree dirty and
the next run would decline. Before the `plan:` block, one `vet <name>
<from> -> <to>: clean | HELD | NOT VETTED` line per planned version, with a
`.` line per source (the ids each side has). The `plan:` block lists every
component and what the rules decided (`UPGRADE`, `HELD`, `UNVETTED`,
`CURRENT`, `SKIP` with why, `REPORT`, `NONE`, `EXCLUDED`; lines with `.`
are notes, `>` lockfile patches). Then
either `declined: …` or one `── <name>: <from> -> <to>` block per component
ending in `verified: … kept`, `rolled back and verified`, or `ROLLBACK
FAILED`. `journalctl --user -u kronk-upgrade-minor.service` has the same lines.

### A failed suite

When `scripts/run_tests.sh` fails, in the baseline or in a component's
verify, the run keeps its whole output (exit code, stdout, stderr) in
`<run time>-suite-<baseline|name>.txt` beside the log, writes one
`suite: FAILED …` line per failing test and the summary line into the log,
and quotes up to 8 FAILED/ERROR lines (each cut to 120 characters) and
pytest's summary line in the reason. When pytest printed neither (a crash
before pytest, a timeout), the reason is the last lines of stdout and the
file to read. Stderr is never quoted: its end is pytest's warnings (M55;
on 2026-12-07 a pytest-asyncio deprecation warning was the whole reason
and the failing test was lost). The suite is not retried; a failure still
fails the verify.

The dry run prints, per component it would apply, `verify full: suite and
replay` or `verify stack: image, health, stack checks`, and whether a
baseline would be taken.

## Installing the timers

Nothing is installed by the build (installed on kronk 2026-11-18). At 03:30 the working tree must be clean
and on the expected branch, or every night declines and night 7 says so.

The branch has one source. `scripts/upgrade_rules.toml`'s `expected_branch`
is `main`; the install overrides it, without editing the repo, by one line
in `~/.config/kronk/upgrade.env` (`KRONK_UPGRADE_BRANCH=<branch>`). The
units carry no branch: a drop-in for the monthly and quarterly units reads
that file as an `EnvironmentFile`, and `scripts/upgrades.py` reads the same
file when the variable is not in its environment, so the timer, a run by
hand (`scripts/upgrade_minor.sh` or `python3 scripts/upgrades.py`) and the
dry run agree. A `KRONK_UPGRADE_BRANCH` in the environment still wins. The
name is checked with `git check-ref-format --branch` at load (so `/` works;
`HEAD`, spaces, `..` do not). Write the file without quotes.

From the repo, with `B` set to the branch production's tags are made from
(`refactor` while the sprint runs; production's tag `sprint-M21-step2` is
not on `main`):

```
cd ~/git-repos/drawsmcgraw/kronk
B=refactor
git check-ref-format --branch "$B"          # prints the name back, or refuses it
git status --porcelain                      # empty
git rev-parse --abbrev-ref HEAD             # prints the same name as $B
mkdir -p ~/.config/kronk
printf 'KRONK_UPGRADE_BRANCH=%s\n' "$B" > ~/.config/kronk/upgrade.env
cp systemd/kronk-upgrade-{minor,major-check,notices}.{service,timer} ~/.config/systemd/user/
for u in minor major-check; do
  mkdir -p ~/.config/systemd/user/kronk-upgrade-$u.service.d
  printf '[Service]\nEnvironmentFile=-%%h/.config/kronk/upgrade.env\n' \
    > ~/.config/systemd/user/kronk-upgrade-$u.service.d/branch.conf
done
systemd-analyze --user verify ~/.config/systemd/user/kronk-upgrade-*.{service,timer}
systemctl --user daemon-reload
systemctl --user show -p EnvironmentFiles kronk-upgrade-minor.service   # names upgrade.env
systemctl --user enable --now kronk-upgrade-minor.timer kronk-upgrade-major-check.timer kronk-upgrade-notices.timer
systemctl --user list-timers 'kronk-upgrade-*'
python3 scripts/upgrades.py test-notice     # one real notice, marked TEST
scripts/upgrade_minor.sh --dry-run          # reads only; its DECLINE line names no branch
```

The drop-in holds `EnvironmentFile=-%h/.config/kronk/upgrade.env` (the
`printf` writes `%%h` as `%h`): the branch itself is never written into a
unit, so systemd's `%` specifiers and quoting never touch it. The leading `-` makes the file optional
for systemd: without the file the script falls back to the rules file's branch and
declines on it, which is reported, where a unit that cannot start is not. To change the
branch later, edit the one line in `upgrade.env`; nothing else.

**After `refactor` is merged to `main`:** keep the working tree on `main`,
then `printf 'KRONK_UPGRADE_BRANCH=main\n' > ~/.config/kronk/upgrade.env`.
Until that is done every nightly run declines on the branch check. Confirm
with `scripts/upgrade_minor.sh --dry-run`: its output must not decline on
the branch.

Remove:

```
systemctl --user disable --now kronk-upgrade-minor.timer kronk-upgrade-major-check.timer kronk-upgrade-notices.timer
rm ~/.config/systemd/user/kronk-upgrade-minor.service ~/.config/systemd/user/kronk-upgrade-minor.timer \
   ~/.config/systemd/user/kronk-upgrade-major-check.service ~/.config/systemd/user/kronk-upgrade-major-check.timer \
   ~/.config/systemd/user/kronk-upgrade-notices.service ~/.config/systemd/user/kronk-upgrade-notices.timer
rm ~/.config/systemd/user/kronk-upgrade-minor.service.d/branch.conf \
   ~/.config/systemd/user/kronk-upgrade-major-check.service.d/branch.conf
rmdir ~/.config/systemd/user/kronk-upgrade-minor.service.d ~/.config/systemd/user/kronk-upgrade-major-check.service.d
rm ~/.config/kronk/upgrade.env
systemctl --user daemon-reload
```

`data/upgrades/` (status, lock, logs) is left in place on removal; it is
the record of what ran.

## Gotchas

- The run tags and deploys HEAD of the expected branch. Work committed but
  not deployed blocks the Kronk-stack components (by design); deploy it or
  wait. `inert_paths` lists what does not count.
- Docker Hub dates are last-push dates; ghcr's stand-in is the image's
  build time. A re-pushed tag looks younger, never older: it is reported as
  a moved tag and not taken.
- The telemetry and HA guard compares bind-mounted files' modification times
  with the container's start. A file touched without a change declines too;
  recreate the container by hand once, or wait for the change to be what
  runs. Grafana's dashboards are `live_binds` (Grafana polls them).
- GitHub's anonymous API allows 60 requests an hour; one monthly run uses
  about 10 (one more when SearXNG is vetted), a quarterly check about 15.
  A failed planning lookup is a skip; a failed vetting lookup is not
  vetted (not applied tonight).
- The offline corpus must not pin a version the run may move:
  `tests/test_m12_ha_files.py` checks HA's pin by shape since M18.
- Python lockfiles are report only: the corpus runs in `tests/.venv`, which
  is not built from the locks; regenerating takes whatever PyPI serves with
  fresh hashes and nobody reads the diff; voice_tracer has no dev twin. The
  report lists the patches; apply them in a window.
- The HA patch run is the one approved cause of an unannounced HA restart
  (CLAUDE.md). It still declines while anything is playing or a puck is busy. A puck
  that is offline (`unavailable`) is not busy and does not make it decline
  (2026-11-21).

## Blog hooks

- "Pin everything" was half a policy: the other half is a schedule, or the
  pins rot (`nginx` sat on a dead mainline, uv drifted across three images).
- A boring decline list is the real safety feature: not knowing whether
  music is playing counts as music playing.
- Unattended commits need a branch rule and a "nothing undeployed" rule, or
  a 3 a.m. patch bump ships someone's half-finished work.
- When HA carries the alert, HA failing needs a second channel: a status
  file and a page that does not depend on HA.
- A verify that rolls back on one flaky sentence teaches you to ignore
  rollbacks. Ask the sentence again once, and judge a dashboard by its
  health, not by the voice replay it never touches.
- A failure reason is only as good as the line it quotes: the last line of
  a test run is often a warning, not the test that failed.
- An unattended upgrader is a supply-chain door. Two of 2026's litellm
  releases were credential stealers; the patch run now asks OSV first,
  compares the target with what already runs, and treats no answer as no.
