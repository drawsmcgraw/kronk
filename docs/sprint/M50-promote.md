# M50 promotion: the music canary has no side effects

Coordinator, 2026-12-06. No tag and no container deploy:
`kronk-music-canary.service` runs `scripts/music_provider_canary.sh` from
the working tree, so the change is live from `1bdf8ef`. The next timer run
is 2026-12-07 07:00 EST.

## What shipped

- `scripts/music_provider_canary.sh` no longer reloads the ytmusic
  provider and no longer sleeps 20 s. It reads MA through tool_service's MA
  client behind a `READ_ONLY` allowlist (`providers`, `config/providers`,
  `config/providers/get`); any other command is refused before it is sent.
  "MA restart needed" comes from `docker logs --since <StartedAt>` carrying
  "yt-dlp was updated … restart the server". The skip-while-YouTube-plays
  guard and exit 3 are gone. The state file gains `causes`.
- `scripts/lib/ytmusic_cookie_probe.py` runs MA's Premium check (format
  141 on `dQw4w9WgXcQ`) in a separate process inside
  `music-assistant-server`. The cookie is decrypted in-process; `cookiefile`
  is a StringIO; `cachedir` is off; HOME, XDG_CACHE_HOME and DENO_DIR point
  at a temporary directory removed on exit; errors are scrubbed of the key
  and cookie values.
- Docs: `docs/features/voice-music-control.md`, the incident doc's
  "Applied (work item M50)", the reference unit's header comment.

## Checks

- Tier: the criteria say tier 2. The item is tooling that no production
  request runs through, which WORKFLOW.md's table calls tier 1. Graded as
  tier 1: the build's live check and the suite are the test, and no test
  agent ran.
- Suite on `1bdf8ef` (build): `9144 passed, 3 skipped, 64 xfailed, 6
  warnings in 235.25s (0:03:55)`. `0484251` is the build report only.
- Criterion 1: `test_never_sends_a_state_changing_ma_command` fails on the
  pre-M50 script with `['config/providers/reload', 'providers',
  'config/providers', 'config/providers/get']`. 18 tests cover pass,
  cookie dead, restart needed, pandora or filesystem down, probe could not
  run, the cooldown and the probe's scrubbing.
- Criterion 2, live, production MA, `StartedAt 2026-11-27T20:56:10Z`
  throughout (MA not restarted): yt-dlp 2026.12.06, yt-dlp-ejs 0.9.0,
  bgutil 2.0.2, ytmusicapi 1.12.3 before and after. MA's log in the run's
  window: three "WebSocket client authenticated" lines, one per read
  command; 0 lines for `Loaded music provider`, `yt-dlp was updated`,
  reload or install. The only file under `/data` newer than the marker is
  `musicassistant.log`. No temp directory left.
- Criterion 3: the live run reported
  `FAIL: Not available (first seen 2026-12-06): ytmusic: This media item
  cannot be played. MA restart needed: yt-dlp was updated in place from
  2026.11.23 to 2026.12.06; MA needs a restart (Drew's step).` with
  `cookie check: ran=true format=141 premium=true login_lost=false`. Push
  held by the cooldown (07:01 run pushed).
- Criterion 4: the Fernet key, the encrypted cookie, the cookie string,
  its 22 values, MA_TOKEN and HA_TOKEN appear 0 times in the run output,
  the state file and MA's log for the window.

## Rulings at promotion

- Rotated cookies: the build worried that discarding them while MA keeps
  them could age the stored cookie. MA keeps none either:
  `providers/ytmusic/__init__.py:1581` passes
  `"cookiefile": StringIO(self._netscape_cookie)`, the stored cookie, on
  each call. The probe matches MA. No action.
- No 141 without a cookie signal gets no cookie hint, and an update warning
  while ytmusic is up is a log note: as the criteria scoped it.
- The installed unit (`~/.config/systemd/user/kronk-music-canary.service`)
  keeps the old comment and `SuccessExitStatus=3`; nothing changes
  functionally. Reinstalling the reference copy is Drew's (leftover).

## Testing cost

Build 1, with its own live check. No design review, no test agent (tier
1), no fix round. Escapes: none.
