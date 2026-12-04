# Investigation 2026-12-04: office Satellite1 plays silently and ignores "Okay Nabu"

## Symptom

Drew, 2026-12-04 about 15:25 EST: playing Joey Pecoraro on the office
satellite (Satellite1 d8d1bc, named "satellite 1" in HA) and hearing
nothing; the satellite does not respond to "Okay Nabu".

Investigation was read-only: HA REST API, MA API reads, container logs,
the voice-run record, the local and NAS recordings, and one ping to the
address HA's ESPHome config entry holds for the device (192.168.1.83).

## Timeline (UTC; HA and MA logs are EST, converted)

- 2026-11-20 11:32:32 HA device registry entry for the Satellite1 last
  modified (`sw_version` now `v0.2.2-beta.0 (ESPHome 2026.10.2)`; the
  modification is probably the firmware update to that version, not
  confirmed).
- 2026-11-20 13:56–18:30 Five voice runs from the satellite, all with real
  audio and sensible transcripts. Last: 18:30:44, kronk-dev pipeline, 7.0 s
  recording, peak 3073, 3144 distinct sample values.
- 2026-11-20 18:33:06 HA: `Can't connect to ESPHome API for
  satellite1-d8d1bc @ 192.168.1.83: ... [Errno 113] Connect call failed
  ('192.168.1.83', 6053)`. EHOSTUNREACH: the device dropped off the
  network. All its entities went `unavailable`.
- 2026-11-20 → 2026-12-04 20:02 Unavailable for 14 days. HA was not
  restarted in that span (container up since 2026-11-17), so no state
  rows were written; the recorder's 10-day window holds no row for the
  device before 2026-12-04 20:02:19. The 2026-11-29 checks saw
  `unavailable`, last_changed 2026-11-20T18:33Z.
- 2026-12-04 20:02:19 Device back: every satellite1 entity changes at
  20:02:19; MA 20:02:20 `Protocol PkhUU5Mv... (native) attached to player
  up14c19fd8d1bc/Satellite1 d8d1bc`. Whether the device rebooted or only
  rejoined Wi-Fi is not recorded (no uptime sensor).
- 20:22:54 HA websocket (Drew in the UI): `Error during service call to
  media_player.shuffle_set: Shuffle and repeat can not be changed while
  Satellite1 d8d1bc plays a dynamic playlist.`
- 20:22:58 MA `Start Queue Flow stream for Queue Satellite1 d8d1bc`;
  `media_player.satellite1_d8d1bc` playing. Queue: Joey Pecoraro, album
  "Sea Monster", 13 tracks. No voice run and no Kronk log line started it;
  it came from the HA/MA UI.
- 20:23:21 Basement Theater Voice PE (0ab117) heard "Play the album Sea
  Monster by Jellyfish." → "Now playing SEA MONSTER by Jarriot Sudas on the
  Basement Theater speaker." (blueprint_then_kronk). Possibly Drew's
  request for the office, picked up by the basement puck; not confirmed.
- 20:23:24–20:23:30 Satellite buttons: HW mute on/off (20:23:24/25), Vol+
  (20:23:26), Vol- (20:23:27), Action (20:23:30).
- 20:23:28 MA clears the output protocol; player idle.
- 20:23:31 Action button starts a run: listening until 20:23:46 (the full
  15 s timeout), heard "Thank you.", Kronk tier replied "You're welcome..."
  The ESPHome media player plays the TTS 20:23:47.85–20:23:49.82.
- 20:24:09 MA restarts the queue stream on the satellite; playing.
- 20:28:06 MA player elapsed 236.8 s; 20:28:42 queue moves to track 2
  ("Hello Sun"). The stream is being consumed.
- 20:28 `ping 192.168.1.83`: 4/4, 2–10 ms; neighbour entry
  `14:c1:9f:d8:d1:bc REACHABLE`.

## Evidence

Current HA state (20:27 UTC): `assist_satellite.satellite1_d8d1bc_assist_satellite`
idle; `media_player.satellite1_d8d1bc` (MA, "satellite 1 ma") playing
"Coming Back to Earth" by Joey Pecoraro, volume 0.7, not muted;
`media_player.satellite_01_media_player` (ESPHome) playing, volume 0.7;
`switch.satellite1_d8d1bc_mute_microphones` off; wake word "Okay Nabu",
sensitivity "Slightly sensitive", assistant "kronk";
`binary_sensor.satellite1_d8d1bc_line_out_connected` off; Wi-Fi -68 dBm;
USB-C supply "1.5A (max) @ 20V"; XMOS firmware v1.1.0-beta.1; beta
firmware channel on; `update.satellite1_d8d1bc` on (installed
v0.2.2-beta.0, latest v0.2.2-beta.1). Temperature, humidity, ambient light
and the four buttons report normally.

MA: player `up14c19fd8d1bc`, provider sendspin, available, playing,
active output protocol native (Sendspin), volume 70, not muted. Queue
`up14c19fd8d1bc` active, flow mode, `dont_stop_the_music_enabled` true.

The recording of the 20:23:31 run
(`~/kronk-voice-recordings/ac6dd1f1c8cf1d229cda0f42224a2013/kronk/2615899067216611/01_stt-stt.faster_whisper.wav`):
15.01 s, 240160 samples, every one of them the value 672. A flat DC line,
no audio. "Thank you." is Whisper's usual output on silent or empty input.
The basement puck's recording from 20:23:21 has normal variation (peak
1867, RMS 164); the satellite's own 2026-11-20 18:30 recording has 3144
distinct values.

## Hypotheses

1. **Device offline; MA sends to a dead player.** Wrong. The premise held
   from 2026-11-20 until 20:02:19 today, not after. The device answers
   ping, HA's ESPHome API is connected, MA's Sendspin client consumes the
   stream and reports position.
2. **MA targets a different player than Drew thinks.** Wrong. The Joey
   Pecoraro queue is on `up14c19fd8d1bc`, MAC 14:c1:9f:d8:d1:bc, area
   Office. (A separate stray: the basement puck is playing "SEA MONSTER" by
   Jarriot Sudas from the 20:23:21 request.)
3. **Muted or zero volume.** Wrong. Mic mute off, volume 0.7 on both the MA
   and ESPHome media players, MA not muted.
4. **Kronk change (M45 llama.cpp swap 2026-11-29 11:46, M46 deploy 15:03,
   Don't Stop The Music on this queue 13:50).** Ruled out as cause. All
   three came nine days after the device dropped off (2026-11-20 18:33),
   none touches the device's audio path, and the play was started from the
   UI, not through Kronk. Don't Stop The Music has two visible effects
   only: the shuffle refusal at 20:22:54, and the queue will keep going as
   radio after the album, silently.
5. **The device's audio path is dead: mics feed a constant value, and the
   speaker output is very likely dead with them.** Most likely. The
   network side (Wi-Fi, ESPHome API, Sendspin, sensors, buttons) works;
   the mic stream is a single repeated sample, which by itself explains no
   "Okay Nabu" (the wake word model hears nothing) and the 15 s listen
   ending in "Thank you.". On the Satellite1 both mic capture and speaker
   output pass through the XMOS audio processor (from the product's
   design, not verified on the box), so one stuck audio
   processor or I2S link accounts for both symptoms. Not yet confirmed for
   the speaker side: nothing on the box can measure speaker output.

## Root cause (most likely)

The Satellite1's audio subsystem (XMOS / I2S path) is in a stuck state
after the device's 14-day disappearance from the network, which began
2026-11-20 18:33 UTC, seven hours after a probable firmware change to
v0.2.2-beta.0. The ESP32 side recovered at 20:02:19 today; the audio side
did not. The mic delivers constant 672; the speaker plays nothing although
MA streams and the device reports "playing".

What confirms it: a full cold power cycle (USB-C out at least 10 s), then
"Okay Nabu" on the satellite. If it wakes and plays, the audio path was
wedged. If the next recording is still flat, it is firmware or hardware.

## Fix

Pending; nothing was changed during the investigation. For Drew:

1. Say whether the device was unplugged or power-cycled around 15:02 EST
   today. If it was, the fault survived a reboot, which points at firmware
   or hardware rather than a wedge.
2. Cold power cycle: unplug USB-C at least 10 s, replug. (The HA "Restart
   Sat1" button restarts the ESP32 and may not reset the XMOS; prefer the
   unplug.)
3. Test "Okay Nabu" and a play. A new recording under
   `~/kronk-voice-recordings/ac6dd1f1c8cf1d229cda0f42224a2013/` with more
   than one distinct sample value means the mics are back.
4. If still flat: the firmware is on the beta channel (v0.2.2-beta.0,
   XMOS v1.1.0-beta.1). Options are updating to v0.2.2-beta.1 or moving to
   the stable channel; a firmware change is Drew's call.
5. Separately: the Basement Theater puck has been playing "SEA MONSTER" by
   Jarriot Sudas since 20:23:21. If that was meant for the office, stop it
   there.

## What would have caught it sooner

- An availability alert: a satellite `unavailable` for more than an hour
  should notify (`notify/mobile_app_drew_pixel_11_pro`). This one sat
  unavailable for 14 days and was noticed on 2026-11-29 only in passing.
- A flat-audio check in the voice-run exporter: a recording with one
  distinct sample value (or near-zero variance) is a device fault, not
  speech. It would have flagged the 20:23:31 run at once.
- "Thank you." from a 15 s full-timeout listen is a known Whisper
  silent-input hallucination; it reached the Kronk tier and got a reply.
