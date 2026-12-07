# Investigation 2026-12-07: "Play some funk jazz" said it failed, then played

Status: cause found; no fix (Drew, 2026-12-07: "let's do nothing for now. That feels like a corner case.").

## Symptom

Drew, 2026-12-07 08:45 local, kitchen puck (Home Assistant Voice
0ac919): "Play some funk jazz." Kronk answered "That didn't work — I
couldn't get through to the music service." A few seconds later music
started. Drew heard it as the puck resuming what was playing before. HA
history shows the puck `idle` (last item Underworld, "Rez") until
13:45:26Z, then `playing` The Blackbyrds, "Rock Creek Park": Kronk's own
funk jazz pick, not a resume.

## Timeline (UTC, trace `ae7c300291df9e23addc5509d38ab411`, HA pipeline run `01M98C06HR3BVMAHCEY24JP3PW`)

| Time | Event |
|---|---|
| 13:44:59.8 | STT: " Play some funk jazz."; the MA blueprint (`kronk_mass_voice_device_first`, catch-all) hands it to Kronk as "Play some funk jazz. in the Kitchen" |
| +0.01 s | route `music`; gemma-4-e4b call 57 ms; `play_music {kind: genre, player: Kitchen, query: funk jazz}` |
| +3.1 s | tool_service `/music`: genre plan, 10 picks from the taste list; first pick artist Harry Connick Jr (`filesystem_local`) |
| +3.6 s | `music_assistant.play_media` on `media_player.home_assistant_voice_0ac919_pe_01` |
| 13:45:18.4 | MA: `get_buffer[prepare]: Gave up on filesystem_local--C7G2mf6f (…://track/My_Disc/Harry Conick Jr. - The Way You Look Tonight.mp3) after 15.00s, 0s buffered`; `Timeout waiting for audio data`. HA's call returns an error after 15.0 s (`The requested media item could not be found.`) |
| +18.6 s to +26.6 s | tool_service polls the player for `playing` for the full verify window (`music.yaml` `verify.timeout_s`, 8 s); the first pick is marked `failed` (`ha_error`) |
| +23.1 s (13:45:22.9) | the orchestrator's `play_music` timeout (20 s, `tuning.yaml` `tool_timeouts.per_tool.play_music`) expires: `httpx.ReadTimeout`; the spoken failure goes out |
| +26.6 s (13:45:26.4) | tool_service plays the next pick (The Blackbyrds); `music.play_verified outcome: started` |

## Root causes

1. **The orchestrator's timeout is shorter than tool_service's worst
   case.** The `play_music` timeout's comment sizes it against the 8 s
   verify poll only. A single play can take MA's own 15 s buffer limit,
   then the 8 s verify poll, then a second pick. Here that came to
   26.7 s against a 20 s timeout. So Kronk reported a failure for a
   request that succeeded 3.5 s later (tenet 6).
2. **The spoken cause is wrong** (tenet 7). A read timeout on a
   tool_service that answered is reported as "couldn't get through to the
   music service", the text meant for tool_service down. The debug text
   was "the tool failed with ." (an empty `ReadTimeout` message).
3. **What started it: MA could not read the first track from the NAS
   for 15 s.** The same file reads instantly now (3,315,080 bytes,
   `/media/nas/My_Disc/…`). This is the only "Gave up on filesystem_local"
   in MA's log since 2026-12-06. Why the read stalled is not shown (see
   hypotheses).

## Hypotheses for the stall (open)

- The Synology's disks were spun down; a cold read takes seconds. Not
  checked: needs the NAS's hibernation setting, which Drew owns.
- Host load from the patch run: the litellm replay on the dev path ran
  13:39 to 13:45 (MA searches, model calls; no playback, dry run).
  Possible, not shown.
- The litellm upgrade (v1.88.6, live 13:39 to 13:45): ruled out as the
  cause. The model call took 57 ms, and the failure was in MA's read of
  a local file.

## Fix candidates

- Make tool_service keep its own deadline under the orchestrator's: stop
  waiting on a pick, or answer with what it did, before the
  orchestrator gives up. Alternatively, size `play_music`'s timeout from
  the worst case (MA's 15 s, verify 8 s, one fallback).
- Name a timeout as a timeout ("the music service took too long"), not
  "couldn't get through".
- When HA returns an error for `play_media`, poll briefly instead of the
  full 8 s before moving to the next pick. This still verifies the
  effect.
- The utterance "Play some funk jazz." goes into `tests/voice_corpus.jsonl`
  with the fix's commit.

## What would have caught it sooner

A test for the timeout budget: the orchestrator's per-tool timeout set
against tool_service's longest path (an HA call at MA's limit, the
verify poll, a fallback pick). The current comment states the rule for
the verify poll alone.
