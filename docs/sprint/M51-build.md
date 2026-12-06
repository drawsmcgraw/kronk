# M51 build: the commands /ops/exec allows as read-only write nothing on the host

Criteria: `M51-criteria.md`. Build agent, 2026-12-06. Tier 2.

## What changed

- `tool_service/ops.py`
  - `REMOTE_ENV` and `remote_command()`: every command now runs as
    `env GIT_OPTIONAL_LOCKS=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.autoRefreshIndex GIT_CONFIG_VALUE_0=false npm_config_logs_max=0 npm_config_update_notifier=false npm_config_cache=/dev/null timeout -k 2 25 bash -c '<command>'`.
    The command is still classified and passed whole inside `bash -c`.
    Four of the seven variables are beyond the three the criteria named; the
    proof showed each one is needed (scope 1 allows that, see "Decisions
    for the coordinator" below).
  - pm2 is off the allowlist: `_check_pm2`, `_PM2_READ`, `_PM2_NAME` and
    the `_RULES` entry are gone. `pm2` sits in `_REMOVED` with the reason
    from scope 2. `dump.pm2*` stays on the deny list.
  - npm: `view` and `outdated` are off `_NPM_READ`, refused with the
    registry reason, and so are `view`'s aliases `info`, `show`, `v` (they
    were already refused; now they give the reason). `view`'s field-operand
    rule (`_NPM_FIELD`) is gone. Kept: `ls`, `list`, `root`, `prefix`,
    `why`, `--version`/`-v`.
  - git: `describe --dirty` and `--broken` refused (scope 4). `git diff
    --name-only`, `--name-status`, `--raw`, `--quiet`, `--exit-code`
    refused (consequence of `diff.autoRefreshIndex` off; see below). `git
    log` and `git show` keep all five.
  - Module docstring and the `REMOTE_ENV` comment explain each variable.
- `tests/test_ops_exec.py`: see criterion 1.
- `docs/features/remote-exec.md` (new, with Blog hooks); README's devops
  row links it; finding 1 of
  `docs/incidents/INVESTIGATION_2026-12-06_observer_side_effects.md` has
  its "Fixed by M51" line.

## Criterion 1: tests

- `remote_command()` carries the environment before `timeout` and the
  command unchanged: `test_remote_command_carries_the_exact_string` (now
  expects the `env` words first),
  `test_remote_command_sets_the_environment_before_timeout`,
  `test_m51_remote_environment_values`, and
  `test_remote_command_environment_reaches_the_command`, which runs the
  wrapped line under a real bash with `GIT_OPTIONAL_LOCKS=1` and
  `npm_config_cache=/home/pi/.npm` in the caller's environment and checks
  the command sees the M51 values. `test_ops_exec_runs_readonly` checks the
  full ssh line.
- Against the pre-M51 `ops.py` (HEAD `b7bc499`) with this build's tests:
  `73 failed, 1016 passed`. The failures include every `test_remote_command_carries_the_exact_string` case,
  the two new wrapper tests, `test_m51_remote_environment_values`,
  `test_ops_exec_runs_readonly`, `test_removed_programs_are_not_on_the_allowlist`,
  and every pm2 refusal row.
- Refused with reasons (`M51_REFUSED`): `pm2 list`, `pm2 logs --nostream`,
  `npm outdated`, `npm view magicmirror version`, and every pm2 and npm
  form an allowed table held before; `GIT_OPTIONAL_LOCKS=1 git status`,
  `GIT_CONFIG_COUNT=0 git diff`, `npm_config_cache=… npm ls`, `env -u
  GIT_OPTIONAL_LOCKS git status`, `/usr/bin/env -i git status`, `unset
  GIT_OPTIONAL_LOCKS`, `export GIT_OPTIONAL_LOCKS=1`, `git -c
  diff.autoRefreshIndex=true diff`, `git --config-env=…`, `npm ls
  --logs-max=10`, `--update-notifier`, `--cache=…`; the describe and diff
  options.
- Allowed (`M51_ALLOWED`): `npm ls --depth 0`, `npm root -g`, `npm
  --version` and the other kept npm forms the proof ran; `git status
  --porcelain`, `describe --tags`, `diff --stat`/`--numstat`; `git log
  --name-only`, `git show --raw`.
- Moved: the pm2 rows of `NEWLY_ALLOWED`, `FIX1_ALLOWED` and
  `E2E_KEEP_ALLOWED`, `npm view magicmirror version` and `npm outdated`
  are in `M51_REFUSED`. Rows of the existing refused tables that named pm2
  or `npm view`/`outdated` keep their commands (the M3 bypass table is
  pinned verbatim) and now expect the M51 reason. One M3 bypass row, `git
  diff --name-only /mnt /home/pi`, is now refused for `--name-only` before
  the path floor; the `git diff --stat /mnt /home/pi` row beside it still
  tests the floor. Four `npm view <bad operand>` rows became `npm why <bad
  operand>`, so the operand rule is still tested.
- `NEVER_ALLOWED` gains `git describe --dirty/--broken` and the five `git
  diff` options.

Suite, `./scripts/run_tests.sh`:

```
9210 passed, 3 skipped, 64 xfailed, 6 warnings in 235.07s (0:03:55)
```

## Criterion 2: ordinary use unchanged

`data/ops_audit.log` holds 129 entries (2026-07-11 to 2026-12-06), not
about 70: the M48 era and the M51 premise check added lines. 107 entries
are allowed and 22 refused. There are 90 distinct allowed commands; one is
an `http_check GET …` line (same log, not an `/ops/exec` command). **All 89
distinct `/ops/exec` forms classify as allowed under the M51 classifier; 0
are refused now.** None is a pm2, `npm outdated` or `npm view` command;
none uses `describe --dirty/--broken` or the five diff options. The pinned
`AUDIT_LOG_ALLOWED` table (62 forms) is unchanged; no new log content was
copied into the repo.

## Criterion 3: proof of no writes

### Images (pinned by digest)

- `debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e`,
  git from bookworm's apt: `1:2.39.5-0+deb12u3` (`git version 2.39.5`, the
  Pi's).
- `node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`:
  node v22.23.5, npm 10.9.9 (the Pi's `npm` is 10.9.9).
- Both: GNU coreutils `timeout` 9.1, bash 5.2.15, `inotify-tools`
  3.22.6.0-4 from apt for the watcher.

`debian:bookworm-slim` was not on kronk when the build started (the
criteria say it was pulled during the premise check); I pulled it and the
node image. Both ran as `docker run --rm -i <image> bash -s < script`: no
volumes, nothing mounted from the repo or `data/`.

### Method

A generator (below) imports the repo's `tool_service/ops.py`, classifies
each form, and writes one `run_case '<form>' '<remote_command(form)>'` line
per allowed form. A refused form is printed as `REFUSED (not run)` with its
reason. Each case runs the exact `remote_command()` output under bash as
the account's login shell would (`runuser -u <user> -- bash -c "cd ~;
<line>" < /dev/null`, stdin empty as with `ssh -n`). Before and after each
case it takes a listing of every path under the home directory and `/tmp`
(and, for npm, `/usr/local/lib/node_modules`): path, type, size, mtime (ns)
and the sha256 of every file. An `inotifywait -m -r` watcher on the same
trees records every create, modify, move, delete and attrib event. A case
passes when the listings are identical and the watcher saw nothing, so an
`index.lock` that was created and removed again is caught too. For npm's
first pass it also requires that `~/.npm` does not exist afterwards.

- git: user `pi`; repository `/home/pi/repo` with two commits, an annotated
  tag and a remote URL. Before **every** case the harness touches two
  tracked files (contents unchanged), so each case meets a stale stat cache.
- npm: user `node`, `HOME=/home/node` with a `package.json`,
  `package-lock.json` and `node_modules` (a real `npm install` of a local
  tarball), then `~/.npm` removed. Pass 1 runs with no `~/.npm`; pass 2
  after seeding one like the Pi's (`_logs`, `_cacache`,
  `_update-notifier-last-checked`, 7 files).
- Controls: the same line with the `env …` prefix removed (and, for `git
  diff --stat`, once with `GIT_OPTIONAL_LOCKS=0` alone).

### git, final code: 35 unchanged, 0 wrote; 8 forms refused

```
== versions
git version 2.39.5
git	1:2.39.5-0+deb12u3
inotify-tools	3.22.6.0-4
timeout (GNU coreutils) 9.1
GNU bash, version 5.2.15(1)-release (x86_64-pc-linux-gnu)
== repo: 2 commits, tag v1.0
== cases (remote_command() output run under bash, as user pi, cwd /home/pi)
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo status
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo status --short
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo log -3 --format=%h_%ci_%s
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff -- /home/pi/repo/a.txt
UNCHANGED rc=128  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff a.txt
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git ls-files sub
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git ls-files | grep -i b | head -8
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git branch -r
UNCHANGED rc=0  git --git-dir=/home/pi/repo/.git remote -v
UNCHANGED rc=0  git --version
UNCHANGED rc=0  git -C /home/pi/repo status -sb
UNCHANGED rc=0  git -C /home/pi/repo status --porcelain
UNCHANGED rc=0  git -C /home/pi/repo log --oneline -5
UNCHANGED rc=0  git -C /home/pi/repo show --stat HEAD
UNCHANGED rc=0  git -C /home/pi/repo diff
UNCHANGED rc=0  git -C /home/pi/repo diff HEAD~1 HEAD
UNCHANGED rc=0  git -C /home/pi/repo diff --cached
REFUSED   (not run)  git -C /home/pi/repo diff --name-only  -- git diff: --name-only reports a file whose timestamp changed and whose content did not as modified (the index is never refreshed on a managed host); use 'git status --porcelain' for the changed files, or 'git diff --stat'
REFUSED   (not run)  git -C /home/pi/repo diff --name-status  -- git diff: --name-status reports a file whose timestamp changed and whose content did not as modified (the index is never refreshed on a managed host); use 'git status --porcelain' for the changed files, or 'git diff --stat'
REFUSED   (not run)  git -C /home/pi/repo diff --raw  -- git diff: --raw reports a file whose timestamp changed and whose content did not as modified (the index is never refreshed on a managed host); use 'git status --porcelain' for the changed files, or 'git diff --stat'
REFUSED   (not run)  git -C /home/pi/repo diff --quiet  -- git diff: --quiet reports a file whose timestamp changed and whose content did not as modified (the index is never refreshed on a managed host); use 'git status --porcelain' for the changed files, or 'git diff --stat'
REFUSED   (not run)  git -C /home/pi/repo diff --exit-code  -- git diff: --exit-code reports a file whose timestamp changed and whose content did not as modified (the index is never refreshed on a managed host); use 'git status --porcelain' for the changed files, or 'git diff --stat'
UNCHANGED rc=0  git -C /home/pi/repo diff --numstat
UNCHANGED rc=0  git -C /home/pi/repo diff HEAD
UNCHANGED rc=0  git -C /home/pi/repo diff HEAD --stat
UNCHANGED rc=0  git -C /home/pi/repo rev-parse --short HEAD
UNCHANGED rc=0  git -C /home/pi/repo rev-parse --show-toplevel
UNCHANGED rc=0  git -C /home/pi/repo describe --tags
UNCHANGED rc=0  git -C /home/pi/repo describe --always
REFUSED   (not run)  git -C /home/pi/repo describe --dirty  -- git describe: --dirty locks and rewrites .git/index to check the work tree; use 'git status --porcelain' to see whether the tree is dirty
REFUSED   (not run)  git -C /home/pi/repo describe --broken  -- git describe: --broken answers -dirty for a file whose timestamp changed and whose content did not (the index is never refreshed on a managed host); use 'git status --porcelain' to see whether the tree is dirty
REFUSED   (not run)  git -C /home/pi/repo describe --tags --dirty=-mod  -- git describe: --dirty locks and rewrites .git/index to check the work tree; use 'git status --porcelain' to see whether the tree is dirty
UNCHANGED rc=0  git -C /home/pi/repo ls-files
UNCHANGED rc=0  git -C /home/pi/repo shortlog -sn HEAD
UNCHANGED rc=0  git -C /home/pi/repo blame -L 1,2 a.txt
UNCHANGED rc=0  git -C /home/pi/repo cat-file -p HEAD
UNCHANGED rc=0  git -C /home/pi/repo branch -a -vv
UNCHANGED rc=0  git -C /home/pi/repo branch --show-current
UNCHANGED rc=0  git -C /home/pi/repo tag -l
UNCHANGED rc=0  git -C /home/pi/repo tag -n5
UNCHANGED rc=0  git -C /home/pi/repo remote show -n origin
UNCHANGED rc=0  git -C /home/pi/repo remote get-url origin
== control: timeout -k 2 25 bash -c 'git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo status'
CONTROL WROTE rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo status
    6c6
    < /home/pi/repo/.git directory 1796567678.759556665 -
    ---
    > /home/pi/repo/.git directory 1796567762.570129269 -
    26c26
    < /home/pi/repo/.git/index 237 1796567678.759312885 d33319b2bfa5e65b67167edb5bcf5d5554e6f241350421940b4a543733458f92
    ---
    > /home/pi/repo/.git/index 237 1796567762.568744490 b19c26a355021e64b1d0d9d3e7178aef7bb4fc7228c92f46ae20caf69c0b3f41
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
== control: timeout -k 2 25 bash -c 'git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat'
CONTROL WROTE rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat
    6c6
    < /home/pi/repo/.git directory 1796567762.570129269 -
    ---
    > /home/pi/repo/.git directory 1796567764.871749824 -
    26c26
    < /home/pi/repo/.git/index 237 1796567762.568744490 b19c26a355021e64b1d0d9d3e7178aef7bb4fc7228c92f46ae20caf69c0b3f41
    ---
    > /home/pi/repo/.git/index 237 1796567764.870735553 4af30fa8de4b32f9fa691e7f1fdd93ad98c80ef6ef314c3b1658b69f589b0b76
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
== control: env GIT_OPTIONAL_LOCKS=0 timeout -k 2 25 bash -c 'git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat'
CONTROL WROTE rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat
    6c6
    < /home/pi/repo/.git directory 1796567764.871749824 -
    ---
    > /home/pi/repo/.git directory 1796567767.180726585 -
    26c26
    < /home/pi/repo/.git/index 237 1796567764.870735553 4af30fa8de4b32f9fa691e7f1fdd93ad98c80ef6ef314c3b1658b69f589b0b76
    ---
    > /home/pi/repo/.git/index 237 1796567767.179726588 0c49b6d185185c276fc2eef1dd1ef7d9f8c9e474a70679cdf6ca6f5e5b635797
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
== control: timeout -k 2 25 bash -c 'git -C /home/pi/repo describe --dirty'
CONTROL WROTE rc=0  git -C /home/pi/repo describe --dirty
    6c6
    < /home/pi/repo/.git directory 1796567767.180726585 -
    ---
    > /home/pi/repo/.git directory 1796567769.489758848 -
    26c26
    < /home/pi/repo/.git/index 237 1796567767.179726588 0c49b6d185185c276fc2eef1dd1ef7d9f8c9e474a70679cdf6ca6f5e5b635797
    ---
    > /home/pi/repo/.git/index 237 1796567769.488717623 1bfc2b1f5275fd71dddaa4d638823d721438c9d77b7f36107340af318a146695
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
== control: timeout -k 2 25 bash -c 'git -C /home/pi/repo describe --broken'
CONTROL SAW NO WRITE rc=0  git -C /home/pi/repo describe --broken
== 35 unchanged, 0 wrote
```

`diff a.txt` exits 128 (cwd `/home/pi` is outside the work tree, so git
takes `a.txt` as outside the repository). That is the audit log's form; it
behaves the same on the Pi, and wrote nothing.

### git describe --dirty writes under the M51 environment

From run 2 (environment with the git variables, before the describe
refusal):

```
WROTE     rc=0  git -C /home/pi/repo describe --dirty
    6c6
    < /home/pi/repo/.git directory 1796567317.846732474 -
    ---
    > /home/pi/repo/.git directory 1796567374.953314001 -
    26c26
    < /home/pi/repo/.git/index 237 1796567317.846461589 584d674d8f514ba1f6383f826cd39a3513b7241e4db8d1846a7919e52c2bd769
    ---
    > /home/pi/repo/.git/index 237 1796567374.952242128 7cb0c915e4d9ec678b49f5d4dd5228d303724e3270241d459be629e2b48dd332
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
```

So `--dirty` is refused (scope 4). `--broken` wrote nothing, with or
without the environment (control above). It runs only `git diff-index
--quiet HEAD --` (GIT_TRACE), with no refresh, so on a touched-only tree it
answers dirty:

```
touched only:  broken(env)=v1-dirty  status(env)=''
touched only:  broken(noenv)=v1-dirty
14:30:25.589587 run-command.c:655       trace: run_command: git diff-index --quiet HEAD --
real change:   broken(env)=v1-dirty
```

Scope 4 says if either option writes, "those two options" are refused, so
both are; the `--broken` reason names the false `-dirty`.

### git diff writes under GIT_OPTIONAL_LOCKS=0 alone

Run 1 (environment = the criteria's three variables), first diff case:

```
WROTE     rc=0  git --git-dir=/home/pi/repo/.git --work-tree=/home/pi/repo diff --stat
    < /home/pi/repo/.git/index 237 1796567164.816049714 6dfbf577…
    > /home/pi/repo/.git/index 237 1796567169.127033146 b237bfac…
    event: /home/pi/repo/.git/index.lock CREATE
    event: /home/pi/repo/.git/index.lock MODIFY
    event: /home/pi/repo/.git/index.lock MOVED_FROM
    event: /home/pi/repo/.git/index MOVED_TO
```

git 2.39's `cmd_diff` calls `refresh_index_quietly()` when a stat-dirty
file had identical contents, and that takes the index lock whatever
`GIT_OPTIONAL_LOCKS` says. Setting `diff.autoRefreshIndex=false`
(`GIT_CONFIG_COUNT/KEY_0/VALUE_0`, git 2.31+) stops it; the final control
with `GIT_OPTIONAL_LOCKS=0` alone still writes, and the full environment
does not.

(Run 1 also had a harness fault: it did not re-stale the cache between
cases, so after the diff wrote, later cases met a fresh cache. Run 2 and
the final run re-stale before every case. Two "WROTE" lines in run 2 were
the harness's own `touch` event arriving late, with identical listings; the
final run waits 0.5 s after the touch.)

What the refresh being off does to diff's output, one file touched and
nothing changed, `git diff <format>` (each on a fresh copy of the repo):

```
=== default (a.txt touched, content unchanged; nothing really changed)
diff (patch)       rc=0 WROTE   |
diff --stat        rc=0 WROTE   |
diff --name-only   rc=0 WROTE   |
diff --quiet       rc=0 WROTE   |
  (every format: rc=0, WROTE, empty output)
=== noautorefresh (a.txt touched, content unchanged; nothing really changed)
diff (patch)       rc=0 nowrite |
diff --stat        rc=0 nowrite |
diff --shortstat   rc=0 nowrite |
diff --numstat     rc=0 nowrite |
diff --name-only   rc=0 nowrite a.txt|c.txt|
diff --name-status rc=0 nowrite M	a.txt|M	c.txt|
diff --raw         rc=0 nowrite :100644 100644 5626abf 0000000 M	a.txt|:100644 100644 587be6b 0000000 M	c.txt|
diff --summary     rc=0 nowrite |
diff --compact-summary rc=0 nowrite |
diff --dirstat     rc=0 nowrite |
diff --patch-with-stat rc=0 nowrite |
diff --quiet       rc=1 nowrite |
diff --exit-code   rc=1 nowrite |
diff --check       rc=0 nowrite |
diff -U0           rc=0 nowrite |
--- git diff HEAD --name-only: a.txt c.txt   (also phantom)
--- git status --short: (empty, right)
```

(`c.txt` shows too: `cp -a` kept its mtime inside the index's second, a
racily clean entry; the same thing happens on real hosts.) So the five
phantom-reporting options are refused on `git diff`, with a reason that
names `git status --porcelain` and `git diff --stat`.

### npm, final code: 28 unchanged, 0 wrote

```
== versions
node v22.23.5, npm 10.9.9
inotify-tools	3.22.6.0-4
timeout (GNU coreutils) 9.1
GNU bash, version 5.2.15(1)-release (x86_64-pc-linux-gnu)
== HOME as user node: /home/node
== HOME contents: .bash_logout .bashrc .profile node_modules package-lock.json package.json 
== node_modules: .package-lock.json left-pad 
== cases (remote_command() output run under bash, as user node, cwd HOME)
UNCHANGED rc=0  npm --version   -> 10.9.9
UNCHANGED rc=0  npm -v   -> 10.9.9
UNCHANGED rc=0  npm ls   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --depth 0   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --depth=0   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --all   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --json   -> {
UNCHANGED rc=0  npm list -g --depth=0   -> /usr/local/lib
UNCHANGED rc=0  npm ls -g   -> /usr/local/lib
UNCHANGED rc=0  npm root   -> /home/node/node_modules
UNCHANGED rc=0  npm root -g   -> /usr/local/lib/node_modules
UNCHANGED rc=0  npm prefix   -> /home/node
UNCHANGED rc=0  npm prefix -g   -> /usr/local
UNCHANGED rc=0  npm why left-pad   -> left-pad@1.3.0
== control: timeout -k 2 25 bash -c 'npm ls'
CONTROL WROTE rc=0  npm ls
    1c1
    < /home/node d 4096 1796567677.6460741420
    ---
    > /home/node d 4096 1796567688.3360326480
    3a4,7
    > /home/node/.npm d 4096 1796567688.3500325930
    > /home/node/.npm/_logs d 4096 1796567688.3383067500
    > /home/node/.npm/_logs/2026-12-06T14_34_48_324Z-debug-0.log f 723 1796567688.4410322400
    > /home/node/.npm/_update-notifier-last-checked f 0 1796567688.3500325930
    3929a3934
    4483a4489
    event: /home/node/.npm CREATE,ISDIR
    event: /home/node/.npm/_logs CREATE,ISDIR
    event: /home/node/.npm/_logs/2026-12-06T14_34_48_324Z-debug-0.log CREATE
    event: /home/node/.npm/_logs/2026-12-06T14_34_48_324Z-debug-0.log MODIFY
    event: /home/node/.npm/_update-notifier-last-checked CREATE
== control: timeout -k 2 25 bash -c 'npm --version'
CONTROL SAW NO WRITE rc=0  npm --version
== pass 2: HOME with a populated ~/.npm: _cacache _logs _update-notifier-last-checked 
   files under ~/.npm: 7
UNCHANGED rc=0  npm --version   -> 10.9.9
UNCHANGED rc=0  npm -v   -> 10.9.9
UNCHANGED rc=0  npm ls   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --depth 0   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --depth=0   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --all   -> proof@1.0.0 /home/node
UNCHANGED rc=0  npm ls --json   -> {
UNCHANGED rc=0  npm list -g --depth=0   -> /usr/local/lib
UNCHANGED rc=0  npm ls -g   -> /usr/local/lib
UNCHANGED rc=0  npm root   -> /home/node/node_modules
UNCHANGED rc=0  npm root -g   -> /usr/local/lib/node_modules
UNCHANGED rc=0  npm prefix   -> /home/node
UNCHANGED rc=0  npm prefix -g   -> /usr/local
UNCHANGED rc=0  npm why left-pad   -> left-pad@1.3.0
== 28 unchanged, 0 wrote
```

Run 1 (the criteria's two npm variables only) showed every verb but
`--version` creating `~/.npm` (empty) when it was missing:

```
WROTE     rc=0  npm ls
    > /home/node/.npm d 4096 1796567464.2998987500
    event: /home/node/.npm CREATE,ISDIR
```

npm 10 creates its cache directory on every start. `npm_config_cache=/dev/null`
stops it; nothing can be created under `/dev/null` by any user, and no kept
verb reads the cache (outputs above are the normal ones). On the Pi `~/.npm`
exists already, so there the criteria's two variables would have been
enough; the third makes the proof's no-`.npm` case pass and keeps npm off
the cache whatever the host has.

### The proof's scripts

Not committed (criteria decision); recorded here. `gen.py` (run from the
repo root with `tests/.venv/bin/python gen.py git|npm > proof.sh`), then
`docker run --rm -i debian:bookworm-slim bash -s < git_proof.sh` and
`docker run --rm -i node:22-bookworm-slim bash -s < npm_proof.sh`.

<details><summary>gen.py</summary>

```python
"""Build the in-container proof scripts for M51 from the repo's classifier and
remote_command(). Run from the repo root with tests/.venv/bin/python.

Usage: gen.py git|npm > script.sh"""
import shlex
import sys

sys.path.insert(0, ".")
import tool_service.ops as ops  # noqa: E402

R = "/home/pi/repo"
G = f"git --git-dir={R}/.git --work-tree={R}"
GIT_FORMS = [
    # the audit log's forms first
    f"{G} status",
    f"{G} status --short",
    f"{G} log -3 --format=%h_%ci_%s",
    f"{G} diff --stat",
    f"{G} diff -- {R}/a.txt",
    f"{G} diff a.txt",
    f"git --git-dir={R}/.git ls-files sub",
    f"git --git-dir={R}/.git ls-files | grep -i b | head -8",
    f"git --git-dir={R}/.git branch -r",
    f"git --git-dir={R}/.git remote -v",
    "git --version",
    # every other allowed subcommand
    f"git -C {R} status -sb",
    f"git -C {R} status --porcelain",
    f"git -C {R} log --oneline -5",
    f"git -C {R} show --stat HEAD",
    f"git -C {R} diff",
    f"git -C {R} diff HEAD~1 HEAD",
    f"git -C {R} diff --cached",
    f"git -C {R} diff --name-only",
    f"git -C {R} diff --name-status",
    f"git -C {R} diff --raw",
    f"git -C {R} diff --quiet",
    f"git -C {R} diff --exit-code",
    f"git -C {R} diff --numstat",
    f"git -C {R} diff HEAD",
    f"git -C {R} diff HEAD --stat",
    f"git -C {R} rev-parse --short HEAD",
    f"git -C {R} rev-parse --show-toplevel",
    f"git -C {R} describe --tags",
    f"git -C {R} describe --always",
    f"git -C {R} describe --dirty",
    f"git -C {R} describe --broken",
    f"git -C {R} describe --tags --dirty=-mod",
    f"git -C {R} ls-files",
    f"git -C {R} shortlog -sn HEAD",
    f"git -C {R} blame -L 1,2 a.txt",
    f"git -C {R} cat-file -p HEAD",
    f"git -C {R} branch -a -vv",
    f"git -C {R} branch --show-current",
    f"git -C {R} tag -l",
    f"git -C {R} tag -n5",
    f"git -C {R} remote show -n origin",
    f"git -C {R} remote get-url origin",
]
NPM_FORMS = [
    "npm --version",
    "npm -v",
    "npm ls",
    "npm ls --depth 0",
    "npm ls --depth=0",
    "npm ls --all",
    "npm ls --json",
    "npm list -g --depth=0",
    "npm ls -g",
    "npm root",
    "npm root -g",
    "npm prefix",
    "npm prefix -g",
    "npm why left-pad",
]


def emit(forms, control):
    out = []
    for f in forms:
        ok, why = ops.classify_readonly(f)
        if not ok:
            out.append(f"echo {shlex.quote(f'REFUSED   (not run)  {f}  -- {why}')}")
            continue
        out.append(f"run_case {shlex.quote(f)} {shlex.quote(ops.remote_command(f))}")
    for f, prefix in control:
        bare = ops.remote_command(f).split(" timeout ", 1)[1]
        out.append(f"run_control {shlex.quote(f)} {shlex.quote(prefix + 'timeout ' + bare)}")
    return "\n".join(out)


which = sys.argv[1]
body = open(f"<scratch>/{which}_head.sh").read()
if which == "git":
    print(body + emit(GIT_FORMS, [(f"{G} status", ""), (f"{G} diff --stat", ""), (f"{G} diff --stat", "env GIT_OPTIONAL_LOCKS=0 "), (f"git -C {R} describe --dirty", ""), (f"git -C {R} describe --broken", "")]) + "\nfinish\n")
else:
    print(body + emit(NPM_FORMS, [("npm ls", ""), ("npm --version", "")])
          + "\nseed_npm\n" + emit(NPM_FORMS, []) + "\nfinish\n")
```
</details>

<details><summary>git_head.sh</summary>

```bash
#!/bin/bash
# M51 proof, git half. Runs inside a throwaway debian:bookworm-slim.
set -u
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null 2>&1
apt-get install -y -qq --no-install-recommends git inotify-tools >/dev/null 2>&1
echo "== versions"
git --version
dpkg-query -W git inotify-tools
timeout --version | head -1
bash --version | head -1

useradd -m -s /bin/bash pi
R=/home/pi/repo
runuser -u pi -- bash -c "
set -e
mkdir -p $R/sub && cd $R
git init -q -b main
git config user.name proof && git config user.email proof@example.invalid
printf 'one\ntwo\n' > a.txt; printf 'b\n' > sub/b.txt
git add -A && git commit -qm first
git tag -a v1.0 -m v1.0
printf 'three\n' >> a.txt
git commit -qam second
git remote add origin https://example.invalid/repo.git
git status >/dev/null      # index written with a fresh stat cache
"
sleep 1.2
runuser -u pi -- touch $R/a.txt $R/sub/b.txt    # stale stat cache: contents unchanged
echo "== repo: $(runuser -u pi -- git -C $R log --oneline | wc -l) commits, tag $(runuser -u pi -- git -C $R tag)"

# Listing: path, size, mtime (ns), sha256. /home/pi (repo, work tree, .git)
# and /tmp.
snap() {
  find /home/pi /tmp -xdev \( -type f -o -type d -o -type l \) -print0 | sort -z |
  while IFS= read -r -d '' p; do
    if [ -f "$p" ] && [ ! -L "$p" ]; then
      printf '%s %s %s %s\n' "$p" "$(stat -c %s "$p")" "$(stat -c %.9Y "$p")" "$(sha256sum < "$p" | cut -c1-64)"
    else
      printf '%s %s %s -\n' "$p" "$(stat -c %F "$p")" "$(stat -c %.9Y "$p")"
    fi
  done
}

EV=/run/m51-events.log
: > $EV
inotifywait -q -m -r -e create,modify,moved_to,moved_from,delete,attrib \
  --format '%w%f %e' /home/pi /tmp >> $EV 2>/dev/null &
WATCH=$!
sleep 1

PASS=0; FAIL=0
# Before every case: a stale stat cache. The files' mtime moves past what the
# index recorded; their contents stay the same.
restale() { sleep 1.1; runuser -u pi -- touch $R/a.txt $R/sub/b.txt; sleep 0.5; }
run_case() {   # $1 the classified command, $2 remote_command() output
  local before after ev
  restale
  : > $EV
  before=$(snap)
  out=$(cd /home/pi && runuser -u pi -- bash -c "cd /home/pi; $2" < /dev/null 2>&1); rc=$?
  sleep 0.4
  after=$(snap)
  ev=$(grep -v '^/tmp/m51' $EV)
  if [ "$before" == "$after" ] && [ -z "$ev" ]; then
    PASS=$((PASS+1)); echo "UNCHANGED rc=$rc  $1"
  else
    FAIL=$((FAIL+1)); echo "WROTE     rc=$rc  $1"
    diff <(echo "$before") <(echo "$after") | sed 's/^/    /'
    echo "$ev" | sed 's/^/    event: /'
  fi
}
run_control() {   # the same command without the environment
  local before after ev
  restale
  : > $EV
  before=$(snap)
  out=$(runuser -u pi -- bash -c "cd /home/pi; $2" < /dev/null 2>&1); rc=$?
  sleep 0.4
  after=$(snap)
  ev=$(cat $EV)
  echo "== control: $2"
  if [ "$before" == "$after" ] && [ -z "$ev" ]; then
    echo "CONTROL SAW NO WRITE rc=$rc  $1"
  else
    echo "CONTROL WROTE rc=$rc  $1"
    diff <(echo "$before") <(echo "$after") | sed 's/^/    /'
    echo "$ev" | sed 's/^/    event: /'
  fi
}
finish() {
  kill $WATCH 2>/dev/null
  echo "== $PASS unchanged, $FAIL wrote"
}
echo "== cases (remote_command() output run under bash, as user pi, cwd /home/pi)"
```
</details>

<details><summary>npm_head.sh</summary>

```bash
#!/bin/bash
# M51 proof, npm half. Runs inside a throwaway node:22-bookworm-slim.
set -u
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null 2>&1
apt-get install -y -qq --no-install-recommends inotify-tools >/dev/null 2>&1
echo "== versions"
echo "node $(node --version), npm $(npm --version)"
dpkg-query -W inotify-tools
timeout --version | head -1
bash --version | head -1

H=/home/node
# A HOME that is a project: package.json, package-lock.json and node_modules
# from a real install of a local package, then ~/.npm removed.
runuser -u node -- bash -c "
set -e
mkdir -p /tmp/lp && cd /tmp/lp
printf '{\"name\":\"left-pad\",\"version\":\"1.3.0\",\"main\":\"index.js\"}\n' > package.json
echo 'module.exports=()=>1' > index.js
npm pack -q >/dev/null 2>&1
cd $H
printf '{\"name\":\"proof\",\"version\":\"1.0.0\",\"private\":true}\n' > package.json
npm install -q --no-audit --no-fund /tmp/lp/left-pad-1.3.0.tgz >/dev/null 2>&1
"
rm -rf /tmp/lp $H/.npm
echo "== HOME as user node: $(runuser -u node -- bash -c 'echo $HOME')"
echo "== HOME contents: $(ls -A $H | tr '\n' ' ')"
echo "== node_modules: $(ls -A $H/node_modules | tr '\n' ' ')"

# Listing: path, type, size, mtime; then sha256 of every file. HOME, /tmp
# and the global node_modules.
snap() {
  { find $H /tmp /usr/local/lib/node_modules -xdev -printf '%p %y %s %T@\n'
    find $H /tmp /usr/local/lib/node_modules -xdev -type f -exec sha256sum {} +
  } | sort
}

EV=/run/m51-events.log
: > $EV
inotifywait -q -m -r -e create,modify,moved_to,moved_from,delete,attrib \
  --format '%w%f %e' $H /tmp /usr/local/lib/node_modules >> $EV 2>/dev/null &
WATCH=$!
sleep 1

PASS=0; FAIL=0
run_case() {   # $1 the classified command, $2 remote_command() output
  local before after ev
  : > $EV
  before=$(snap)
  out=$(runuser -u node -- bash -c "cd $H; $2" < /dev/null 2>&1); rc=$?
  sleep 0.4
  after=$(snap)
  ev=$(cat $EV)
  if [ "$before" == "$after" ] && [ -z "$ev" ] && { [ -n "${PHASE2:-}" ] || [ ! -e $H/.npm ]; }; then
    PASS=$((PASS+1)); echo "UNCHANGED rc=$rc  $1   -> $(echo "$out" | head -1 | cut -c1-60)"
  else
    FAIL=$((FAIL+1)); echo "WROTE     rc=$rc  $1"
    diff <(echo "$before") <(echo "$after") | sed 's/^/    /'
    echo "$ev" | sed 's/^/    event: /'
  fi
}
run_control() {   # the same command without the environment
  local before after ev
  rm -rf $H/.npm
  : > $EV
  before=$(snap)
  out=$(runuser -u node -- bash -c "cd $H; $2" < /dev/null 2>&1); rc=$?
  sleep 0.4
  after=$(snap)
  ev=$(cat $EV)
  echo "== control: $2"
  if [ "$before" == "$after" ] && [ -z "$ev" ]; then
    echo "CONTROL SAW NO WRITE rc=$rc  $1"
  else
    echo "CONTROL WROTE rc=$rc  $1"
    diff <(echo "$before") <(echo "$after") | grep -v ' [0-9a-f]\{64\}  ' | sed 's/^/    /'
    echo "$ev" | sort -u | sed 's/^/    event: /'
  fi
  rm -rf $H/.npm
}
seed_npm() {   # a ~/.npm like the Pi's: _logs, _cacache, the notifier file
  runuser -u node -- bash -c "
    cd $H && npm ls >/dev/null 2>&1
    mkdir -p /tmp/lp2 && cd /tmp/lp2
    printf '{\"name\":\"x\",\"version\":\"1.0.0\"}\n' > package.json
    npm pack -q >/dev/null 2>&1 && npm cache add /tmp/lp2/x-1.0.0.tgz >/dev/null 2>&1"
  rm -rf /tmp/lp2
  echo "== pass 2: HOME with a populated ~/.npm: $(cd $H/.npm && ls -A | tr '\n' ' ')"
  echo "   files under ~/.npm: $(find $H/.npm -type f | wc -l)"
  PHASE2=1
}
finish() {
  kill $WATCH 2>/dev/null
  echo "== $PASS unchanged, $FAIL wrote"
}
echo "== cases (remote_command() output run under bash, as user node, cwd HOME)"
```
</details>

## Decisions for the coordinator (taken under the criteria; overrule here)

1. **Four variables beyond the criteria's three** (scope 1: "any other
   variable the build's proof shows is needed"): the three `GIT_CONFIG_*`
   for `diff.autoRefreshIndex`, and `npm_config_cache=/dev/null`. Proof
   above.
2. **Five `git diff` options refused**: `--name-only`, `--name-status`,
   `--raw`, `--quiet`, `--exit-code`. Not in the criteria's scope list.
   They write nothing under the environment, but with the refresh off they
   report touched-but-unchanged files as modified, and a devops answer
   built on that would be false. The audit log has none of them on `git
   diff`. The alternative is to leave them allowed and accept wrong answers
   on a stale cache. Leaving the refresh on and refusing work-tree diffs
   would remove the audit log's most-used git forms.
3. **`describe --broken` refused though it writes nothing**: the criteria's
   "those two options" wording, and its answer is false on a stale cache.

## Could not settle / notes

- `GIT_CONFIG_COUNT` needs git 2.31+. On an older git (a future managed
  host) it is silently ignored and a work-tree `git diff` would write the
  index again. The Pi has 2.39.5. Not guarded in code.
- `GIT_CONFIG_COUNT=1` replaces any `GIT_CONFIG_COUNT` the host's own
  login environment might set. Nothing on record sets one on the Pi.
- Proven on git 2.39.5 and npm 10.9.9 in containers, not on the Pi
  (criterion 4's live check is the coordinator's, at promotion). The Pi's
  stat-cache state on any day is unknown; the proof forces the worst case.
- In passing: `docker-compose.yml:117` says the mirror update "restarts
  pm2"; `magicmirror/mm-update.sh:10` says the mirror is not pm2. A stale
  comment on the mirror-update flow (out of scope); not changed.
- Dev was not rebuilt: dev's tool_service has no host registered, and
  `/ops/exec` answers 404 for the host before it classifies, so dev's
  endpoint cannot show classification. The route tests cover it.
