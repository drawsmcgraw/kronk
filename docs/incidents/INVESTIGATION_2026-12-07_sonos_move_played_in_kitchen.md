# Investigation 2026-12-07: plays named for "Sonos Move Derp" went to the kitchen

Status: cause found; fix built as work item M56 (2026-12-12, on dev; not yet
promoted). No production change made during the investigation.

## Symptom

Drew, 2026-12-07 evening: "I just made several requests to play
specifically on the device named 'Sonos Move Derp', but the music played on
the default speaker which is in the kitchen instead … this was previously
working so we need to find out what happened to cause this regression."

## Timeline (UTC; local is UTC−5)

- 00:44 `media_player.sonos_move_derp` (HA's Sonos integration) goes
  `unavailable`; MA's player `media_player.sonos_move_derp_2` goes
  `unavailable` then `off` (the Move is battery-powered and sleeps).
- 01:15:14 MA reattaches the Sonos (AirPlay and Sendspin bridges).
- 01:16:04 MA: `Speaker Sonos Move Derp could not play
  3c723f738d2644e4a2bc77afe0ccba73@1795831298685486445 and reported
  ERROR_PLAYBACK_FAILED (ERROR_NO_RESOURCE)`. The speaker tried to resume
  its old queue from 11-30 (Kruder & Dorfmeister, "Lovetalk"), two
  playing → idle blips. Not a Kronk request: no Kronk or voice run at that
  minute.
- 01:17:16 voice, kitchen puck (0ac919). Heard: "Play the album The Day
  Before by DJ Day on Sonos Move Dirt." Reply: "Now playing The Day Before
  by DJ Day on the Kitchen speaker." Tier `blueprint_then_kronk`, trace
  `0503d1fd14d0723dae704f928852f87c`.
- 01:18:57 chat (`/message`): "Play the album "The Day Before" by DJ day on
  Sonos Move Derp". Reply: "Now playing The Day Before by DJ Day on the
  Kitchen speaker." Trace `0a90a2c560592c80da3617a603941054`.
- 01:20:02 the Sonos drops off again (`Failed to connect to Sonos player:
  Cannot connect to host 192.168.1.253:1443`).

Only these two requests reached Kronk tonight (orchestrator `request`
events; the voice-run record has one run after 19:30 local).

## Two faults, one per request

### 1. Voice: "Derp" heard as "Dirt", and the hand-off's room wins

- Whisper wrote "Sonos Move **Dirt**". The music blueprint matches a
  player by exact friendly name (`player_entity_id_by_player_name`,
  `ha/blueprints/mass_assist_kronk.yaml`), so "Sonos Move Dirt" matched
  nothing, and the hand-off text fell to its satellite-room rung:
  `Play the album The Day Before by DJ Day on Sonos Move Dirt. in the Kitchen`.
- The music agent put both into `player`: `"player": "Sonos Move Dirt in
  the Kitchen"` (`tool.play_music` span).
- `resolve_players` (`tool_service/main.py:1449`): no exact name, no exact
  room, no substring player name; rung 4, substring room, finds "kitchen"
  inside the string → the Kitchen puck. tool_service logged `(target from
  model)`.

The same thing happened on 2026-11-30 19:42 local: "Play the album Just Like
Fire on the Sonos Move Dirt." → hand-off "… in the Kitchen" → model
`"player": "Kitchen"` → Kitchen puck (trace
`7d10a6090b2a7f03e05a2e61ddc7f829`). This part is not new.

### 2. Chat: the model left the player out, and the fallback needs "the"

- The music agent's `play_music` call had no `player`: `{"artist": "DJ
  Day", "media_type": "album", "query": "The Day Before", "shuffle":
  false}`. 36 completion tokens (other music rounds tonight: 151, 303).
- tool_service's fallback for a missing player (`said_target`, work item
  M47) reads only a trailing `in the <room>` / `on the <player>`; the
  sentence said "on Sonos Move Derp", no "the", so it missed. Then the
  default. tool_service saw the name and said so:
  `music: no player named and none read from the sentence, but it names
  'Sonos Move Derp'; playing on the default
  ['media_player.home_assistant_voice_0ac919_pe_01']`.

## Was it a regression?

No code, prompt or entity change is behind it. Checked:

- **What worked before.** The 11-30 successes (19:42:40, 19:43:37,
  19:44:03 local) all said "on **the** Sonos Move Derp **speaker**", heard
  right, and the model passed `player` each time (`"Sonos Move Derp
  speaker"`, `"Sonos Move Derp"`) → `media_player.sonos_move_derp_2`. The
  11-30 "Dirt" request failed as tonight's did.
- **The model's drop rate has not moved.** The replay row
  `eval-shuffle-the-anime-bangers-playlist-on-sonos` ("Shuffle the anime
  bangers playlist on Sonos Move Derp.", no "the") went through the music
  agent 29 times in Tempo since 2026-11-28; the player was left out twice:
  2026-11-29 09:31 and 2026-12-07 08:28 local, one before 11-30 and one
  after. The 12-07 one is the replay row that rolled grafana back in the
  patch run (leftover #163).
- **Tonight's sentence on dev** (dry-run, 2026-12-07 ~20:40 local): 3 of 3
  passed `player: "Sonos Move Derp"` with no history, and 3 of 3 with the
  production chat's last exchange in front ("What song is playing on the
  kitchen speaker" / "Playing: Concrete by leavv on the Kitchen speaker").
- **Code and prompts since 11-30.** The music prompt is the built-in
  default (no `prompts/music.md` in the live config); `orchestrator/agents.py`
  changed only for devops (M48). `tool_service/main.py`'s target code changed
  only in M47 (2026-12-04), which adds the `said_target` fallback and
  touches nothing when the model names a player.
- **Entities.** MA's player was `media_player.sonos_move_derp_2` on 11-30
  too (the plays went there). HA has two entities named "Sonos Move Derp"
  (`sonos_move_derp`, Sonos integration; `sonos_move_derp_2`, Music
  Assistant); Kronk's player list holds only MA's, so no ambiguity.
- **Availability.** The Sonos was available (idle) at 01:17 and 01:19;
  tool_service's player list held it (the warning names it).

What changed is the wording and the luck: tonight's chat request dropped
"the", which the fallback needs, on a turn where the 4B model left the
player out (about 1 in 15 on the replay row); and the voice request was
misheard, which failed the same way on 11-30.

## Hypotheses ruled out

- A regression in the music prompt, routing or `resolve_players`: none of
  them changed since 11-30 in a way that reaches these requests (above).
- The duplicate friendly name: Kronk lists MA players only.
- The Sonos asleep: it was back at 01:15 and listed.
- The blueprint playing "on Sonos Move Dirt" itself before: the corpus rows
  that expect `ha_local` for "Dirt" are only checked for which trigger
  matches (`method: checked`); the catch-all trigger hands them to Kronk.

## Fix

Work item M56 (`docs/sprint/M56-criteria.md`). A first draft added code
rungs (sentence parsing, a near-name match); Drew redirected it on
2026-12-12: the music agent gets the house's live speaker list with every
request and picks the speaker, and tool_service plays only a speaker or
room on the list. The model had never been told which speakers exist.

Built 2026-12-12 (`docs/sprint/M56-build.md`): the music agent's system text
carries the house's speaker list (`GET /music/players`, read per request);
its `play_music` sends `player_listed`, and tool_service plays only an exact
listed speaker or room on a strict key, refusing anything else; the first
refusal goes back to the model once. "Sonos Move Dirt in the Kitchen" no
longer reaches rung 4. Corpus row `inc-1207-day-before-on-sonos-move-dirt`.
Feature doc: `docs/features/voice-music-control.md`, M56.

## What would have caught it sooner

- tool_service already logs `but it names '<player>'; playing on the
  default`: it knew, and played on the default anyway. A play where the
  sentence names a player and the target is the default should not happen
  silently.
- The replay row's player drop (2 in 29) was read as a flake (leftover
  #163). It was the same fault as tonight's chat request.
- No corpus row executes a misheard player name through the hand-off.
