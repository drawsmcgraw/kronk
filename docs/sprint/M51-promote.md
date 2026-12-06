# M51 promotion: /ops/exec's read-only commands write nothing on the host

Tag `item-M51` (tree at `028b44a`), deployed 2026-12-06 with
`scripts/deploy_tag.sh deploy item-M51`. Coordinator's checks.

## Before the tag

- Suite on the tree tagged: `9210 passed, 3 skipped, 64 xfailed, 6 warnings
  in 235.57s (0:03:55)`.
- The first suite run, before `028b44a`, failed one test:
  `tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict`
  (`assert ['M51-e2e.md'] == []`). The test brief did not name the anchored
  verdict form `scripts/work_export.py` reads; the coordinator added
  `**Verdict: ITEM PASSES.**` to `M51-e2e.md`, marked as its own line, the
  verdict unchanged.
- `deploy_tag.sh plan item-M51`: production live config valid against the
  tag's schema (the standing `config/prompts/music.md` missing warning);
  the shipped-defaults diff (`music.yaml` `poll_s`, `candidate_min_score`;
  `tuning.yaml` `max_rounds.music`) is information and predates M51.
  Recreates the six Kronk containers; HA and MA untouched.

## Live (criterion 4), production, once

Through production `/ops/exec` on host `magicmirror`:

1. Before: `stat -c %y_%s_%n /home/pi/MagicMirror/.git/index` gave
   `2026-10-22 12:34:07.630564563 -0400_49909_…/.git/index`, and
   `ls -la --time-style=full-iso /home/pi/.npm /home/pi/.npm/_logs`
   (eleven nightly logs, newest `2026-12-06T07_00_24_370Z-debug-0.log`).
2. After the deploy: `docker exec kronk-tool_service-1` shows
   `ops.remote_command('git status')` as
   `env GIT_OPTIONAL_LOCKS=0 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.autoRefreshIndex GIT_CONFIG_VALUE_0=false npm_config_logs_max=0 npm_config_update_notifier=false npm_config_cache=/dev/null timeout -k 2 25 bash -c 'git status'`.
3. `git --git-dir=/home/pi/MagicMirror/.git --work-tree=/home/pi/MagicMirror status --short`: exit 0, empty (clean tree).
   `npm root -g`: exit 0, `/usr/lib/node_modules`.
4. `pm2 list`: refused, `'pm2' is not on the read-only allowlist: pm2 is
   not on the mirror, and 'pm2 list' and friends start a pm2 daemon when
   none runs; the mirror runs under systemd: 'systemctl --user status
   magicmirror', 'journalctl --user -u magicmirror'`.
5. The same `stat` and listing after: identical to step 1 (`diff` empty).
   No new npm log, no change to the index.
6. Devops on production chat (`/v1/chat/completions`), "what is the git
   status of the magic mirror?", one try: **"The magic mirror is not a git
   repository."** Wrong. The audit log shows the model sent a bare `git
   status` (exit 128; it runs in `/home/pi`, not a repository) and answered
   from the error. Not caused by M51: the command and its result are the
   same before and after (the test agent saw the same bare command on dev,
   `M51-e2e.md` notes). **Ruling:** criterion 4's no-writes part passes;
   the chat part fails on the devops model's command, which M51 did not
   touch. Recorded as a decision for Drew (a structural fix: commands run
   in the mirror's directory, or a prompt line, or leave).
7. Shims: `/voice/api/chat` and `/api/chat`, "what is the date today?":
   both `Today is Sunday, December 6, 2026.`

## Testing cost

One build (19.5 min, with the container proof), one test round (4.5 min),
no fix round. The build's proof found what happens: `git diff` and
`describe --dirty` still wrote the index under `GIT_OPTIONAL_LOCKS=0`,
and npm still made `~/.npm`. The test found one should-fix (`git diff
--patch-with-raw` gives a wrong answer and writes nothing; not in the audit
log), graded a leftover.

## Leftovers

#156 (stale "restarts pm2" comment in `docker-compose.yml:117`), #157
(`--patch-with-raw`), #158 (`git remote show` reaches the remote; the model's
bare `git status` and `cd … &&`).
