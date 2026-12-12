# M56 build report: the music agent picks the speaker from the house's live speaker list, and Kronk plays only a speaker or room on that list

Build agent, 2026-12-12. Criteria: `docs/sprint/M56-criteria.md` (at
343011a). Review: `docs/sprint/M56-review.md`. Incident:
`docs/incidents/INVESTIGATION_2026-12-07_sonos_move_played_in_kitchen.md`.
Everything ran on the dev pair with `MUSIC_DRY_RUN=1`, checked before every
bench and before every live request. Nothing went to a speaker, HA or MA
was not restarted or changed, and no Shield got a command.

## What changed

File:line references are to the build commit.

- **tool_service, the list.** `GET /music/players` (`tool_service/main.py:1759`)
  is one read of `_fetch_players`, the HA template `/music` resolves against.
  `speaker_list` (`main.py:1743`) returns every Music Assistant player's
  `name`, `room` and `group` (sorted by name), the `rooms` holding a player
  (sorted), and `name_is_room`, the players whose strict key equals a room's.
  It returns names and rooms only: no state, entity id or volume. Live it
  answers in 7.5 to 12.7 ms (5 reads): 9 players and 3 rooms.
- **tool_service, the strict key.** `strict_key` (`main.py:1402`)
  casefolds, drops straight and curly apostrophes, turns every other
  non-alphanumeric into a space, then strips a leading the/my and a
  trailing speaker(s)/player(s)/room. `music_resolve.room_key` is
  untouched (review B5).
- **tool_service, the check.** `MusicRequest.player_listed` (`main.py:1346`)
  is the flag. `resolve_play_target` (`main.py:1676`) passes
  `strict = player_listed and source == "model"` to `resolve_players`
  (`main.py:1489`). Strict mode runs rung 1 (exact name) and rung 2 (exact
  room) on `strict_key`, then `_no_player_room(..., strict=True)`
  (`main.py:1446`), which matches exactly only and gives M22's sentence.
  Anything else raises `PlayerRefused` (`main.py:1416`, raised at
  `main.py:1569`). Its handler (`main.py:1428`) answers 400 with
  `{"detail": <today's unknown-speaker sentence>, "player_refused": true}`.
  Rungs 3 and 4 and the substring branch are skipped. A missing `player`
  keeps `said_target` → origin → default.
- **orchestrator, the block.** `speaker_context` (`orchestrator/agents.py:109`)
  reads the list with a 1 s timeout (`SPEAKER_LIST_TIMEOUT_S`,
  `agents.py:78`). `speaker_block` (`agents.py:81`) writes it. `run_stream`
  (`agents.py:916`) appends the block to the system text, after the ambient
  facts and the weather slot, for the music agent only and only when the
  run has a `Turn`, then sets `turn.speakers_listed`. A read that fails
  logs `speaker list unavailable; the music agent runs without it: …` and
  adds no block and no flag. The block as it runs live:

  ```
  [Speakers in the house: play_music plays only on one name from these two lists, written exactly as here, with nothing added]
  Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, Home Assistant Voice 0ac919, Living Room Sony Bravia, Michael’s MacBook Pro, Satellite1 d8d1bc, SHIELD, Sonos Move Derp, Upper Shield
  Rooms with a speaker: Basement Theater, Kitchen, Office
  Home Assistant Voice 0ab117 is in the Basement Theater. Home Assistant Voice 0ac919 is in the Kitchen. Satellite1 d8d1bc is in the Office. The others are in no room.
  ```

  A group reads "X is a group in the <room>." and adds the line "A room
  with a group plays on its group." A player whose name is a room's logs a
  warning (`name_is_room`).
- **orchestrator, the flag.** `tools.Turn.speakers_listed` and
  `Turn.refusals` (`orchestrator/tools.py:560`). `_tool_play_music` sends
  `player_listed: true` whenever the run's Turn has the flag
  (`tools.py:934`). That covers the pick call of a candidate round and a
  music run reached through `ask_music`. Home has no Turn, so it never
  sends the flag.
- **orchestrator, the player description.** `PLAYER_FROM_LIST_DESCRIPTION`
  and `with_speaker_list` (`tools.py:810`, `:825`). `AgentConfig.tool_defs`
  swaps it in for the agent with a Turn, i.e. music (`agents.py:344`).
  `TOOL_DEFINITIONS`, and so home, keep "exactly as the user said it".
- **orchestrator, the refusal round.** `tools.py:1000`. A 400 carrying
  `player_refused` in a run with the flag counts a refusal. The first
  returns `[Speaker not on the list: <detail>]` plus `PLAYER_REFUSED_RETRY`
  with `continue_turn=True`, and sets `turn.closing` to `I couldn't play
  that. <detail>`. The second falls to `_play_failed`, which is terminal:
  "I couldn't play that. I don't know a speaker or room called …". The same
  call repeated ends on `turn.closing`, through the duplicate-call rule.
  Other 400s, M22's sentence included, stay terminal at once.
- **Prompt.** `prompt_defaults.PROMPTS["music"]` and `config/prompts/music.md`
  changed together; the header notes the speaker list. The player line:
  "player: the speaker or room the user named, exactly as on the speaker
  list, nothing added; a short or misheard name for a listed speaker is
  that speaker; a name on no list goes as said. A trailing ' in the <room>'
  or ' on the <speaker>' added after the sentence is where the request was
  heard: pass it as player only when the user named no speaker." This is
  review B1 option (a). The prompt is 249 words; the M43 test caps it under
  250.
- **Round budget.** `agent_loop.max_rounds.music` 2 → 3:
  - `config/tuning.yaml:26` (shipped default, with comment);
  - `orchestrator/config_loader.py:161` (the loader default, which
    `test_loader_defaults_equal_the_shipped_files` holds equal to the
    shipped file);
  - `../kronk-config/dev/tuning.yaml:26`, committed there as `acaf8af`.
    Before that the dev file had no `music` line, and the loader default
    of 2 was in effect.

  `scripts/config_reload.sh dev` answered
  `200 {"ok":true,"changed":["tuning.yaml:agent_loop.max_rounds.music: 2 -> 3"],…}`.
  `../kronk-config/prod` was not touched. It has no `music` line either, so
  prod's budget becomes 3 from the code default as soon as the build is
  deployed, whether or not the coordinator adds the line. Order when both
  happen: the player is checked before any search, so a refusal round
  comes first and a candidate round after it (unit test below).
- **Telemetry.** On `agent.music`: `music.speaker_list` (`built` |
  `failed`) and `music.player_count` (`agents.py:946`). On `music.target`:
  `music.player_listed` always, and `music.player_refused` (the name,
  gated by `telemetry.text`) on a refusal. Event `music_player_refused`
  with `refusals`, `ended`, `cause`.
- **Corpus.** `inc-1207-day-before-on-sonos-move-dirt`: "Play the album
  The Day Before by DJ Day on Sonos Move Dirt.", `origin.area: "Kitchen"`,
  expecting `entity:media_player.sonos_move_derp_2`. Not xfail: post2 put
  it on the Sonos. Its MA reads were recorded with
  `scripts/music_snapshot_record.py --path both --id …` (read commands
  only; 3 reads asked, 8 reused). Its live-pin entry was written with
  `KRONK_WRITE_MUSIC_PIN=1`. The rewrite added that row's 55 lines and
  changed no other row: the live `/music` path is unchanged without the
  flag.
- **Docs.** `docs/features/voice-music-control.md`: a new M56 section
  after M47's (how the agent gets the speakers, the check, the refusal
  round, telemetry), the round budget line, and a blog hook. The incident
  doc gets its status and fix lines.

## Decisions the criteria did not make

1. **The flag's name** is `player_listed`, on `/music` and on the span.
2. **Which 400s go back to the model:** only `player_refused`, the
   strict check's unknown name. M22's no-speaker room is terminal at once.
   A second round on it could only pick some other room, and the user
   named that one. The same goes for "matches more than one".
3. **Retry text:** a second call with the same player is the model's way
   out when nothing on the list fits. The duplicate-call rule then ends
   the turn on the refusal, with no third trip to tool_service.
4. **The block's form changed once during the build** (criterion 4,
   below). The first form had one line per player with its room in
   brackets. The model copied whole lines into `player` ("Sonos Move Derp
   (no room)", "Home Assistant Voice 0ab117 (Basement Theater)") on 14 of
   108 bench rows, and the strict check refused them. That included the
   casual-name row "play pink floyd on sonos move", a blocker. The second
   form, committed, puts names alone in lists and rooms in sentences. The
   header and the retry say "with nothing added", and the prompt line
   says "nothing added" and "a name on no list goes as said".
5. **A guard I added and then removed.** The first build ended the turn
   when a call after a refusal dropped `player`, to stop "Sonos Move Dirt
   in the Kitchen" → refused → no player → `said_target` → Kitchen. It
   fired once, on the post2 bench: "We play Justin Johnson Radio on
   Pandora." (player "Pandora", refused, then no player). It refused a
   play that went through before the build. Scope 3 says a missing
   `player` keeps today's path, and the guard was code guessing, so it
   went (`test_a_call_that_drops_the_player_after_a_refusal_keeps_todays_path`).
   A one-row bench of that row after the removal did not reach the music
   agent: the coordinator answered "Playing Justin Johnson Radio on
   Pandora." with no tool call, the row's known open routing miss (its
   corpus xfail). I did not retry it.
6. **The music agent always gets the list wording** for `player`, even on
   a run whose list read failed. Tool definitions are fixed per agent. A
   run without the list gets no flag and keeps every rung, so the wording
   costs nothing there.
7. **`speaker_list` computes `name_is_room` in tool_service**, with the
   one strict key, and the orchestrator's `speaker_block` logs it. No
   second copy of the key lives in the orchestrator.

## Criterion 1: the block (unit)

`tests/test_m56_speaker_list.py`:

- `test_the_block_is_exact_and_sorted`
- `test_the_block_is_the_same_bytes_for_the_same_list_in_any_order`:
  5 shuffles, byte-equal.
- `test_no_group_no_group_line_and_no_room_line`
- `test_a_name_stands_alone_in_its_list`
- `test_the_endpoint_answer_names_rooms_and_groups_only`: a group and
  no-room players; no state and no entity id.
- `test_get_music_players_reads_the_template_once`
- `test_a_name_equal_to_a_room_is_reported_and_logged`: "Office Speaker"
  against the Office room.
- `test_the_music_run_gets_the_block_after_the_facts_and_sends_the_flag`
- `test_a_failed_read_yields_no_block_and_no_flag[failure0]` (connection
  refused) and `[503]`: no block, no `player_listed`, plays as today,
  warning logged.
- `test_home_never_reads_the_list_or_sends_the_flag`
- `test_a_delegated_music_run_gets_the_block_and_the_flag`

## Criterion 2: the check (unit)

- `test_listed_names_and_rooms_play_where_they_name` covers "Sonos Move
  Derp", "sonos move derp", "Sonos Move Derp.", "the Sonos Move Derp
  speaker", "Kitchen", "the office", "Cameron's MacBook Pro" against HA's
  "Cameron’s MacBook Pro", and "Basement Theater.".
- `test_a_room_with_no_speaker_gets_m22s_sentence_not_a_refusal`:
  "Bedroom" → "The Bedroom has no Music Assistant speaker. Rooms with a
  speaker: Basement Theater, Kitchen, Office."
- `test_anything_else_is_refused`: "Sonos Move Dirt", "Sonos Move Dirt in
  the Kitchen", "sonos" and "Bathroom Boombox" each raise `PlayerRefused`.
- `test_music_answers_a_refusal_with_the_marker_and_plays_nothing`: the
  400 with `player_refused`, no HA service call, no MA command. Bedroom's
  400 has no marker.
- `test_without_the_flag_the_substring_rungs_still_apply`
- `test_with_the_flag_a_missing_player_keeps_said_origin_default`
- `test_the_strict_key`
- Without the flag, every existing `resolve_players`, `said_target` and
  `resolve_play_target` test passes unchanged: `tests/test_music_players.py`,
  `tests/test_m47_handoff_room.py` and `tests/test_blueprint_handoff.py`
  were not edited and pass in the full run.

## Criterion 3: the refusal round (unit)

- `test_a_first_refusal_goes_back_to_the_model_and_a_valid_second_call_plays`
- `test_a_second_refusal_ends_the_turn_on_the_unknown_speaker_answer`
- `test_the_same_player_again_ends_on_the_refusal`
- `test_a_call_that_drops_the_player_after_a_refusal_keeps_todays_path`
- `test_a_refusal_then_candidates_fit_the_round_budget`: refusal, then
  undecided, then the pick, in 3 rounds with the shipped budget.
- `test_another_400_is_terminal_at_once`
- `test_home_keeps_the_as_said_wording_and_music_has_the_list_wording`
- `test_the_prompt_says_the_trailing_clause_is_where_it_was_heard`

Existing tests edited, each for a change the criteria order:

- `tests/test_m43_music_agent.py` `test_music_agent_shape`: budget 2 → 3.
- `test_home_menu_has_play_music_without_pick`: the catalog equals the
  music definition before `with_speaker_list` and differs after it.
- `test_an_exhausted_budget_ends_on_the_sentence_with_no_forced_synthesis`:
  a third rejected round.
- The `live_copy` fixture: the new comment text it strips.

## Criterion 9: suite, and the new tests on the pre-build code

`./scripts/run_tests.sh` on the final tree:
`9354 passed, 3 skipped, 64 xfailed, 6 warnings in 238.94s (0:03:58)`.

The new test file, copied into a worktree at 343011a and run there:
`26 failed, 12 passed in 0.90s`. The 12 that pass on the old code are
guards for behaviour that is meant to stay:

- `test_home_never_reads_the_list_or_sends_the_flag`;
- 7 of the 8 listed-name cases, which today's rungs also resolve. The
  curly apostrophe case fails on the old code;
- both no-flag substring cases;
- `test_with_the_flag_a_missing_player_keeps_said_origin_default`;
- `test_another_400_is_terminal_at_once`.

## Criterion 4: before and after (`scripts/music_stages.py bench`)

Pre: `docs/bench/music_stages_2026-12-12_m56-pre.{json,md}`, taken once
at 343011a. Before it, the dev pair was rebuilt and found running HEAD's
code (md5 of every module matched), with dry run on: 107 rows, 3 skipped,
0 overlapped production. The corpus row was appended after the pre run
had started, so it has no pre row; its "before" is the incident trace
`0503d1fd…`, where it went to the Kitchen.

Post, two runs; both are reported:

- `m56-post`: the first block form.
- `m56-post2`: the committed form, still with the guard of decision 5.
  108 rows, 3 skipped, 0 overlapped production.

Per row, the player the model sent on each call and the target, side by
side for all three runs: `docs/bench/music_stages_2026-12-12_m56-players.md`
(read from Tempo).

| | pre | post | post2 |
|---|---|---|---|
| rows | 107 | 108 | 108 |
| target as the corpus expects | 95 | 96 | 103 |
| rows worse than pre | n/a | 6 | 3 |
| rows better than pre | n/a | 6 | 10 |
| refusal rounds (rows) | n/a | 15 | 1 |

**Pass checks, on post2:**

- Casual names: "play journey on the sonos", "play pink floyd on sonos
  move", "play pink floyd on the sonos move" and "play some jazz on the
  sonos move" all played on `media_player.sonos_move_derp_2`, 4 of 4.
  Pre, also 4 of 4. In `m56-post` one of them failed: "Sonos Move Derp (no
  room)" twice. That was decision 4's blocker.
- Unnamed hand-off rows, " in the <room>" appended by the bench: pre 34
  of 36 in their room, post2 36 of 37. The one post2 miss,
  `inc-1121-fatboy-slim-heard-as-two-sentences`, also had no target pre,
  so it is not worse.
- The new row: `'Sonos Move Derp'` on the first call → Sonos (post2). In
  `m56-post`: `'Sonos Move Derp in the Kitchen'`, refused, then `'Sonos
  Move Derp'` → Sonos. The refusal round did what A5 expected.
- **Rows worse than pre on post2 (3):**
  - `eval-play-pink-floyd-on-the-blue-group`: expects "unknown: blue
    group", a refusal. Pre sent `'blue group'`, refused. Post2 sent no
    `player` and played on the dev default (the Office). This is review
    A6 (an omitted `player` while the sentence names a speaker), which
    the criteria defer to this item's numbers; it is the one A6 case in
    post2.
  - `eval-j-envoie-my-youtube-playlist-video-game`: the coordinator made
    no tool call ("Please provide the command you would like me to
    execute…"). A routing miss: the row is xfail for it, and the
    coordinator gets no block. Not M56's path.
  - `eval-we-play-justin-johnson-radio-on-pandora`: the guard of decision
    5, since removed. The spot check after the removal fell to the same
    routing miss as the row above.
- **Rows better (10):** the four "basement voice pe ma" rows (the model
  now picks the Basement Theater or its speaker); both "on Sonos Move
  Dirt." eval rows (k-pop radio, Weird Al); "on the Satellite 1" →
  Satellite1 d8d1bc; `inc-1021-shuffle-old-man-sings-basement`;
  `m14-lookalike-u2`; `inc-1108-anime-pop-wet-basement`.

**Reported, not gated:**

- Rows that name a speaker in the user's own words (corpus `expect.player`
  of `entity:` or `area:`, less `inc-1119-get-a-grit`, whose entity comes
  from the origin) that came back with no `player`:
  - pre 1 of 31: `inc-1021-shuffle-old-man-sings-basement`;
  - post 1 of 32: `inc-1108-anime-pop-wet-basement`;
  - post2 0 of 32.
  - With the "blue group" row counted as naming a speaker: pre 1 of 32,
    post2 1 of 33.
- Refusal rounds:
  - `m56-post`: 15 rows refused, 16 refusals in all; "pink floyd on sonos
    move" was refused twice. 7 then played (each on the room or speaker
    the user meant) and 8 ended on the unknown-speaker sentence. 14 of the
    15 refused names carried the block's bracket; the 15th was the new
    row's "Sonos Move Derp in the Kitchen".
  - `m56-post2`: 1 refusal ("Pandora"), ended by the removed guard.

**Voice replay** (`scripts/voice_replay.py --label m56-post`, final code):
`docs/bench/voice_replay_2026-12-12_144340_m56-post.json`, 174 rows
(the baseline had 173; the new row is the extra one).

```
voice_replay: {'pass': 143, 'xfail': 21, 'skip': 5, 'xpass': 3, 'fail': 2}; executed 75, checked read-only 94; players unchanged (16 checked)
```

The latest baseline, `voice_replay_2026-12-07_115938_m53-check.json`:
pass 140, xfail 22, skip 5, fail 4, xpass 2.

- Failed, post: `inc-1119-get-a-grit-aerosmith-basement` and
  `inc-1204-sea-monster-album-office`, both `[ha.trigger catchall]` (HA's
  read-only trigger check). Both also failed in the baseline.
- The baseline's other two failures (`eval-what-song-is-playing-in-the-kitchen`
  and `m19-hey-ask-kronk-whats-playing`) pass now.
- New xpass: `eval-shuffle-it`.
- The new row `inc-1207-day-before-on-sonos-move-dirt` passes its
  read-only check.
- No regression. The script exits 1 whenever any row fails, and it did
  here.

## Criterion 5: tonight's two, live on dev (dry run)

Each request was checked for dry run before it was sent.

- **Chat**, "Play the album "The Day Before" by DJ day on Sonos Move
  Derp", through `/dev/v1/chat/completions`, 3 tries: `player` `'Sonos
  Move Derp'`, target `media_player.sonos_move_derp_2`, **3 of 3**. Reply
  each time: "Dry run: would play the album The Day Before by DJ Day on the
  Sonos Move Derp speaker. Nothing was sent to the speaker."
- **Hand-off text**, "Play the album The Day Before by DJ Day on Sonos
  Move Dirt. in the Kitchen", posted to `/dev/voice/api/chat` with no
  origin stamp, 3 tries: `player` `'Sonos Move Derp'` on the first call,
  target the Sonos, **3 of 3**; Kitchen 0 of 3; no refusal round needed.
  HA's `kronk-dev` pipeline was not used.
- **Ordinary use, chat path:**
  - "Play the album Modern Times by Bob Dylan": no `player`, `default` →
    the Office (dev's default).
  - "play some jazz in the office": `player` `'Office'` → Office, "Dry
    run: would play Nujabes Radio, for jazz, on the Office speaker."
  - "play that album on the sonos", after "Play the album Kind of Blue by
    Miles Davis" (played on the default): `player` `'Sonos Move Derp'`,
    query `'Kind of Blue'` → the Sonos (review A9).
- **Extra, a name on no list:** "play some jazz on the bathroom boombox"
  made no `play_music` call. The music agent called `escalate` with "I can
  play music, but I cannot play it on the 'bathroom boombox' because it is
  not listed among the available speakers or rooms." The coordinator said
  that. Nothing played. This is the pinned run's escalate path, not the
  refusal round.

## Criterion 6: cost (tenet 12)

The music agent's first LLM call, pre against post2, paired by row
(n = 101 rows with figures in both):

| | pre median | post2 median | paired change, median |
|---|---|---|---|
| input, `llama.prompt_n + llama.cache_n` | 1296 | 1477 | **+181 tokens** (range 177 to 185) |
| `llama.prompt_n` (evaluated) | 14 | 14 | 0 |
| `llama.prompt_ms` | 30 | 30 | 0 |
| `llama.predicted_ms` (decode) | 1424 | 1669 | +95 |
| first call, wall ms | 1551 | 1817 | +103 |
| `agent.music` span, ms | 1926 | 1905 | **−64** |

- The block is about 181 tokens: over the expected 150, under the
  300-token report line. Its prompt cost is nil at the median: the prefix
  survives in a slot between music requests (`prompt_n` 14 both ways).
  Full re-evaluations (`cache_n` < 500) hit 17 of 103 first calls post2,
  16 of 103 pre; `prompt_ms` p90 went from 332 to 385.
- The first call takes 103 ms longer at the median, almost all decode
  (+95 ms). The model writes a `player` on more calls now, with full names
  ("Sonos Move Derp" for "sonos"). The music agent's median time fell
  64 ms, paired, because fewer runs end in a second round or a refusal.
  The first-call figure is just over the "under 100 ms" expectation and
  under the 300 ms report line.
- The first form (`m56-post`) measured +159 tokens; the committed form
  costs 22 more.

## Criterion 7: telemetry

- Live chat request 1 of criterion 5 (trace
  `cb3fda32a90868c2cce7e2ccb4bd1c61`): `agent.music`
  `music.speaker_list: built`, `music.player_count: 9`; `music.target`
  `music.player_listed: true`, `music.targets:
  ["media_player.sonos_move_derp_2"]`, `music.target_source: model`.
- A refused name: the post2 bench row
  `eval-we-play-justin-johnson-radio-on-pandora` (trace
  `786c94e4e79957fb5a7da0c74bd77636`): `music.target`
  `music.player_listed: true`, `music.player_refused: Pandora`,
  `music.target_source: model`, with two `tool.play_music` spans. The
  refusal span is tool_service code, unchanged since that run.

## Criterion 8: docs

`docs/features/voice-music-control.md`, section "The music agent picks
from the house's speaker list (work item M56, 2026-12-12)", the budget
line at the top of the M43 section, and the blog hook. The incident doc
gets its status line and "Built 2026-12-12" fix paragraph.

## Not settled

- **A6, an omitted `player` while the user named a speaker:** on post2,
  one row ("blue group", a speaker that does not exist) played on the
  default instead of being refused; that is 1 of 33 rows that name a
  speaker. The prompt line "a name on no list goes as said" did not stop
  it on that row. The criteria deferred A6 to these numbers; the call is
  the coordinator's.
- **The voice-path history case** (A9) was measured on the chat path
  only, once, as criterion 5 asks.
- **Production's round budget** follows the code default (3) on deploy,
  since `kronk-config/prod/tuning.yaml` has no `music` line. The criteria
  also want the line written there; that is the coordinator's, at
  promotion.
