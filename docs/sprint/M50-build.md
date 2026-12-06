# M50 build report

Build agent, 2026-12-06. Handoff line: the daily music canary reads Music
Assistant and checks the YouTube cookie without reloading, reconfiguring or
restarting anything in MA.

**Status: built, tested, run live once.** Code commit `1bdf8ef` "the music canary
has no side effects (M50)". MA was not restarted by anyone during
the build (`StartedAt 2026-11-27T20:56:10Z` before and after), so the live
run reported "MA restart needed", as criterion 3 expects.

## What changed

**`scripts/music_provider_canary.sh`** (rewritten, 271 lines)

- `:1-63` header: what the canary reads, the five outcomes, why the reload
  went (`:27`), the test hooks, exit codes (0 pass, 1 fail, 2 no HA token;
  3 is no longer produced).
- `:85` `ma_state`: MA's state through `kronk-tool_service-1`'s MA client.
  `READ_ONLY` (`:91`) holds `providers`, `config/providers`,
  `config/providers/get`; any other command raises before it is sent. No
  reload, no 20 s sleep.
- `:132` `ma_log`: `docker logs --since <StartedAt> music-assistant-server`,
  streamed through grep (5 MB after 8 days, journald driver) for
  `yt-dlp was updated from .* restart the server` (`:162`); ANSI colour
  codes stripped; the reader's exit code rides along as `__rc=`.
- `:139` `cookie_probe`: `timeout 150 docker exec -i music-assistant-server
  timeout 120 /app/venv/bin/python3 -I -B - <instance> < scripts/lib/ytmusic_cookie_probe.py`.
- `:211-243` the outcome logic:
  - probe did not run → `cookie check could not run: <error>` (`:214`),
    cause `probe-failed`;
  - probe ran, no 141, and LOGIN_INFO cleared or yt-dlp's "cookies are no
    longer valid" warning → cookie dead (`:219`); no 141 without either →
    `cookie check: <error or "no Premium format (got X)">`, no hint;
  - ytmusic unavailable in MA → MA's last_error, then restart needed when
    the log carries the warning (`:228`) or the probe passed and the MA
    read itself worked (`:230`); MA's LoginFailed / cookie text still sets
    cookie dead (`:232`);
  - warning in the log with ytmusic available → a `NOTE:` log line, not a
    failure;
  - pandora / filesystem_local unavailable → MA's last_error or "MA gave no
    reason" (`:242`).
- The message keeps M39's shape (`Not available (first seen D): d: reason |
  …`, each reason cut to 160 characters) and appends `MA restart needed:
  … (Drew's step).` and/or the existing cookie hint as separate sentences,
  so neither is cut. One push per failing run, 24 h cooldown; a held push
  now logs `push held: last push N min ago, cooldown 24 h` (`:266`). State
  file gains `causes` (`probe-failed`, `cookie-dead`, `restart-needed`,
  `pandora-down`, `filesystem_local-down`).
- The skip-when-YouTube-plays guard is gone (scope 4): nothing in MA is
  touched, and the probe is a separate process doing one extraction with
  its own copy of the cookie; a playing stream already holds its resolved
  URL. Music was in fact playing (local files, the Voice PE puck) during
  the live run; MA's log shows no disturbance.
- An MA read failure now names itself per provider (`MA read failed: …`)
  instead of three "MA gave no reason", and never claims a restart.

**`scripts/lib/ytmusic_cookie_probe.py`** (new, 201 lines)

- MA's Premium check, as `_get_stream_format(require_login=True)` +
  `_user_has_ytm_premium` run it in MA 2.11.0b11
  (`providers/ytmusic/__init__.py:1552`, `:1730`): check track
  `dQw4w9WgXcQ`, `player_client ["web_music"]`, `skip ["translated_subs",
  "dash"]`, `youtubepot-bgutilhttp base_url` = the provider's PO-token URL,
  selector `m4a/bestaudio`, Premium = format `141`, cookie dead = LOGIN_INFO
  present before and cleared after (MA's own `cookies_expired` rule).
- `main` (`:157`) reads `/data/settings.json`, decrypts the provider's
  `setup_data.cookie` and `po_token_server_url` with MA's Fernet key
  in-process, converts to Netscape (`to_netscape` `:91`, a copy of MA's
  `convert_to_netscape`; the provider package is not imported because its
  `__init__` pulls in the whole provider).
- `run_probe` (`:123`): `cookiefile` is a `StringIO`, so rotated cookies die
  with the process and never reach MA's config (MA's own
  `_store_cookies` is not called); `cachedir: False`; a logger object keeps
  warnings and errors.
- `Scrubber` (`:54`) replaces the key, the cookie string, its Netscape text
  and every cookie value with `<redacted>` in any error or warning before
  it is printed; output is one JSON line.
- `isolated_main` (`:191`) points HOME, XDG_CACHE_HOME and DENO_DIR at a
  `TemporaryDirectory` removed on exit. This matters: the hand run showed
  deno writing `dep_analysis_cache_v2`, `node_analysis_cache_v2` and
  `node_compat_bin/node` into the temp DENO_DIR, which would otherwise have
  gone into MA's `/root/.cache/deno`. (The temp dir lives in Python, not a
  shell `rm -rf`, after Claude Code's safety check refused an `rm -rf` of a
  shell variable inside `sh -c`.)

**Docs**

- `docs/features/voice-music-control.md`, Gotchas: a bullet on the canary's
  cookie check and why the reload went.
- `docs/incidents/INVESTIGATION_2026-12-06_ytmusic_down.md`: status header
  and an "Applied (work item M50)" paragraph under the proposed fix.
- `systemd/kronk-music-canary.service`: the reference copy's header comment
  only. The installed unit in `~/.config/systemd/user/` was not touched; its
  comment still says "reloads", and `SuccessExitStatus=3` is now dead but
  harmless.

## Where the probe runs, and why

A separate process inside `music-assistant-server` (`docker exec`), not a
`docker run --rm` of the image:

1. It tests the yt-dlp MA actually has on disk, which is what MA loads on
   its next start. Today that is 2026.12.06 + ejs 0.9.0, installed into the
   container's writable layer by the 07:01 upgrade; a fresh container from
   the image would test the image's older baked-in yt-dlp instead.
2. The Fernet key and the cookie never leave the container; a throwaway
   container would need `/data` mounted or the key passed in.
3. No network setup: MA runs on the host network, so the PO-token URL works
   as stored.

Cost: it shares MA's container and cgroup for about three seconds. Guarded
by `timeout 120` inside and `timeout 150` outside.

## Before and after checks

Baseline at 08:32:24 EST (before any change), MA `StartedAt
2026-11-27T20:56:10.091494125Z`:

```
yt-dlp 2026.12.06
yt-dlp-ejs 0.9.0
bgutil-ytdlp-pot-provider 2.0.2
ytmusicapi 1.12.3
```

MA's log tail ended at `08:13:08.389 … WebSocket client authenticated as
drew`. `/data` listing (29 entries, thumbnails dir excluded) recorded.
Between baseline and the live run MA wrote `library.db`, `cache.db`,
their WALs and its log in normal operation (08:37:43, a dynamic queue on
"Home Assistant Voice 0ac919" fetching tracks for Pink Floyd's *Pulse* from
local files).

**Hand run of the probe** (08:36:17, before wiring in), 3.2 s:

```
{"ran": true, "format": "141", "premium": true, "had_login": true, "login_lost": false,
 "cookie_warning": false, "error": null, "warnings": [], "ytdlp": "2026.12.06", "ejs": "0.9.0"}
```

After it: nothing under `/data`, `/root/.cache` or `/app/venv` newer than
08:36:17, no `/tmp/kronk-music-canary.*` left, no MA log lines.

The cookie is fine and Premium with the new yt-dlp/ejs pair; MA's provider
is down only because the old yt-dlp in its memory is mismatched with the
new ejs on disk.

**Live run** (marker 08:39:50, `scripts/music_provider_canary.sh` run
directly, not through the unit), 5.2 s, verbatim:

```
2026-12-06 08:39:59 music-canary: available: {"filesystem_local":true,"pandora":true}
2026-12-06 08:40:03 music-canary: cookie check: ran=true format=141 premium=true login_lost=false cookie_warning=false yt-dlp=2026.12.06 ejs=0.9.0
2026-12-06 08:40:03 music-canary: error ytmusic: This media item cannot be played.
2026-12-06 08:40:03 music-canary: FAIL: Not available (first seen 2026-12-06): ytmusic: This media item cannot be played. MA restart needed: yt-dlp was updated in place from 2026.11.23 to 2026.12.06; MA needs a restart (Drew's step).
2026-12-06 08:40:03 music-canary: push held: last push 98 min ago, cooldown 24 h
exit=1
```

No push: the 07:01:56 run pushed today and the cooldown held.

**After the run:**

- Versions: identical to the baseline (diff empty).
- MA's log in the window (`docker logs --since 08:39:50`), complete:

  ```
  2026-12-06 08:39:59.484 INFO (MainThread) [music_assistant.webserver] WebSocket client authenticated as drew
  2026-12-06 08:39:59.488 INFO (MainThread) [music_assistant.webserver] WebSocket client authenticated as drew
  2026-12-06 08:39:59.491 INFO (MainThread) [music_assistant.webserver] WebSocket client authenticated as drew
  ```

  The three reads (`providers`, `config/providers`, `config/providers/get`),
  one websocket each from tool_service's client. `grep -c -E "Loaded music
  provider|yt-dlp was updated|reload|install|Installing|pip"`: 0.
- `find /data -newermt "2026-12-06 08:39:50"`: one file,
  `/data/musicassistant.log` (08:39:59.49), the three lines above.
  `auth.db-wal` unchanged. Nothing under `/root/.cache` or `/app/venv`;
  `/tmp`'s own mtime moved (the probe's temp dir created and removed); no
  `/tmp/kronk-music-canary.*` left.
- MA `StartedAt` unchanged.
- Secrets: the run output, `data/music_canary.json`, the hand-run JSON and
  MA's log for the window were checked for the Fernet key, the encrypted
  cookie blob, the cookie string, each of its 22 values of 8+ characters,
  `MA_TOKEN` and `HA_TOKEN`, printing counts only: 0 for every one.

## Tests

`tests/test_music_provider_canary.py`, 18 tests:

- `test_never_sends_a_state_changing_ma_command` runs the script with no
  hooks and a recording `docker` stub. It asserts docker sees only `exec`,
  `inspect` and `logs`, the MA client is sent only `providers`,
  `config/providers` and `config/providers/get` and nothing matching
  reload/reconfigure/save/remove/players/cmd/player_queues/restart, the
  probe runs with `-I -B` and contains no install or `_update_setup_data`,
  and MA's log is read `--since` its start. Against the pre-M50 script it
  fails: `['config/providers/reload', 'providers', 'config/providers',
  'config/providers/get']`.
- Outcomes: pass (exit 0); cookie dead while MA says available; cookie
  dead from MA's LoginFailed; restart needed from MA's log (the 2026-12-06
  shape, ANSI codes included); restart needed when the probe passes and MA
  is down; update warning with ytmusic up is a NOTE; pandora down;
  filesystem down with no reason; non-cookie error, no hint, cut to 160;
  probe could not run (docker error); probe reports its own failure; MA
  read failure names itself and claims no restart; push cooldown holds.
- Probe module, with fake `yt_dlp` and `cryptography.fernet`: the
  provider's options and Premium; the cookie-dead signals; `main` never
  prints the key, the cookie or any value even when yt-dlp's error and
  warnings carry them; a missing provider reports `KeyError` with no
  secret.

Suite: `./scripts/run_tests.sh`: `9144 passed, 3 skipped, 64 xfailed, 6 warnings in 235.25s (0:03:55)`.

## Unsettled

- **The probe's rotated cookies are thrown away; MA's own check stores
  them.** The criteria ask for this, and MA re-fed the original paste for
  months before b11's `_store_cookies`. If YouTube ever invalidates the
  presented stamps on rotation, a daily probe could age MA's stored
  cookie. No sign of it today (LOGIN_INFO kept, 141). Watch for a cookie
  dying faster than the 3–5 days seen in October.
- **"No 141" without a cookie signal gets no cookie hint**, per scope 3.
  MA itself would call that LoginFailed ("User does not have Youtube Music
  Premium"). If it shows up in practice it is most likely a dead cookie.
- **A NOTE, not a failure, for the update warning with ytmusic up.** A
  load that succeeds after the warning has proven the in-memory/on-disk
  pair works; the restart only picks up the newer yt-dlp. Promote it to a
  failure if that proves wrong.
- MA still upgrades yt-dlp in place on any provider load it does itself (a
  config save, a setup retry). Upstream fix 3 in the incident doc stands.
- The installed unit's comment and `SuccessExitStatus=3` are stale; a
  reinstall of the reference copy is Drew's call (no functional change).
- MA restart (#150) is Drew's step; YouTube Music stays down until then.
  After it, the canary should PASS with the probe on the same pair.
