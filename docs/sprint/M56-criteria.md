# M56 pass criteria: a play that names a speaker goes to that speaker, even when the model leaves it out, and a speaker Kronk cannot place is said, not played in the room

Source: Drew, 2026-12-07 evening: "I just made several requests to play
specifically on the device named 'Sonos Move Derp', but the music played on
the default speaker which is in the kitchen instead. Figure out why and add
the work item to the queue to fix it. Also know that this was previously
working so we need to find out what happened to cause this regression."
Investigation: `docs/incidents/INVESTIGATION_2026-12-07_sonos_move_played_in_kitchen.md`.

Handoff line: a play that names a speaker goes to that speaker when the
model leaves the player out, and a speaker Kronk cannot place (a misheard
name among them) is answered as unknown instead of played in the
satellite's room.

Plan doc: this file. **Tier 2**, as M47 was: target resolution in
tool_service's play path; no routing, shim, agent-loop, prompt, blueprint
or HA change. Not large by WORKFLOW.md step 3, so no design review. One
build agent, one test agent, one fix round by default.

## What the investigation found (coordinator, 2026-12-07)

Two requests reached Kronk; each failed a different way (full detail and
traces in the incident doc):

1. **Voice (01:17 UTC, kitchen puck).** Whisper heard "on Sonos Move
   **Dirt**". The blueprint's exact-name match failed, so the hand-off
   appended the satellite's room: `… on Sonos Move Dirt. in the Kitchen`.
   The model sent `player: "Sonos Move Dirt in the Kitchen"`;
   `resolve_players` rung 4 (substring room) found "kitchen" → Kitchen
   puck. Identical on 2026-11-30 19:42 local (model sent `player:
   "Kitchen"`). Not new.
2. **Chat (01:18 UTC).** "… on Sonos Move Derp" (no "the"). The model sent
   no `player` (about 2 in 29 on the replay row of the same shape since
   11-28; 0 of 6 on dev tonight). `said_target` (M47) reads only `in the
   <room>` / `on the <player>`, so it missed, and the play went to the
   default while tool_service logged that the sentence named the Sonos.

**The regression premise does not hold.** No code, prompt, routing or
entity change since the 11-30 successes reaches these requests; those
successes said "on **the** Sonos Move Derp speaker", which the model and
the fallback both handle. The 11-30 "Dirt" request failed the same way.
Reported to Drew with the evidence; the fix stands either way.

## Scope

1. **No player from the model, and the sentence ends naming one.**
   `said_target` accepts the trailing clause with or without "the" and with
   a trailing "speaker" (`on Sonos Move Derp`, `on the Sonos Move Derp
   speaker`, `in office`). The rest of M47's rule stands: only a trailing
   clause, tried from the right, and only when its words are exactly a
   player's name or a room holding a player.
2. **A named speaker beats the hand-off's room.** The blueprint appends
   `in the <room>` (or `on the <own player>`) only as the satellite's
   fallback. When the sentence before that clause names a target of its
   own (`… on [the] <words>`) that resolves to a player (exactly or by
   substring), the play goes there, whether
   the model sent the room, the named words, both run together (`Sonos Move
   Dirt in the Kitchen`), or nothing.
   A `player` from the model that is exactly a player's name, other than
   the hand-off's own room or player, is the model's pick and stands: the
   sentence's clause never overrides it (a model that reads "Dirt" as the
   Sonos is right, and the next item gives it the speaker list to do so).
3. **A named speaker Kronk cannot place is not played in the room.** When
   the sentence names a target (scope 2's clause) that no rung resolves,
   the answer is the existing unknown-speaker text ("I don't know a speaker
   or room called '<words>'. Speakers: … Rooms with a speaker: …"), not a
   play on the hand-off's room or the default.

## Out of scope

- **A near-name rung for a misheard word** ("Sonos Move Dirt" → "Sonos
  Move Derp"). Cut by Drew, 2026-12-12: code written around one Whisper
  mistake. A misheard name gets scope 3's unknown-speaker answer; the
  source fixes are Whisper's vocabulary prompt on production and the music
  agent seeing the house's speakers (proposed as the next item).

- The blueprint (`ha/blueprints/mass_assist_kronk.yaml`): unchanged. Its
  room append is right for a title split ("Spirit on the Water"); Kronk
  tells the cases apart.
- Whisper's vocabulary prompt on production (dev has one, M13): Drew's
  call, not this item.
- The music prompt and `play_music`'s schema.
- The duplicate HA entity names (`sonos_move_derp`, `sonos_move_derp_2`):
  Kronk lists MA players only.
- Fuzzy matching of rooms, or of anything but a named target clause.

## Decisions (coordinator)

- **Where.** `tool_service/main.py`: `said_target` and
  `resolve_play_target` (scope 2 and 3); `resolve_players` keeps its rungs. The build may add a helper that
  splits `said` into the user's sentence and the hand-off clause; it is
  written against the blueprint's `kronk_text` (`mass_assist_kronk.yaml`
  `:444-452`) and tested with the texts that template renders
  (`tests/test_blueprint_handoff.py`).
- **Which named target counts (scope 2, 3).** The last `(on|in) [the]
  <words>` clause of the user's sentence, the hand-off clause removed,
  where `<words>` run to the end of the sentence (trailing punctuation and
  "speaker" dropped). A title that holds "on" or "in" ("Spirit on the
  Water", "Dancing in the Dark") is the risk: such a clause counts as a
  named target only when it resolves (scope 2) or when the blueprint's
  hand-off says the sentence named something it could not resolve (the
  room was appended after a sentence ending in `on|in [the] <words>`).
  Plain chat with an unresolved trailing clause and no player keeps
  today's behaviour (default, with the existing warning), so "play Spirit
  on the Water" still plays.
- **Telemetry.** The `music.target` span records which rung picked the
  target (`music.target_rung`: exact, room, substring, said, origin,
  default, …) and, when
  a hand-off room was set aside for a named target, `music.handoff_room_set_aside`.
- **Corpus.** Tonight's two utterances go into `tests/voice_corpus.jsonl`
  in the build commit (CLAUDE.md, Incidents): "Play the album The Day
  Before by DJ Day on Sonos Move Dirt." (voice, executed through the
  hand-off, expect `media_player.sonos_move_derp_2`, marked `xfail`: the
  mishear is answered as an unknown speaker until the source is fixed) and
  "Play the album The Day Before by DJ day on Sonos Move Derp" (expect
  the Sonos; passes).

## Pass criteria

1. **Unit, said_target.** `on Sonos Move Derp`, `on the Sonos Move Derp
   speaker`, `in office`, `in the Office.` resolve; `Spirit on the Water`,
   `Dancing in the Dark`, `Kitchen Sink` (no clause) do not.
2. **Unit, the two failures.** With `said` = `Play the album The Day Before
   by DJ Day on Sonos Move Dirt. in the Kitchen` and the model's `player`
   each of `Sonos Move Dirt in the Kitchen`, `Kitchen`, `Sonos Move Dirt`
   and none, the answer is the unknown-speaker text naming 'Sonos Move
   Dirt' and nothing plays (never the Kitchen); with `player` = `Sonos
   Move Derp`, the Sonos. The same sentence with
   "Derp" and each of those players (with "Dirt" read as "Derp") plays on
   `media_player.sonos_move_derp_2`. With `said` = `Play the album "The
   Day Before" by DJ day on Sonos Move Derp` and no player, the Sonos.
3. **Unit, unknown speaker.** `… on the Bathroom Boombox. in the Kitchen`
   (no such player or room) is answered with the unknown-speaker text and
   plays nothing.
4. **Unit, nothing else moves.** Every existing test of `resolve_players`,
   `said_target` and `resolve_play_target` passes unchanged; M47's office
   hand-off (`… by Joey Pecoraro. in the Office`, no player) still plays in
   the Office; "Play the song Spirit on the Water by Bob Dylan. in the
   Kitchen" still plays in the Kitchen.
5. **Live on dev (test agent, dry-run).** Tonight's chat sentence through
   `/dev/v1/chat/completions`, 3 tries, and the voice sentence through the
   `kronk-dev` pipeline (the hand-off path) said with "Derp", 3 tries: each
   `would play … on the Sonos Move Derp speaker`. Then the voice replay
   (`scripts/voice_replay.py --label m56-e2e`) with no regression against
   the latest baseline in `docs/bench/`. The "Dirt" voice sentence, once:
   the unknown-speaker answer, nothing plays. Ordinary use first: a play with
   no room from a satellite, a play "in the office", "play that album on
   the sonos" after a play.
6. **Telemetry.** One dev request's `music.target` span carries
   `music.target_rung` (`said` for the chat sentence), and the "Dirt"
   sentence's carries `music.handoff_room_set_aside`.
7. **Docs.** `docs/features/voice-music-control.md` says how a named
   speaker and an unknown one (a misheard one among them) are handled;
   the incident doc gets the fix line.
8. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   code before the build.

## Wall-clock waits

None named. The voice replay takes about 3 minutes; the suite about 4.
