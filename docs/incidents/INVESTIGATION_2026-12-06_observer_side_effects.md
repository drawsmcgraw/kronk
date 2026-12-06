# Investigation 2026-12-06: do Kronk's observers change what they observe?

**Status:** audit done; two work items queued (M51, M52); the rest ruled
below.

## Why

On 2026-12-06 the daily music canary's provider reload made Music
Assistant upgrade yt-dlp in place and took YouTube Music down
(`INVESTIGATION_2026-12-06_ytmusic_down.md`; fixed by M50). Drew: "anytime
that we observe any system, we should never have any side effects"
(CLAUDE.md tenet 13). Drew then asked for an audit of every observer: an
agent read code and configuration only and ran no observer.

## Scope audited

Clean: `searxng_canary.sh` (but see 4), `backup_check.sh`
(`backups.py` `dest_problem(probe=False)` :2422, `voice_runs.db` opened
`mode=ro` :2361), `memwatch.sh`, `perfwatch.sh`, `boot_notify.sh`,
`satellite_area_check.py` (POST `/api/template` renders only),
`voice_capture_check.py`, `upgrade_major_check.sh`, the exporters
(gpu_mem, llama_props, voice_runs, work_export), `voice_tracer` (HA
websocket reads only), every container healthcheck (GETs), `settings_git`
(`GIT_OPTIONAL_LOCKS=0`, `settings_git.py:41`), `deploy_tag.sh status`,
the CLAUDE.md verify commands, `voice_replay.py` (dry-run guards), and
M50's `music_provider_canary.sh` (`READ_ONLY` guard :91; the yt-dlp
install runs only in MA's `handle_async_init`).

## Findings and rulings

1. **`/ops/exec`'s read-only allowlist mutates the MagicMirror Pi.**
   `git status` (`tool_service/ops.py:1007`) and `describe --dirty`
   (:1024) are allowed; `--no-optional-locks` is allowed but not forced
   (:958), and `remote_command` (:1590) sets no environment. A plain `git
   status` takes `.git/index.lock` and rewrites `.git/index` when the stat
   cache is stale; the audit log shows six allowed `status` runs. A
   concurrent `mm-update` pull, MagicMirror's updatenotification fetch or
   a backup tar can meet the lock or a changing file. Same class, lower
   risk: `pm2 list|status|describe` (:809) starts a PM2 daemon if none is
   running (no pm2 call in the audit log; the mirror runs under systemd);
   `npm outdated|view` (:865) writes `~/.npm/_cacache` and `_logs`.
   CLAUDE.md calls `/ops/exec` "read-only investigation", and devops uses
   it on production. **Ruling: work item M51**, tier 2. The fix is
   server-side in tool_service (e.g. `GIT_OPTIONAL_LOCKS=0` in the remote
   environment; pm2 dropped or gated; npm's cache off the Pi's home), no
   change on the Pi, no detection lost.
   **Fixed by M51** (2026-12-06): `remote_command()` runs every command
   under `env` with `GIT_OPTIONAL_LOCKS=0`, `diff.autoRefreshIndex` off and
   npm's log, update notifier and cache directory off; pm2, `npm
   outdated`/`view`, `git describe --dirty`/`--broken` and five `git diff`
   output options left the allowlist. Proof: `docs/sprint/M51-build.md`;
   feature doc: `docs/features/remote-exec.md`.
2. **`scripts/config_check.py` writes `.pyc` into release directories.**
   The child runs `python -I` without `-B` (:54); `__pycache__/*.pyc` are
   present under `../kronk-releases/sprint-M23/orchestrator/`. Images are
   unaffected (the Dockerfile copies `*.py`). **Ruling: work item M52**,
   tier 1: add `-B`, with a test.
   **Fixed by M52** (2026-12-06): the child runs `python -I -B`, so the
   check imports the release's loaders without writing bytecode; test
   `tests/test_m52_config_check_bytecode.py`. The `__pycache__` already
   in older release directories stays (inert; deleting it needs Drew's
   order). Proof: `docs/sprint/M52-build.md`.
3. **The music canary's cookie probe presents the live YouTube cookie
   daily** and mints a PO token from the server MA shares. No path leads
   back into MA; the pre-M50 reload made the same request daily, so
   exposure to YouTube is unchanged. A probe without the cookie cannot see
   a dead cookie (signed-out still returns format 140); passive reading of
   MA's plays goes blind on days nothing plays. **Ruling: no change.** It
   meets tenet 13's throwaway-process clause; the request is the
   measurement. Revisit if cookie deaths come faster.
4. **The SearXNG canary runs two real upstream searches a week**; a
   CAPTCHA or 429 benches an engine for 15-60 min, which caused the June
   aol-only incident and the 2026-10-05 junk results. **Ruling: no
   change.** Upstream quality is what it measures, at two queries a week,
   the same as any household search.
5. **`kronk-hottub-monitor` opens a fresh uuid4 client id on each
   reconnect** (`hottub_monitor/monitor.py:135`) against an in.touch2
   module whose docstring says it crashes when bombarded (:9-10). The
   journal shows a steady connection (4 error-class lines in 30 days) and
   no crash on record. **Ruling: leftover**, not an item until a crash or
   a reconnect storm shows up.
6. **`kronk-upgrade-notices` (hourly) runs `docker start homeassistant`**
   (`upgrades.py:3702-3726`, 2476) when an upgrade run stopped HA and then
   died. Not an observer: the upgrade job finishing its own recovery,
   putting HA back to running. **Ruling: no change.**

## Could not settle without running something

Whether pm2 is installed on the Pi (M51's premise check, read-only);
whether in.touch2 frees a client slot when a session closes; whether a
`gpu_busy_percent` read wakes a runtime-suspended iGPU (moot: never idle);
whether the cookie probe advances Google's session state for the stored
cookie.

## What would have caught it sooner

Tenet 13 itself, applied when each observer was written: a reload "to
re-run a check", a `git status` "to look", a `pm2 list` "to look" are
writes.
