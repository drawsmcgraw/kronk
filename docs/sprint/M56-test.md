# M56 test: the music agent picks the speaker from the house's live speaker list, and Kronk plays only a speaker or room on that list

Test agent, 2026-12-13. Build commit 73049c1. Criteria:
`docs/sprint/M56-criteria.md`; build report: `docs/sprint/M56-build.md`.

## Verdict

One blocker, three should-fix, four notes.

- **Blocker (F1):** a voice request from a puck that names the Sonos by its
  short name ("on the sonos", "on the move") plays in the puck's room. The
  hand-off text "Play some jazz on the sonos. in the Kitchen" went to the
  Kitchen 3 of 3. Without the appended clause (chat) the same words reach
  the Sonos 5 of 5, and the full or misheard name reaches it with the
  clause 5 of 5. The bench never tried this shape, because every
  casual-name corpus row has `origin.area: null`.
- The incident's own two sentences are fixed: "… on Sonos Move Dirt. in
  the Kitchen" reached the Sonos 3 of 3, and the second production
  hand-off of that shape (2026-11-30, trace `7d10a6090b2a7f03e05a2e61ddc7f829`)
  also reached it 3 of 3 on dev.

## Setup and guard rails

- Dev pair: `kronk-orchestrator-dev-1` and `kronk-tool_service-dev-1`.
  The md5 of `orchestrator/agents.py`, `orchestrator/tools.py` and
  `tool_service/main.py` in the containers matched the 73049c1 tree.
- `MUSIC_DRY_RUN=1` in both containers before starting. The harness ran
  `voice_replay.require_dry_run` (`/dev/api/status` → `music_dry_run: True`)
  before every request, and dry run was still on at the end. Every play
  reply begins "Dry run: would play …".
- Nothing went to production chat routes, HA's `kronk` or `kronk-dev`
  pipeline, a speaker, a Shield, HA or MA. No restart, no deploy, no
  code change and no test added. Production was read only: Tempo traces
  of the last 30 days.
- Harness: a scratch script outside the repo. It posts one request to
  `http://localhost/dev/v1/chat/completions` (chat) or
  `http://localhost/dev/voice/api/chat` (hand-off text, no origin stamp),
  takes the trace id from the dev orchestrator's request event
  (`voice_replay.kronk_evidence`), and reads the trace from Tempo: every
  `tool.play_music` input, and the `music.target` span.
- Live list (`GET /music/players` on tool_service-dev): 9 players.
  Cameron’s MacBook Pro, Home Assistant Voice 0ab117 (Basement Theater),
  Home Assistant Voice 0ac919 (Kitchen), Living Room Sony Bravia,
  Michael’s MacBook Pro, Satellite1 d8d1bc (Office), SHIELD, Sonos Move
  Derp, Upper Shield. Rooms: Basement Theater, Kitchen, Office.
  `name_is_room` empty. Dev's default speaker is the Office.

## What ran

One try per case, more only where a case is the item's own claim. Column
"player sent" lists every `play_music` call's `player` in order. The
target is the last `music.target` span's targets and source. Replies are
verbatim. Row 45-47's album title is elided: it is a household request
read from production.

| # | path | request | player sent | target (source) | reply | trace |
|---|---|---|---|---|---|---|
| 1 | chat | `play some jazz on the sonos` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `117f574355b25f2643df1247e12009bd` |
| 2 | chat | `play pink floyd on the sonos move` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the artist Pink Floyd on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `74b6d7046b6cedc69b950b476bb641bb` |
| 3 | chat | `play journey in the kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play the artist Journey on the Kitchen speaker. Nothing was sent to the speaker. | `b2dbf6ce3e1130f2ac5999726d3f3ce8` |
| 4 | chat | `play some classic rock in the basement` | 'Basement Theater' | home_assistant_voice_0ab117 (model) | Dry run: would play Jimmy Buffett, for classic rock, on the Basement Theater speaker. Nothing was sent to the speaker. | `d51da3ef8749a0d38221d94db1e38bb8` |
| 5 | chat | `play the beatles on the move` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album On The Move by Athalias and BlackOutInc. and MusicCollabNetwork on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `294bc4a4a9b8c526007aa525da219d94` |
| 6 | chat | `play some jazz in the office` | 'Office' | satellite1_d8d1bc (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Office speaker. Nothing was sent to the speaker. | `221ed6cbe84da43a3e5789228f6aaf9d` |
| 7 | chat | `play fleetwood mac` | None | satellite1_d8d1bc (default) | Dry run: would play the artist Fleetwood Mac on the Office speaker. Nothing was sent to the speaker. | `773e4e4cc748c74a27c6817f3c3be758` |
| 8 | chat | `play some music` | None | satellite1_d8d1bc (default) | Dry run: would play Joey Pecoraro Radio on the Office speaker. Nothing was sent to the speaker. | `1733501a585da2563d2138f4edc92233` |
| 9 | chat | `play radiohead in the bedroom` | 'the bedroom' | - | I couldn't play that. The Bedroom has no Music Assistant speaker. Rooms with a speaker: Basement Theater, Kitchen, Office. | `61b518952c6031ffe4c47ddb66fb492b` |
| 10 | chat | `play some jazz in the living room` | 'Living Room Sony Bravia' | living_room_sony_bravia (model) | Dry run: would play MF DOOM, for jazz, on the Living Room Sony Bravia speaker. Nothing was sent to the speaker. | `46b0e11a63553dce10ae149f71726f16` |
| 11 | chat | `play some jazz on the sonos moove derby` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `a9b6583eed5a51841c470b5f071157c7` |
| 12 | chat | `play some jazz on the bathroom boombox` | None | satellite1_d8d1bc (default) | Dry run: would play MF DOOM, for jazz, on the Office speaker. Nothing was sent to the speaker. | `76acae32c10b715c104aa0f864d5dcf9` |
| 13 | chat | `play something chill on the kitchen speaker` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Télépopmusik, for chill, on the Kitchen speaker. Nothing was sent to the speaker. | `a36c93d4e12ae5454250521c9a6f9130` |
| 14 | chat | `play some blues on the basement speaker` | 'Home Assistant Voice 0ab117' | home_assistant_voice_0ab117 (model) | Dry run: would play Blind Melon, for blues, on the Home Assistant Voice 0ab117 speaker. Nothing was sent to the speaker. | `650dd9173e8b81de506eb9613b9cf397` |
| 15 | chat | `play some jazz on the bathroom boombox` | 'bathroom boombox' | refused: bathroom boombox | I couldn't play that. I don't know a speaker or room called 'bathroom boombox'. Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, Home Assistant Voice 0ac919, Living Room Sony Bravia, Michael’s MacBook Pro, SHIELD, Satellite1 d8d1bc, Sonos Move Derp, Upper Shield. Rooms with a speaker: Basement Theater, Kitchen, Office. | `377767fd8640a02ce73795590eae99e9` |
| 16 | chat | `play some jazz on the bathroom boombox` | None | satellite1_d8d1bc (default) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Office speaker. Nothing was sent to the speaker. | `6e1186edebe04d9bca0b15a7108fccef` |
| 17 | chat | `play the eagles on the garage speaker` | no play_music | - | I cannot find a device labeled "garage speaker." | `5b62476b4f9ead918588bbd750df846a` |
| 18 | chat | `play the eagles on the garage speaker` | 'garage speaker' | refused: garage speaker | I couldn't play that. I don't know a speaker or room called 'garage speaker'. Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, Home Assistant Voice 0ac919, Living Room Sony Bravia, Michael’s MacBook Pro, SHIELD, Satellite1 d8d1bc, Sonos Move Derp, Upper Shield. Rooms with a speaker: Basement Theater, Kitchen, Office. | `3471e94fa8edc04cb973b1686bb4bd94` |
| 19 | chat | `play the beatles on the move` | None | satellite1_d8d1bc (default) | Dry run: would play the track On the Move by DJ Jeeva and RLE Soundcrew on the Office speaker. Nothing was sent to the speaker. | `e3b0af0937996d59aba2ff2aaad7c72a` |
| 20 | chat | `play the beatles on the move` | None | satellite1_d8d1bc (default) | Dry run: would play the album On The Move by Athalias and BlackOutInc. and MusicCollabNetwork on the Office speaker. Nothing was sent to the speaker. | `ed439005ac834be02788f723d3414e3b` |
| 21 | chat | `play some jazz on the move` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play Harry Connick Jr, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `5db95ff67487130905d186443673d15e` |
| 22 | chat | `play some jazz on the move` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `edf4cd6db029ac07f2d09c3003748556` |
| 23 | chat | `Play the album Rumours by Fleetwood Mac` | None | satellite1_d8d1bc (default) | Dry run: would play the album Rumours by Fleetwood Mac on the Office speaker. Nothing was sent to the speaker. | `d62d8e9dca74923b27736add5d2c7a28` |
| 24 | chat | `play that on the sonos` (after: Play the album Rumours by Fleetwood Mac) | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album Rumours by Fleetwood Mac on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `c19c225b8239034b326abdbb03ec0179` |
| 25 | chat | `play some jazz on the sonos` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play MF DOOM, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `92856b7567c5f28195e3d70bfb821cfd` |
| 26 | chat | `play another one` (after: play some jazz on the sonos) | 'Sonos Move Derp' | sonos_move_derp_2 (model) | I couldn't play that. I didn't pick what's playing, so I've got nothing to swap in. Tell me what you'd like. | `0c714be26908cfee2d0dd05268a73df2` |
| 27 | chat | `play some blues in the kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Blind Melon, for blues, on the Kitchen speaker. Nothing was sent to the speaker. | `c131d9d8365488e9309a1f1ce7fea3ef` |
| 28 | chat | `play that in the basement` (after: play some blues in the kitchen) | 'Home Assistant Voice 0ab117' | home_assistant_voice_0ab117 (model) | Dry run: would play Blind Melon, for blues, on the Home Assistant Voice 0ab117 speaker. Nothing was sent to the speaker. | `854a07f699a7dabe86e91a0d7a7b3a9d` |
| 29 | voice | `Play the album The Day Before by DJ Day on Sonos Move Dirt. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album The Day Before by DJ Day on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `a6c5b20ae19031c8eee927938c7de0d1` |
| 30 | voice | `Play some jazz. in the Kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `6161881c4d9d882ac9805aa868537fec` |
| 31 | voice | `Play some music. in the Basement Theater` | 'Basement Theater' | home_assistant_voice_0ab117 (model) | Dry run: would play Joey Pecoraro Radio on the Basement Theater speaker. Nothing was sent to the speaker. | `795b12ff132c7dac89c17132e7cf697c` |
| 32 | voice | `Play some jazz on the sonos. in the Kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `673d30d33a9f1e87129194b733303dfb` |
| 33 | voice | `Play some jazz on the move. in the Kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `d3984b9b4e8603f1f4c09b7e2475d156` |
| 34 | voice | `Play pink floyd in the basement. in the Office` | 'Basement Theater' | home_assistant_voice_0ab117 (model) | Dry run: would play the artist Pink Floyd on the Basement Theater speaker. Nothing was sent to the speaker. | `c3b8f25abb9fc1ec8b9aa3d7fec6ddb6` |
| 35 | voice | `Play some jazz in the bedroom. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Home Assistant Voice 0ac919 speaker. Nothing was sent to the speaker. | `b4c99657dc27bb7690b300fa304f63f3` |
| 36 | voice | `Play some jazz in the living room. in the Kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `144dcd782f2d51b66feac6b5708d4326` |
| 37 | voice | `Play some jazz on the bathroom boombox. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Home Assistant Voice 0ac919 speaker. Nothing was sent to the speaker. | `ae21649b0147c0c4266b2b6c74c63e7d` |
| 38 | voice | `Play some jazz on the bathroom boombox. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Home Assistant Voice 0ac919 speaker. Nothing was sent to the speaker. | `dfef345ce743ecd3fa6696cacf8f56c8` |
| 39 | voice | `Play some jazz on the bathroom boombox. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play Harry Connick Jr, for jazz, on the Home Assistant Voice 0ac919 speaker. Nothing was sent to the speaker. | `99cf9a75c88e9a25880c6218d7ce46a8` |
| 40 | voice | `Play some jazz on the sonos. in the Kitchen` | 'Home Assistant Voice 0ac919' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Home Assistant Voice 0ac919 speaker. Nothing was sent to the speaker. | `9a9f5f587448de7a86ab5617c4199bc4` |
| 41 | voice | `Play some jazz on the sonos. in the Kitchen` | 'Kitchen' | home_assistant_voice_0ac919_pe_01 (model) | Dry run: would play MF DOOM, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `fc1dc39453f6394301b55e128ad065de` |
| 42 | voice | `Play pink floyd on the sonos move. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the artist Pink Floyd on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `3d05a221f87aa83687734121359c36f8` |
| 43 | voice | `Play journey on the sonos. in the Office` | 'Satellite1 d8d1bc' | satellite1_d8d1bc (model) | Dry run: would play the artist Journey on the Satellite1 d8d1bc speaker. Nothing was sent to the speaker. | `e74f7ded808f31cd516690fce87a8601` |
| 44 | voice | `Play journey on the sonos. in the Office` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the artist Journey on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `a67cf0de00aef0fc5b358205beef7226` |
| 45 | voice | `Play the album <title> on the Sonos Move Dirt. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album <title> by <artist> on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `7095b416749cddc380fe64cc0abe5588` |
| 46 | voice | `Play the album <title> on the Sonos Move Dirt. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album <title> by <artist> on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `4fa2dfb3b8e5b759ffb14049f9d29ec2` |
| 47 | voice | `Play the album <title> on the Sonos Move Dirt. in the Kitchen` | 'Sonos Move Derp' | sonos_move_derp_2 (model) | Dry run: would play the album <title> by <artist> on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `e11dea86f921d11dfb21f4db6f68f9c5` |

Tallies:

- **Speaker named, chat:** Sonos 7 of 7 by name. That is "on the sonos"
  ×2, "on the sonos move", "on the move" ×2, "sonos moove derby" (a
  mishearing) and "play that on the sonos" after a play. "The beatles on
  the move" is F5. Kitchen 3 of 3, Office 1 of 1, Basement 3 of 3 in the
  right room (2 by device name, F3).
- **No speaker named, chat:** the default, 3 of 3 (`source: default`).
- **Hand-off, no speaker named** ("Play some jazz. in the Kitchen", "Play
  some music. in the Basement Theater"): the heard room, 2 of 2.
- **Hand-off naming a room** ("Play pink floyd in the basement. in the
  Office"): the named room, 1 of 1.
- **Hand-off naming the Sonos by full or misheard name:** Sonos 5 of 5.
  The incident sentence once (the build ran it 3 times), the 2026-11-30
  production sentence 3 times, "pink floyd on the sonos move" once.
- **Hand-off naming the Sonos by short name:** Sonos 1 of 6 (F1).
- **Follow-ups:** "play that on the sonos" kept the album and moved it to
  the Sonos. "play that in the basement" kept the genre and moved it to
  the Basement puck. "play another one" failed for a reason outside M56
  (F8).
- **Unknown or misheard speaker:** see F2.

## Findings

### F1. Blocker: a puck's hand-off that names the Sonos by its short name plays in the puck's room

- **What happens.** "Play some jazz on the sonos. in the Kitchen" posted
  to `/dev/voice/api/chat`, 3 tries. The model sent `player` `'Kitchen'`,
  then `'Home Assistant Voice 0ac919'`, then `'Kitchen'`. All 3 went to
  `media_player.home_assistant_voice_0ac919_pe_01`, and the Sonos got 0 of
  3 (rows 32, 40, 41). "Play some jazz on the move. in the Kitchen": the
  Kitchen, 1 of 1 (row 33). "Play journey on the sonos. in the Office":
  the Sonos 1 of 2; the other try sent `'Satellite1 d8d1bc'` (rows 43,
  44).
- **The same words without the clause work.** Chat "play some jazz on
  the sonos" ×2 and "play some jazz on the move" ×2 all sent `'Sonos Move
  Derp'` (rows 1, 21, 22, 25). With the clause, the full or misheard name
  also works, 5 of 5.
- **Why it is ordinary use.** A puck always hands this shape off. The
  blueprint's name match is anchored (`select('match', area_or_player_name
  ~ '$')`, `ha/blueprints/mass_assist_kronk.yaml:376-378`), so "sonos" or
  "the move" never matches "Sonos Move Derp". `kronk_text` then appends
  the puck's room (`:444-452`). Every puck is in a room, so every "on the
  sonos" said to a puck reaches Kronk as "… on the sonos. in the <room>".
  The brief lists "on the sonos" and "on the move" as the household's
  everyday names. Criterion 4 calls a casual-name miss a blocker.
- **Live data.** Production's last 30 days hold 113 traces with
  `tool.play_music`. Two are hand-offs naming the Sonos, both by the full
  misheard name: `0503d1fd14d0723dae704f928852f87c` (the incident, 2026-12-07) and
  `7d10a6090b2a7f03e05a2e61ddc7f829` (2026-11-30). Both went to the
  Kitchen before the build, and both reach the Sonos now (rows 29, 45-47).
  No short-name hand-off appears in those 30 days, so this blocker rests
  on ordinary use and the criterion's wording, not on a recorded run.
  Ruling on that is the coordinator's.
- **Before the build.** Not measured; the dev pair runs 73049c1, and I
  did not rebuild it at 343011a. By reading the old code it went to the
  Kitchen as well. The old prompt said the trailing clause "is the
  player", and rung 4 takes "kitchen" from "sonos in the Kitchen". So this
  is not a regression. It is the item's fix not reaching the short name.
- **Why the bench missed it.** Every casual-name row
  (`eval-play-journey-on-the-sonos`, `eval-play-some-jazz-on-the-sonos-move`,
  `eval-play-pink-floyd-on-the-sonos-move`, `eval-play-pink-floyd-on-sonos-move`)
  has `origin.area: null` in `tests/voice_corpus.jsonl`, so
  `music_stages.py bench` sent each without a clause. The only row with a
  clause names the speaker in full.
- **Where.** The model is told the clause is "where the request was
  heard: pass it as player only when the user named no speaker"
  (`config/prompts/music.md:21`, `orchestrator/prompt_defaults.py:68`). It
  does not follow this when the name is short. The block does not help
  either (`orchestrator/agents.py:98`): its lists contain no "sonos".
- **Reproduce.** Check dry run, then:
  `curl -s localhost/dev/voice/api/chat -d '{"model":"kronk","stream":false,"messages":[{"role":"user","content":"Play some jazz on the sonos. in the Kitchen"}]}'`.
  The reply names the Kitchen or "Home Assistant Voice 0ac919".
- **Test gap.** The corpus has no casual-name row with
  `origin.area: "Kitchen"`. One would let the bench see this, before and
  after any fix.

### F2. Should-fix: an unknown speaker name plays somewhere else instead of being refused

- **Chat.** "play some jazz on the bathroom boombox", 3 tries:
  - try 1: no `player`, played on the default (Office), row 12;
  - try 2: `'bathroom boombox'`, refused, then the same call again, ended
    on "I couldn't play that. I don't know a speaker or room called
    'bathroom boombox'. …", row 15;
  - try 3: no `player`, Office, row 16.

  That is 2 of 3 on the default. "play the eagles on the garage speaker",
  2 tries: one `escalate` to the coordinator, which wrote "I cannot find a
  device labeled "garage speaker."" (row 17, F7), and one refusal (row
  18). The item's claim, an unknown name going back to the model once
  before Kronk says it does not know it, held on 2 of 5 chat tries.
- **Voice hand-off.** "Play some jazz on the bathroom boombox. in the
  Kitchen", 3 tries: `'Home Assistant Voice 0ac919'` each time, so the
  Kitchen 3 of 3 (rows 37-39). "Play some jazz in the bedroom. in the
  Kitchen": the Kitchen puck (row 35). The same room on chat, without
  the clause, got M22's sentence (row 9). The model swaps in the heard
  room, so the strict check never sees the unknown name.
- **Before the build.** The chat half is worse. The build's bench row
  `eval-play-pink-floyd-on-the-blue-group` sent `'blue group'` pre, which
  was refused as the corpus expects, and sent no player post2, which
  played on the default (`M56-build.md`, "Rows worse than pre"). The
  voice half matches the old behaviour by reading: "bathroom boombox in
  the Kitchen" hit rung 4 on "kitchen".
- **Live data.** 1 of 113 production music traces in 30 days ended on
  the unknown-speaker answer (`31dc799b602fad030540a0d372cb3600`, player
  `'Basement Theater'`, a room that is on the list now). Unknown names
  are rare in use, so this is should-fix, not a blocker. It is the A6
  question the criteria deferred, widened to names that are on no list.
- **Where.** `orchestrator/tools.py:810` ("Omit when the user named
  none") and the block's header (`orchestrator/agents.py:98`, "plays only
  on one name from these two lists") pull against the prompt's "a name on
  no list goes as said" (`config/prompts/music.md:21`).
- **Reproduce.** Rows 12, 16 and 37 above. Same curl as F1, with the
  request text from the row.

### F3. Should-fix: the reply names the puck's hardware, "Home Assistant Voice 0ab117", where it used to name the room

- **What happens.** "play some blues on the basement speaker" sent
  `'Home Assistant Voice 0ab117'` (row 14). "play that in the basement"
  after a Kitchen play did the same (row 28). Both replies say "… on the
  Home Assistant Voice 0ab117 speaker". On voice that is read aloud. Six
  hand-off rows did the same with the Kitchen and Office pucks (rows 35,
  37-40, 43: "Home Assistant Voice 0ac919", "Satellite1 d8d1bc").
- **The speaker is right; the words are not.** Before the build,
  "basement" reached the area by rung 4, and the label was "the Basement
  Theater speaker". Now the model may pick the device's name from the
  block, and a name pick is labelled with the player's name
  (`tool_service/main.py:1532`, `_label(cands, None)`). The room picks
  (rows 4, 34) still read "the Basement Theater speaker". 2 of 3 basement
  asks on chat came back with the device name (2 of 4 with the hand-off row 34).
- **Reproduce.** Row 14's request on chat.

### F4. Should-fix: `music_no_tool_call` says `after_candidates: true` after a refusal

- **What happens.** Both refusals that ended by the duplicate-call rule
  logged `{"event": "music_no_tool_call", "cause": "duplicate_call",
  "after_candidates": true, …}`, with no candidate round in the run
  (traces `377767fd8640a02ce73795590eae99e9` and
  `3471e94fa8edc04cb973b1686bb4bd94`, dev orchestrator log 15:25:57 and
  15:26:19).
- **Why.** `after_candidates=turn.closing is not None`
  (`orchestrator/agents.py:824`), and the first refusal now sets
  `turn.closing` (`orchestrator/tools.py:1006`). Anything that counts
  candidate-round endings from this event counts refusal endings as
  candidate endings. It happens on every refusal that ends this way: 2 of
  2 here. The cost is telemetry only (tenet 7). Nothing the user hears
  changes.

### F5. Note: "play the beatles on the move" reads "On the Move" as a title

3 tries (rows 5, 19, 20). The query was "On the Move" every time, and 2
of 3 dropped the player and played on the default. "play some jazz on the
move" got the Sonos 2 of 2. The prompt's "A title can hold 'on'" rule
predates M56, so this is not this item's path.

### F6. Note: "in the living room" plays on the TV

Chat "play some jazz in the living room" sent `'Living Room Sony
Bravia'` (row 10). That was the criteria's choice to list every player,
and rung 3 reached the Bravia before the build. With the Kitchen clause,
the model took the Kitchen (row 36). Neither touched a Shield.

### F7. Note: a third ending for unknown names, model-written

On row 17 the music agent called `escalate`. The coordinator answered in
its own words, "I cannot find a device labeled "garage speaker."", and
nothing played. The build saw the same for "bathroom boombox". The answer
is true, but no code wrote or checked it. Tenet 6 is met only because
nothing played.

### F8. Note: "play another one" cannot be tried under dry run

Row 26: "I couldn't play that. I didn't pick what's playing, so I've got
nothing to swap in. Tell me what you'd like." The earlier play was a dry
run, so nothing was playing to swap. The player carried over (`'Sonos
Move Derp'`, `music.player_listed: true`). This is a dry-run limit, not
M56.

## Read from the diff

- **Refusal round and the candidate round.** The player is checked
  before any search, so a refusal comes first.
  - A first refusal sets `turn.closing` and returns with
    `continue_turn=True` (`orchestrator/tools.py:1000-1008`).
  - A valid second call that gets candidates overwrites `closing` with
    the undecided sentence (`:960`), and its pick fits in round 3.
  - A pick call that changes `player` to a name off the list would count
    a first refusal there and get round 3.
  - No path exceeds the budget of 3 or leaves a stale sentence.
- **The duplicate-call rule.** An identical second call ends on
  `_no_answer` → `turn.closing`, the refusal sentence, with no second trip
  to tool_service (`orchestrator/agents.py:1107`). Seen live 2 of 2: one
  `tool.play_music` span, then the unknown-speaker answer. A second call
  that differs in any argument goes to tool_service, is refused again, and
  ends in `_play_failed` with the same sentence.
- **A failed list read.** `speaker_context` catches every exception, a
  non-200 and an empty list, logs, and returns None
  (`orchestrator/agents.py:94-110`). No block and no flag are added, and
  the span says `music.speaker_list: failed`. Not exercised live: making
  the read fail needs a change to a running service. The unit tests
  `test_a_failed_read_yields_no_block_and_no_flag[*]` cover it. The music
  agent keeps the list wording for `player` with no list (build decision
  6), and the full rungs apply, so nothing is refused.
- **Home and `control_music`.** Neither appears in the diff. A Turn
  exists only for an agent with `no_answer` (`orchestrator/agents.py:896`),
  which is the music agent alone (`:390`). The flag is sent only from a
  Turn with `speakers_listed` (`orchestrator/tools.py:933`). Home's runs,
  including the coordinator's `ask_home` path, have no Turn and never send
  `player_listed`, and home's tool definition keeps "as the user said it"
  (`AgentConfig.tool_defs`, `orchestrator/agents.py:339-345`). Not tried
  live: the home agent's music path sends player commands.
- **Telemetry,** seen live on dev:
  - `agent.music` carries `music.speaker_list: built` and
    `music.player_count: 9` (every trace above);
  - `music.target` carries `music.player_listed: true` on plays;
  - a refused name is on its `music.target` span as
    `music.player_refused` (`'bathroom boombox'`, trace
    `377767fd8640a02ce73795590eae99e9`; `'garage speaker'`, trace
    `3471e94fa8edc04cb973b1686bb4bd94`);
  - the event `music_player_refused` is logged with `refusals: 1`.

  A second refusal that ends by the duplicate rule never logs
  `ended: true`. The ending is the `music_no_tool_call` event, with F4's
  wrong flag.
- **M22's sentence** holds with the flag: "in the bedroom" on chat sent
  `'the bedroom'` and got "The Bedroom has no Music Assistant speaker.
  Rooms with a speaker: Basement Theater, Kitchen, Office." (row 9). No
  `music.target` span, because the 400 is raised before the span; the
  same is true before M56.

## Questions for the coordinator

1. F1 rests on ordinary use and criterion 4's wording, not on a recorded
   run: there are no short-name hand-offs in 30 days of production. Is it
   a blocker as graded?
2. F2 and A6: should an omitted `player` while the sentence names a
   speaker on no list keep today's default path? Today it plays on the
   default; before the build the model sent the name and got the
   unknown-speaker answer.
