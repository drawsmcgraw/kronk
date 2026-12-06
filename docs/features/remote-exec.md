# Feature: read-only commands on managed hosts (`remote_exec`, `/ops/exec`)

**Built:** in stages: phase A of the MagicMirror plan, hardened in work
items M3 (closed option tables, path rules, remote timeout) and M48 (output
masking and cap); M51 (2026-12-06) made the allowed commands write nothing
on the host · **Plan:** `../plans/MAGICMIRROR_PLAN.md`, "General ops agent" ·
**Criteria and build reports:** `../sprint/M3-*.md`,
`../sprint/M51-criteria.md`, `../sprint/M51-build.md` · **Investigation:**
`../incidents/INVESTIGATION_2026-12-06_observer_side_effects.md`, finding 1

## What it does

The devops agent's `remote_exec` tool (`orchestrator/tools.py`) runs one
shell command on a host in the ops registry and reads the output. Today the
registry has one host, `magicmirror` (the MagicMirror Raspberry Pi). The tool
posts `{host, command}` to tool_service `POST /ops/exec`
(`tool_service/main.py`), which:

1. looks the host up in the registry (`ops/hosts.json`, or the `MM_SSH_*`
   variables for the mirror); an unknown host is a 404;
2. classifies the command with `ops.classify_readonly()`; a refusal is a 422
   whose detail is the reason, and the agent is told to pick a read-only
   alternative;
3. runs it over ssh as `ops.remote_command(command)`;
4. masks secrets in the output, caps it at 20,000 characters, and returns
   `{host, command, exit_code, output}`.

Every attempt, allowed or refused, appends one JSON line to the audit log.

The SSH key can do more than the policy allows. The classifier is the
control, not a convenience.

## How a command is classified

`tool_service/ops.py`, `classify_readonly()`. Refusal is the default.

1. Printable ASCII only, so the classifier and the shell on the host split
   the line into the same words. The string classified is the string run;
   nothing is stripped.
2. The line is lexed the way bash reads it. Anything the shell would expand,
   redirect or chain is refused (`;` `&` `<` `>` `(` `)` `$` backticks,
   braces, `#`). Allowed: a plain `|` between commands, the two words `2>&1`
   and `2>/dev/null`, and globs in the operands of programs that print names
   only.
3. Every pipe segment starts with a program on the allowlist (`_RULES`),
   named bare or by its path in a system bin directory. A `NAME=value`
   prefix is refused, and so are `env`, `printenv`, `unset` and `export`.
4. Path rules on every argument: the secrets deny list
   (`DENIED_PATH_PATTERNS`), and for programs that read file contents, no
   `..`, no device file but `/dev/null`, no `/proc` entry that re-roots a
   path. Recursive reads (`grep -r`, `git diff` outside a repository) must
   start at least three directories deep.
5. The program's own closed option table. An option not in the table is
   refused, so no option can name a file to write, follow a log, contact
   another host or change what the operands mean. git, systemctl, npm, ps,
   ip and vcgencmd have their own parsers (read-only subcommands only).

## The remote environment (M51)

Reading a host must not change it (CLAUDE.md tenet 13). Before M51 a plain
`git status` took `.git/index.lock` and rewrote `.git/index` whenever the
stat cache was stale. npm wrote a debug log, an update-notifier timestamp
and its cache directory under `~/.npm` on every run, and `npm outdated` and
`npm view` fetched from the registry into that cache.

`remote_command()` now puts `env` in front of everything:

```
env GIT_OPTIONAL_LOCKS=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.autoRefreshIndex GIT_CONFIG_VALUE_0=false npm_config_logs_max=0 npm_config_update_notifier=false npm_config_cache=/dev/null timeout -k 2 25 bash -c '<command>'
```

| Variable | What it stops |
|---|---|
| `GIT_OPTIONAL_LOCKS=0` | `git status` locking and rewriting the index. It refreshes in memory instead; its output is unchanged. |
| `GIT_CONFIG_*` = `diff.autoRefreshIndex false` | `git diff` on a work tree rewriting the index. git 2.39 (the Pi's) does that whatever `GIT_OPTIONAL_LOCKS` says. Needs git 2.31 or later. |
| `npm_config_logs_max=0` | the debug log under `~/.npm/_logs` |
| `npm_config_update_notifier=false` | the registry check for a newer npm, and `~/.npm/_update-notifier-last-checked` |
| `npm_config_cache=/dev/null` | npm 10 creating `~/.npm` on every start. Nothing can be created under `/dev/null`, by any user. No allowed npm verb reads the cache. |

The variables sit outside the classified string, so the command cannot
unset or override them: assignments, `env`, `unset`, `export`, `git -c`,
`git --config-env` and npm's `--cache`, `--logs-max` and
`--update-notifier` are all refused. They are not sent through ssh's
environment, because the Pi's sshd would have to accept them, and that
would be a change on the Pi.

The proof is in `../sprint/M51-build.md`: every allowed git and npm form,
run in throwaway containers on the Pi's versions (git 2.39.5, npm 10.9.9)
with a stale stat cache and with no `~/.npm`, leaves the listing (path,
size, mtime, sha256) unchanged and creates no `index.lock`. The same
commands without the environment do write.

### What was taken off the allowlist, and why

- **pm2**: not installed on the mirror (it runs as the systemd user unit
  `magicmirror`), and `pm2 list` and friends start a pm2 daemon when none is
  running. The refusal points at `systemctl --user status magicmirror` and
  `journalctl --user -u magicmirror`. The deny-list entry for pm2's saved
  process list (`dump.pm2*`) stays.
- **`npm outdated`, `npm view`** (and `view`'s aliases `info`, `show`, `v`):
  they contact the npm registry from the host and write npm's cache there.
  Kept: `npm ls`/`list`, `root`, `prefix`, `why`, `--version`.
- **`git describe --dirty`**: it takes the index lock and rewrites the index
  under any environment. **`--broken`** writes nothing but, with no refresh,
  answers `-dirty` for a file that was only touched. Both refusals name
  `git status --porcelain`.
- **`git diff --name-only`, `--name-status`, `--raw`, `--quiet`,
  `--exit-code`**: with the index refresh off, they report a file whose
  timestamp changed and whose content did not as modified (`--quiet` exits 1
  on a clean tree). The patch, `--stat`, `--numstat`, `--shortstat`,
  `--summary` and `--dirstat` stay right and stay allowed. `git log` and
  `git show` compare commits, never the work tree, and keep all five.

## Output masking and the cap (M48)

Output passes `ops.mask_secrets()` before anything reads it: the value of a
secret-named key (`apiKey`, `password`, `token`, …), URL userinfo, and
Google Calendar private iCal tokens become `[masked]`. Masking is best
effort; an allowed command can still reach a value in a shape the patterns
do not know. Masked output over 20,000 characters is cut at a line boundary
with a note naming narrower reads.

## The timeout

The local wait is 30 s. The host stops the command itself: coreutils
`timeout` sends TERM at 25 s and KILL 2 s later, to the whole pipeline. A
command stopped on the host returns 504 with the exit code (124 or 137).

## The audit log

`/data/ops_audit.log` in tool_service (`data/ops_audit.log` on the host),
one JSON line per attempt: `ts`, `host`, `command`, `allowed`,
`exit_code`, `out_len` (raw length), `note` (the refusal reason), and
`masked` (values masked, for a command that ran). `http_check` writes the
same lines with `command` set to `http_check GET <url>`. Writing is best
effort and never blocks the command.

At M51 the log held 129 entries (2026-07-11 to 2026-12-06): 107 allowed and
89 distinct `/ops/exec` forms, every one still allowed after M51. None used
pm2, `npm outdated` or `npm view`.

## Testing

`tests/test_ops_exec.py`: allowed and refused tables with the reason for
each refusal, the audit log's forms, the M3 bypass tables, the remote
wrapper run under a real bash (the environment reaches every program in the
pipeline and overrides the caller's), the timeout, and the route.

## Blog hooks

- "Read-only" is a claim about the command, not about the host. `git status`
  writes; `npm --version` doesn't, but `npm ls` creates a directory.
- `GIT_OPTIONAL_LOCKS=0` is documented as the fix for "background `git
  status`", and it is, for status. `git diff` on git 2.39 ignores it, and
  the fix for that changes what three output formats tell you.
- A proof that can see a write: a stale stat cache, an inotify watcher, a
  sha256 listing, and the control that shows the write without the fix.
- Removing a tool beats gating it: pm2 wasn't installed, so the allowlist
  entry could only ever start a daemon.
- An observer's side effect is a bug even when nothing broke yet: a lock on
  the mirror's index meeting an update's `git pull`.
