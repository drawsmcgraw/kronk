# INVESTIGATION 2026-12-06 — YouTube Music provider down after the canary's reload

**Status:** root cause found. YouTube Music is unavailable in Music
Assistant until MA restarts (operator's step). The canary's reload, the
trigger, was removed in work item M50 (see "Proposed fix").

## Symptom

The daily music canary (`scripts/music_provider_canary.sh`,
`kronk-music-canary.service`) failed at 2026-12-06 07:01:56 EST:

```
music-canary: available: {"filesystem_local":true,"pandora":true}
music-canary: MA error ytmusic: This media item cannot be played.; reload: This media item cannot be played.
music-canary: FAIL: Not available (first seen 2026-12-06): ytmusic: This media item cannot be played.; reload: This media item cannot be played.
```

It passed on 2026-12-05 07:01:42 (`"ytmusic":true`). Read-only MA API after
the failure: provider `ytmusic--kGmHoQDn` enabled, not available,
`last_error: {"error_code": 13, "message": "This media item cannot be played."}`.
Code 13 is MA's `UnplayableMediaError`, not `LoginFailed` (6).

`music-assistant-server` (stock `ghcr.io/music-assistant/server:2.11.0b11`)
up 8 days; `bgutil-pot-provider` (2.0.2) up 7 days.

## Timeline (EST)

- 2026-11-27 15:56 MA moved to b11; ytmusic loads yt-dlp 2026.11.23 with
  yt-dlp-ejs 0.8.0 (`INCIDENT_2026-11-27_ytmusic_challenge_solver.md`).
- 2026-12-05 07:01:22 canary's daily reload: `Loaded music provider YouTube
  Music`, no upgrade warning. 07:01:42 PASS.
- 2026-12-05 18:06 yt-dlp-ejs 0.9.0 published on PyPI (23:06 UTC); yt-dlp
  PR #18193 "[ie/youtube] Update ejs to 0.9.0" merged 18:47.
- 2026-12-05 20:09 yt-dlp 2026.12.6 published (01:09 UTC 12-06); it pins
  `yt-dlp-ejs==0.9.0` in its `default` extra.
- No ytmusic, yt-dlp, cookie, 403 or 429 lines in MA's log between the
  12-05 reload and the 12-06 reload.
- 2026-12-06 07:01:33 canary's reload. The provider's `_install_packages()`
  runs `install_package("yt-dlp[default]", upgrade=True)`; site-packages
  `yt_dlp/` and `yt_dlp_ejs/` mtimes are 07:01:33.29. MA logs:

  ```
  2026-12-06 07:01:33.389 WARNING (MainThread) [music_assistant.ytmusic] yt-dlp was updated from 2026.11.23 to 2026.12.06, restart the server to use the new version
  WARNING: [youtube] [jsc:deno] Hash mismatch on challenge solver lib script (source: python package, variant: ScriptVariant.MINIFIED, hash: 598d95a352b2dbdd2717ae55345ecb3518a1477dcec6793146871981c499bafe2febc192374db02084c9be17b6f79be63d77ce5bf891ea05a621b7f4c8a7fbbb)!; Please report this issue on  https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the appropriate issue template. Confirm you are on the latest version using  yt-dlp -U
  WARNING: [youtube] [jsc] Remote components challenge solver script (deno) and NPM package (deno) were skipped. ...
  WARNING: [youtube] dQw4w9WgXcQ: n challenge solving failed: Some formats may be missing. ...
  WARNING: Only images are available for download. use --list-formats to see them
  ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. Use --list-formats for a list of available formats
  2026-12-06 07:01:36.061 WARNING (MainThread) [music_assistant.webserver] config/providers/reload: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. Use --list-formats for a list of available formats
  ```

  `dQw4w9WgXcQ` is the provider's premium check (`_user_has_ytm_premium`),
  which runs during load; its failure fails the load.
- 07:01:56 canary FAIL, one push sent.
- No further ytmusic lines through the investigation. Pandora's 07:46
  "no longer available" / "expired while playback was stopped" skips are
  ordinary Pandora track expiry, unrelated.

First failure: 07:01:33, the canary's own reload. Nothing failed earlier.

## Versions

Inside `music-assistant-server` now: on disk yt-dlp 2026.12.6, yt-dlp-ejs
0.9.0, bgutil-ytdlp-pot-provider 2.0.2, ytmusicapi 1.12.3, deno 2.9.6,
Python 3.14.10. In MA's process memory: yt-dlp 2026.11.23 (per MA's own
warning), which expects ejs 0.8.0.

## Hypotheses

- **YouTube changed and broke yt-dlp 2026.11.23** — wrong. A throwaway
  container from the production image (host network, the real PO-token
  server, no cookie, MA's options: `player_client: ["web_music"]`,
  `skip: ["translated_subs", "dash"]`, music.youtube.com URL, selector
  `m4a/bestaudio`) with yt-dlp 2026.11.23 + ejs 0.8.0 resolved
  `dQw4w9WgXcQ` and `xxRnd7kkIJ4` to format 140 mp4a.40.2 today.
- **Expired cookie / login** — not the cause. The error is code 13, not 6;
  yt-dlp failed in `extract_info` before MA's login check runs, so today's
  run says nothing either way about the cookie. Last verified good by the
  12-05 07:01:22 load (premium check with `require_login`). Not tested
  further: an extraction with the live cookie could rotate the session.
- **PO-token server** — not the cause. `bgutil-pot-provider` logs show
  tokens minted for `dQw4w9WgXcQ` and `xxRnd7kkIJ4` with no errors since
  12-05; the throwaway tests used the same server and passed.
- **ytmusicapi** — not involved; 1.12.3 unchanged since 11-27 and the
  failing call is yt-dlp's.
- **A bad yt-dlp 2026.12.6 release** — wrong. A fresh Python process inside
  the live container (new yt-dlp + new ejs from disk, MA's options, no
  cookie) resolved both videos to format 140 mp4a.40.2.
- **Version skew between the loaded yt-dlp and the upgraded yt-dlp-ejs** —
  root cause, below.

## Root cause

MA 2.11.0b11's ytmusic provider upgrades `yt-dlp[default]` into its venv on
every provider load (upstream PR #8137), including a reload inside a
running server. Python keeps the yt-dlp already imported; the warning
admits it ("restart the server to use the new version"). But yt-dlp does not
keep its JS challenge solver in memory: on each challenge it reads the
solver script from the `yt_dlp_ejs` package on disk and checks it against
hashes baked into the loaded yt-dlp
(`yt_dlp/extractor/youtube/jsc/_builtin/vendor/_info.py`).

yt-dlp 2026.12.6 bumped its pin to `yt-dlp-ejs==0.9.0`. The canary's
07:01:33 reload installed both. The in-memory yt-dlp 2026.11.23 then read
ejs 0.9.0's `lib.min.js` from disk, its hash did not match the 0.8.0 hash it
carries, it skipped the solver, n-challenge solving failed, only image
formats remained, and the premium check at load raised
`UnplayableMediaError`.

Evidence the hashes line up: the rejected hash in MA's log starts
`598d95a352b2dbdd`; sha3-512 of ejs 0.9.0's `lib.min.js` on disk starts
`598d95a352b2dbdd`; yt-dlp 2026.12.6's `HASHES['yt.solver.lib.min.js']`
starts `598d95a352b2dbdd`. The new pair matches; the old yt-dlp in memory
is the odd one out.

Reproduced in a throwaway container: yt-dlp 2026.11.23 with ejs 0.9.0
forced in fails with `Requested format is not available` (a fresh process
reports `Challenge solver lib script version 0.9.0 is not supported ...
supported version: 0.8.0` instead of the hash line, because there the ejs
module is imported fresh; the live process had 0.8.0's module already
imported, so the version check passed and the hash check failed).

A provider reload cannot fix this: a new provider instance calls
`importlib.import_module("yt_dlp")`, which returns the cached 2026.11.23
module. Only a process restart loads the matching pair.

In short: any yt-dlp release that moves the ejs minor version breaks a
running MA on the next provider reload, and our canary reloads daily.
Upstream `main` and 2.11.0rc3 have the same `_install_packages()` code.

## Upstream status (checked 2026-12-06)

- MA PR that added in-process upgrades:
  https://github.com/music-assistant/server/pull/8137 (merged 2026-11-25).
- yt-dlp ejs bump: https://github.com/yt-dlp/yt-dlp/pull/18193 (merged
  2026-12-05 23:47 UTC), shipped in yt-dlp 2026.12.6.
- No MA support or server issue, and no yt-dlp issue, reports this skew yet
  (GitHub search: "Hash mismatch", "ejs", ytmusic since 12-05). Not a
  YouTube-side break, so nothing upstream to wait for.
- MA prereleases since b11: 2.11.0rc1–rc3 (rc3 2026-12-06). Same code path.

## Proposed fix

1. **Restart MA (Drew's step; MA restart: yes).**
   `docker compose -f docker-compose.ma.yml restart music-assistant`, when
   nothing plays (check every `media_player`; a playing Shield is usually
   its own YouTube app). On start the provider's install is a no-op and it
   imports yt-dlp 2026.12.6 with ejs 0.9.0, the pair verified above. Then
   `scripts/music_provider_canary.sh` and check that YouTube Music loaded
   with no "yt-dlp was updated" warning. Known after-restart noise:
   Pandora's first fragment may fail with HTTP 400. No image change, no
   config change.
2. **Canary names the real cause (fix agent or session; MA restart: no).**
   After its reload, read MA's log since the reload for
   `yt-dlp was updated from X to Y, restart the server` and, when present,
   report "yt-dlp upgraded in place to Y; MA restart needed" instead of
   MA's generic "This media item cannot be played." With a test in
   `tests/test_music_provider_canary.py`. The canary still never restarts
   MA itself.
3. **Upstream (Drew drafts and posts, per the MA AI policy; Kronk restart
   only when a fixed release is adopted).** In `_install_packages()`, skip
   the upgrade when `yt_dlp` is already in `sys.modules`: an in-process
   upgrade can never take effect and, as here, can break the loaded copy.
   Upgrades then happen on the first load after a restart, which is what
   #8137 needed. Open a Discussion first (MA_UPSTREAM_LESSONS.md §2).
   No custom MA image code.

Option 1 restores service; 2 and 3 stop the next ejs bump from reading as
a mystery or happening at all.

**Applied (work item M50, 2026-12-06): the canary no longer reloads.**
Option 2 went further than proposed: the daily reload was the trigger, so
it is gone. `scripts/music_provider_canary.sh` now only reads MA
(`providers`, `config/providers`, `config/providers/get`; anything else is
refused before it is sent), greps MA's log since its last start for "yt-dlp
was updated … restart the server", and checks the cookie with
`scripts/lib/ytmusic_cookie_probe.py`: a separate `python -I -B` process
inside `music-assistant-server` that runs MA's Premium check (format 141 on
`dQw4w9WgXcQ`) with the provider's options and the stored cookie, decrypted
in-process and never printed, `cachedir` off and HOME/DENO_DIR in a temp
dir it removes. It installs nothing and changes nothing MA reads. The report
names "MA restart needed" (the log warning, or the probe passing while MA's
provider is down) apart from "cookie dead". MA still upgrades yt-dlp in
place on any provider load it does itself (a config save, a retry), so the
restart check stays useful. `docs/sprint/M50-build.md`.

## What would have caught it sooner

The canary caught it within seconds, because it caused it. What it got
wrong was the reason: MA's last_error ("This media item cannot be played.")
hides the one line that names the fix, MA's own "restart the server"
warning, logged three seconds earlier. The 11-27 incident noted that b11
lets a bad yt-dlp release arrive without a deploy; this is the other half:
a good release arrives without a restart, and the daily reload is what
installs it.

No voice utterance involved; nothing added to `tests/voice_corpus.jsonl`.
