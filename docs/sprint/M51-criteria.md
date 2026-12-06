# M51 pass criteria: /ops/exec's read-only commands write nothing on the host

Source: Drew, 2026-12-06: "anytime that we observe any system, we should
never have any side effects" (CLAUDE.md tenet 13), then the observer
audit, `docs/incidents/INVESTIGATION_2026-12-06_observer_side_effects.md`
finding 1, ruled a work item; queued with "start the queue (clear before
each item)".

Handoff line: the commands /ops/exec allows as read-only run on the
managed host without writing to it: git takes no optional locks, npm
writes no log, cache or notifier file, and pm2 is no longer allowed.

Plan doc: this file. **Tier 2** (tool_service, a production feature that
devops uses; no pipeline, routing, shim or agent loop; no stored data
moves). Small item: no design review.

## What the premise check found (coordinator, 2026-12-06)

Read only: the code, and production `/ops/exec` with commands that write
nothing (`which`, `ls`, `stat`, `ps`, `git --version`, `npm --version`,
`tail`). Dev's tool_service has no managed host registered (`unknown host
'magicmirror' — known hosts: (none configured)`), so nothing on dev
reaches the Pi.

- `tool_service/ops.py` `remote_command()` (:1590) hands ssh
  `timeout -k 2 25 bash -c '<command>'` and sets no environment. git's
  global `--no-optional-locks` is allowed (:958) but not forced. `git
  status` (:1007) and `git describe --dirty` (:1024) are allowed; a plain
  `git status` takes `.git/index.lock` and rewrites `.git/index` when the
  stat cache is stale. The audit log (`data/ops_audit.log`) holds six
  allowed `git … status` runs, all on `MMM-Sunpower-Monitor` (its index
  last written 2026-01-17, so those runs found a clean cache). The main
  repo's index was last written 2026-10-22.
- Pi versions: git 2.39.5, npm 10.9.9 (`/usr/bin/npm`), node at
  `/usr/bin/node`, coreutils `timeout`, bash.
- **pm2 is not installed.** `which pm2` finds nothing; no pm2 under
  `/usr/lib/node_modules` (corepack, npm only) or `/usr/local`. `~/.pm2`
  is left from 2025: its log ends `2026-07-11T13:19:37: PM2 log: pm2 has
  been killed by signal … Exited peacefully`. The mirror runs as a
  systemd user unit (electron processes, `journalctl --user -u
  magicmirror` in the audit log). No pm2 command in the audit log.
- npm writes in the Pi's home on every run: `~/.npm/_logs` holds one
  debug log a night at 02:00 (something on the Pi runs npm nightly; not
  Kronk), `~/.npm/_update-notifier-last-checked`, and `_cacache`.
  `npm outdated` and `npm view` (:865) also fetch from the npm registry
  and fill the cache. The audit log holds one npm run, `npm --version`,
  and no `outdated` or `view`.

## Scope

1. **One remote environment for every command.** `remote_command()`
   prefixes the line with `env` and a fixed set of variables, so the host
   sees them whatever the command is: `GIT_OPTIONAL_LOCKS=0`,
   `npm_config_logs_max=0`, `npm_config_update_notifier=false`, and any
   other variable the build's proof (criterion 3) shows is needed. The
   command string is still classified and run whole and unchanged inside
   `bash -c`; nothing the caller sends can unset or override these (they
   are set outside the classified string, and the classifier already
   refuses assignments; the build confirms with a test).
2. **pm2 leaves the allowlist.** Any `pm2 …` is refused with a reason that
   says pm2 is not on the mirror, that `pm2 list` and friends start a pm2
   daemon when none runs, and that the mirror runs under systemd
   (`systemctl --user status magicmirror`, `journalctl --user -u
   magicmirror`). `_check_pm2` and its tables go. The secret-file block
   on `dump.pm2*` stays.
3. **`npm outdated` and `npm view` leave the allowlist.** Refused with a
   reason: they contact the npm registry from the host and write npm's
   cache there. Kept: `npm ls`, `list`, `root`, `prefix`, `why`,
   `--version`/`-v`, each proven to write nothing (criterion 3). A kept
   verb that the proof shows still writes is refused too, with its reason.
4. **git subcommands proven.** Every allowed git form (`log`, `show`,
   `diff`, `status`, `rev-parse`, `describe`, `ls-files`, `shortlog`,
   `blame`, `cat-file`, `branch`, `tag`, `remote` listings) leaves `.git`
   unchanged under the remote environment (criterion 3). If `describe
   --dirty` or `--broken` still writes the index on git 2.39.5, those two
   options are refused with a reason that names `git status --porcelain`
   as the read-only way to see a dirty tree.
5. **Docs.** A new `docs/features/remote-exec.md`: what `remote_exec`
   and `/ops/exec` are, how a command is classified, the remote
   environment and why (tenet 13), what was removed and why, the audit
   log, with a "Blog hooks" section. README's devops row links it. The
   investigation doc's finding 1 gets a "Fixed by M51" line.

Out of scope: any change on the Pi (no file, package or unit there is
touched; `~/.pm2` and `~/.npm` stay as they are); the other allowlisted
programs (the audit cleared them); the nightly 02:00 npm run on the Pi
(not Kronk's); the mirror-update flow (`/magicmirror/update`, which
writes on purpose).

## Decisions (coordinator)

- The environment goes in `remote_command()`, with `env`, not in the ssh
  client's environment: ssh does not forward variables unless the Pi's
  sshd accepts them, and that would be a change on the Pi.
- pm2 is removed, not gated on a running daemon: it is not installed,
  so no detection is lost, and a gate would need a probe of its own.
- `npm outdated`/`view` are removed, not redirected to a temp cache: no
  use on record, and they reach out to the registry, which is not
  reading the host.
- The proof is run by the build in throwaway containers on kronk, not on
  the Pi: `debian:bookworm-slim` (bookworm ships git 2.39.5, the Pi's
  version) and a `node` image whose npm is 10.9.x. Both pinned by digest
  in the build report. `debian:bookworm-slim` was pulled on kronk during
  the premise check. The proof is a record in the build report, not a
  committed script and not part of the suite (tests open no sockets and
  run no docker).

## Pass criteria

1. **Tests** in `tests/test_ops_exec.py`: `remote_command()` output
   carries the environment before `timeout` and still wraps the command
   unchanged (a test that fails on today's code); `pm2 list`, `pm2 logs
   --nostream`, `npm outdated`, `npm view magicmirror version` are refused
   with their reasons; `npm ls --depth 0`, `npm root -g`, `npm --version`
   are allowed; an attempt to set or unset one of the variables inside the
   command (`GIT_OPTIONAL_LOCKS=1 git status`, `env -u …`, `unset …`) is
   refused. Cases in the existing allowed and refused tables that named
   pm2 or the removed npm verbs move to the refused table. Suite passes.
2. **Ordinary use unchanged.** Every distinct allowed command form in
   `data/ops_audit.log` (about 70 lines; read the file, do not copy its
   contents into the repo beyond the command shapes the tests need) still
   classifies as allowed, except any pm2 or removed npm verb (none
   today). The build report lists the count.
3. **Proof of no writes**, in the build report, on git 2.39.5 and npm
   10.9.x in throwaway containers, each with the exact `remote_command()`
   output run under `bash` (the host side of the ssh line):
   - git: a repository with a commit and a stale stat cache (`touch` a
     tracked file after the index was written). For each allowed git
     subcommand, at least one realistic form (the audit log's forms
     first: `status`, `log -1 --format=…`, `diff <file>`, `describe
     --dirty`): a listing of `.git` (path, size, mtime, sha256) before
     and after is identical, and no `index.lock` was ever created. Also
     the control: the same `git status` without the environment does
     rewrite the index (shows the proof can see a write).
   - npm: a HOME with no `.npm`, a directory with a `package.json` and a
     `node_modules`. For each kept verb: HOME and the project directory
     are identical before and after (listing as above), no `.npm` is
     created. The control: the same command without the environment
     writes `~/.npm/_logs`.
   Any form that writes is refused (scope 3, 4) and the proof re-run.
4. **Live, at promotion (coordinator, once, production):** `stat` of
   `/home/pi/MagicMirror/.git/index` and a listing of
   `/home/pi/.npm/_logs`; then `git --git-dir=/home/pi/MagicMirror/.git
   --work-tree=/home/pi/MagicMirror status --short` and `npm root -g`
   through production `/ops/exec`; then the same `stat` and listing:
   unchanged. `pm2 list` is refused with the new reason. The devops agent
   answers "what's the git status of the magic mirror?" on production
   chat with a real status (one try).
5. **Docs** as scope 5.

## Testing

One test agent (tier 2). Ordinary use first: the commands devops
actually sends (the audit log's forms, and two or three devops phrasings
on dev's `/message` to see what command the model writes and how the
classifier answers; dev has no host, so a 404 after classification is
expected and is not a finding). Then the criteria. Then bounded attack:
is any allowed command still able to write on the host, read from the
allowlist and the proof; no new container proofs beyond re-running the
`git status` stale-cache case once. No production `/ops/exec` (the guard
rails); the live check is criterion 4's, at promotion.

## Expected latency

None measurable: `env` adds one exec on the host per command.
