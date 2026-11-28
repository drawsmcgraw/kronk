# M39 build report: the music canary says why a provider is down

Build agent, 2026-11-28. Criteria: `docs/sprint/M39-criteria.md`.

## What changed

- `scripts/music_provider_canary.sh`
  - Probe (moved into a `probe` function, same `docker exec` into
    `kronk-tool_service-1`): after the ytmusic reload and the 20 s wait it
    reads `providers` as before; for each domain that is not available it
    lists `config/providers`, then calls `config/providers/get
    instance_id=...` for each configured instance of that domain and keeps
    `last_error` normalised to `{"code": error_code, "message": ...}` (a
    plain-string legacy `last_error` becomes `code: null`). The reload error
    is no longer thrown away: it goes in the same JSON line. Output is now
    one line: `{"available": {...}, "errors": {domain: [...]},
    "reload_error": str|null}`. A failed config read is printed to stderr
    and leaves that domain's list empty.
  - Message: `Not available (first seen <date>): <domain>: <MA error> |
    <domain>: <MA error>.` Each provider's reason is its `last_error`
    messages plus, for ytmusic, `reload: <reload error>`, deduplicated and
    joined with `; `. No text gives `<domain>: MA gave no reason`. The date
    moved ahead of the errors so a cut-off notification still shows it.
  - Cookie hint (`YouTube: paste a fresh cookie (docs/features/voice-music-control.md).`)
    is appended only when ytmusic is among the failures and its error is
    MA's `LoginFailed` (`error_code == 6`) or matches MA's cookie/login
    wording (`cookies? (have )?expired|invalid cookie|fresh cookie|login ?failed`,
    case-insensitive, over the ytmusic `last_error` messages and the reload
    error). yt-dlp's generic "Use --cookies-from-browser or --cookies" advice
    does not match, so the 2026-11-27 challenge-solver error gets no hint.
    A Pandora `LoginFailed` gets no hint: the YouTube cookie fix is wrong
    for it, and MA's text ("Authentication failed: ...") says what it is.
  - Log: one `MA error <domain>: <full text, up to 2000 chars>` line per
    provider with a reason, then the `FAIL: <msg>` line (the same text as
    the push).
  - State file: existing keys unchanged; new key `message` (the pushed
    text) on failure.
  - Test hooks, unset in production (production paths are the original
    commands): `MUSIC_CANARY_PLAYING_CMD` (prints the playing-YouTube
    count, replaces the HA `/api/states` curl), `MUSIC_CANARY_PROBE_CMD`
    (prints the probe output, replaces the `docker exec`),
    `MUSIC_CANARY_NOTIFY_CMD` (called as `CMD TAG TITLE MSG` instead of
    `ha_notify`). `ERR_MAX` overrides the cut length.
  - Header comment describes the new message, the cut and the hooks.
  - Unchanged: exit codes (0 pass, 1 fail, 2 no token, 3 skipped), the
    24 h cooldown, the timer, which providers are checked.
- `tests/test_music_provider_canary.py` (new): five cases, criterion 1.

## Length limit

Each provider's reason is cut to 160 characters (159 + `…`) in the push and
the FAIL line; the full text is in the `MA error` log line. Why 160: the
HA companion app shows the message as Android big text, roughly 8 lines
expanded on the Pixel's shade; three providers at 160 plus the prefix and
the cookie hint stays near 600 characters, which still shows most of it
expanded, and 160 holds the head of a yt-dlp error, which is where its
cause is ("Requested format is not available. [jsc] Error solving 2
challenge requests using "deno" provider ..."). The cut counts characters
in a UTF-8 locale and bytes in the C locale; MA's messages are ASCII, so
the two agree in practice.

## Test

Command: `tests/.venv/bin/python -m pytest tests/test_music_provider_canary.py -q`

```
.....                                                                    [100%]
5 passed in 0.27s
```

(Preceded only by pytest-asyncio's `asyncio_default_fixture_loop_scope`
deprecation warning.)

The runs put failing `docker` and `curl` stubs first on PATH and assert
neither was called; the push goes to a stub that records its arguments.
No sockets, no Docker, no HA, no push.

Cases:

1. pandora down, `last_error` "Authentication failed: invalid partner
   credentials": FAIL line and push contain `pandora: <that text>`; push
   tag `music-canary`, title `Kronk music provider down`; no cookie hint.
2. ytmusic down, MA's `cookies_expired` text, code 6: text and cookie hint
   in the FAIL line and push.
3. ytmusic down, the incident's yt-dlp challenge-solver error, code 999:
   text in both, no cookie hint, reason cut to 160 characters ending `…`,
   full text in the log.
4. filesystem_local down, no `last_error`: `filesystem_local: MA gave no
   reason` in both.
5. all up: `PASS`, exit 0, no push, state `result: pass`.

Sample output from the stubbed runs (case 3, before the doubled-period fix
below; the trailing `.` after `…` is gone now):

```
music-canary: available: {"ytmusic":false,"pandora":true,"filesystem_local":true}
music-canary: MA error ytmusic: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. [jsc] Error solving 2 challenge requests using "deno" provider: Error running deno process (returncode: 1): error: Uncaught (in promise) TypeError: a.addOnDisposeCallback is not a function. Use --cookies-from-browser or --cookies for the authentication.
music-canary: FAIL: Not available (first seen 2026-11-28): ytmusic: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. [jsc] Error solving 2 challenge requests using "deno" provider: Error running deno process (re….
```

Case 4:

```
music-canary: FAIL: Not available (first seen 2026-11-28): filesystem_local: MA gave no reason.
```

The message now ends in `.` only when the last reason does not already end
in `.`, `…`, `!` or `?`.

## Verdict

Criterion 1: met. Five cases pass as listed.

Criterion 2 (live production run): not run, per the brief; the
coordinator's step at promotion.

## Not settled

- The probe's MA calls (`config/providers`, `config/providers/get`) were
  checked against MA 2.11.0b11's source in the running container (read
  only: `controllers/config/providers.py`, `mass.py`), not executed. The
  embedded Python compiles (`py_compile`). Whether the tool_service MA
  token carries `CONFIG_PROVIDERS_READ` is unverified; it already runs
  `config/providers/reload`, so it is likely. If it does not, the probe
  logs `config/providers failed: ...` to stderr and the message says "MA
  gave no reason"; the live run at promotion is a healthy-provider run and
  will not exercise this path. A dev-side read of `config/providers/get`
  for the ytmusic instance would settle it.
- Whether MA serves `last_error.message` localised (translation key
  stripped) over the API depends on `translations_active()`; the cookie
  match uses the error code first, so either way works for `LoginFailed`.
