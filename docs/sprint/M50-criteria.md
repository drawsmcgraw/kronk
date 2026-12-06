# M50 pass criteria: the music canary has no side effects

Source: Drew, 2026-12-06, on leftover #151: "Add #151 to the work queue
and start it. The goal is to not have any side effects from the ytmusic
canary."

Handoff line: the daily music canary reads Music Assistant and checks the
YouTube cookie without reloading, reconfiguring or restarting anything in
MA.

Plan doc: this file. **Tier 2** (an ops script and its test; no pipeline,
routing or agent loop). Incident:
`docs/incidents/INVESTIGATION_2026-12-06_ytmusic_down.md`.

## What the premise check found (coordinator, 2026-12-06)

- `scripts/music_provider_canary.sh` calls
  `config/providers/reload(ytmusic--kGmHoQDn)` daily at 07:00 (through
  `kronk-tool_service-1`), sleeps 20 s, then reads `providers` and
  `config/providers/get` `last_error`. The reload exists to re-run MA's
  only cookie check (the Premium format-141 probe in `handle_async_init`;
  `INVESTIGATION_2026-10-06_youtube_cookie.md`).
- The reload is a mutation of the running server. On 2026-12-06 07:01:33
  it made MA 2.11.0b11's ytmusic provider upgrade `yt-dlp[default]` in
  place (upstream PR #8137): yt-dlp 2026.12.6 and yt-dlp-ejs 0.9.0 on disk
  under the loaded 2026.11.23, a challenge-solver hash mismatch, and the
  provider down until an MA restart (journal: `music-canary: FAIL: Not
  available (first seen 2026-12-06): ytmusic: This media item cannot be
  played.`).
- A side-effect-free cookie check is already proven: a fresh Python
  process inside `music-assistant-server`, the cookie decrypted in-process
  with MA's key and never printed, yt-dlp with the provider's options
  (`cookiefile` as `StringIO`, so rotated cookies are thrown away,
  `player_client ["web_music"]`, the bgutil PO-token server) on the
  Premium check track; format `141` means signed-in Premium
  (`INVESTIGATION_2026-10-06_youtube_cookie.md`, "Live test";
  `INVESTIGATION_2026-12-06_ytmusic_down.md`, the fresh-process test).

## Scope

1. Remove the provider reload. The canary reads MA (`providers`
   availability, `config/providers/get` `last_error`) and does not call any
   MA command that changes state: no `reload`, `reconfigure`, `save`,
   `remove`, no player or queue command, no restart.
2. Replace the cookie check: a separate, short-lived process runs MA's
   Premium probe (format 141 on the provider's check track) with the
   provider's options and the stored cookie. It installs nothing, writes no
   file MA reads (no yt-dlp cache into MA's paths: `cachedir` off or a temp
   dir removed after), keeps rotated cookies out of MA's config, and never
   prints the cookie or the key. Where it runs (inside the MA container as
   a separate process, or a throwaway `docker run --rm` of the same image)
   is the build's choice, stated with its reason.
3. The report keeps today's shape (one push per failure, 24 h cooldown,
   `first_dead`, MA's reasons, the cookie hint only for a cookie failure)
   and adds two distinct causes:
   - **cookie dead:** the probe gets no 141 and yt-dlp says the cookies are
     no longer valid, or MA's `last_error` is LoginFailed: the existing
     "paste a fresh cookie" hint.
   - **MA restart needed:** MA's log carries "yt-dlp was updated … restart
     the server" since its last start, or the probe passes while MA's
     provider is unavailable: say so, and name the restart as Drew's step.
     The canary never restarts MA.
4. The skip-when-YouTube-plays guard goes (nothing is reloaded to disturb
   playback) unless the build finds the probe itself disturbs a playing
   stream; then keep it and say why.
5. Header comment, `docs/features/voice-music-control.md` (or wherever the
   canary is documented) and the incident doc's fix section updated.

## Pass criteria

1. Tests (`tests/test_music_provider_canary.py`): the script never sends
   `config/providers/reload` or any other state-changing MA command (a
   test that fails on the current script); each outcome (pass, cookie
   dead, restart needed, pandora or filesystem down, probe could not run)
   gives the right exit code, log line and message. Suite passes.
2. Live, once, production MA, nothing playing required: the canary runs
   end to end and reports. Before and after the run, MA's log shows no
   `Loaded music provider`, no `yt-dlp was updated`, no provider reload or
   install line from the run's window; `pip list` (or the venv's
   `yt_dlp` and `yt_dlp_ejs` versions) inside the MA container is the same
   before and after; no file under MA's `/data` changed in the run's
   window (`find /data -newer <marker>`, excluding MA's own logs and
   databases written by normal operation, listed).
3. While MA's provider is down from this morning's in-place upgrade (until
   Drew restarts MA), the live run reports "MA restart needed", not a
   cookie problem. If Drew restarts first, this criterion is met by the
   test in criterion 1 alone.
4. The cookie value, the Fernet key and `MA_TOKEN` appear in no log line,
   push, state file or report.

## Expected latency

Daily timer, not a voice path. The probe is one yt-dlp extraction (a few
seconds); the 20 s sleep after the reload goes.
