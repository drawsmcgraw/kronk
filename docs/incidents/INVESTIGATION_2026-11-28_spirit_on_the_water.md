# Investigation 2026-11-28: "Spirit on the Water" played a Castlevania track

## Symptom

07:25 local, kitchen Voice PE. "Play the song Spirit on the Water by Bob
Dylan." (transcribed correctly, twice, 8.7 s apart; the second run is
marked `near_repeat`). Both answered "Spirit playing in the Kitchen" and
played "12 Door of Holy Spirits.mp3" (Castlevania, Symphony of the Night,
`library://track/4273`). Drew then asked for the album Modern Times and
skipped to the track.

## Timeline (UTC)

- 12:25:00 run `01M8H1VC26VWSQKNEVR6YNQ67V`, tier `blueprint`.
- 12:25:05 player `playing` "Door of Holy Spirits"; 12:25:11 `idle`.
- 12:25:14 run `01M8H1VSJ9FF986NRF2NGYCVB3`, same sentence, same result
  (blueprint run `c69224d1f0efb16428e227230dab7ad3`).
- 12:25:19 `playing` the same track; 12:25:26 `idle`.
- 12:25:41 "Play the album Modern Times by Bob Dylan." →
  `blueprint_then_kronk`, Kronk trace `4191b3a4fa0da66bf873556db58c61f0`,
  plays the album. 12:26:00 "skip".

## Root cause

The blueprint's track sentence is
`(shuffle|play|listen to) [the ](track|song) {media_name} [by [the ](artist|band|group) {artist}] [(in|on|using) [the ]{area_or_player_name}] …`.
HA's matcher took `media_name: "Spirit"`, `area_or_player_name: "Water by
Bob Dylan"`, `artist` empty (blueprint trace). No player or area matched
"Water by Bob Dylan", and the blueprint does not treat an unmatched target
as a miss: it fell to the satellite's own player. MA got `media_id:
"Spirit"`, `media_type: track`, no artist; no library track is named
exactly "Spirit", so MA's search played its first hit and reported
success. The track exists: `library://track/4105` "Spirit On The Water",
Bob Dylan, Modern Times.

Any title holding " on ", " in " or " using " after "play the song" can
split this way.

## Not explained

Both "Door of Holy Spirits" plays went `idle` about 6 s after starting (MA
log: "Clearing active output protocol"). The first lines up with the
second wake; the second does not line up with any voice run.

## Fix

Not a blueprint sentence fix (Drew, 2026-11-28: corner cases forever).
Every play goes to the model: `docs/plans/MUSIC_ONE_PATH_PLAN.md`, work
items M42–M44. The utterance joins `tests/voice_corpus.jsonl` in M43's
build.

Built in M43 (2026-11-28, `docs/sprint/M43-build.md`): the music agent
reads the sentence and calls `play_music` with query "Spirit on the
Water", artist "Bob Dylan"; blueprint change 16 hands track and album
sentences to Kronk once `kronk_plans_types` is set at promotion, and its
rung 1 now ignores a target that resolved to nothing, so the kitchen's
hand-off ends "in the Kitchen". Corpus row
`inc-1128-spirit-on-the-water-kitchen`. On dev the hand-off text dry-ran
`library://track/4105`, "Spirit On The Water" by Bob Dylan, on the Kitchen
speaker (trace `e98f8016c46acba2fd3c6a83c31bcb24`).

## What would have caught it sooner

A played-vs-asked check on every play (M42), and corpus rows for titles
holding a preposition.
