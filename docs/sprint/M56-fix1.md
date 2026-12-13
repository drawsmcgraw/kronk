# M56 fix round 1: the hand-off's room becomes the heard room, unknown names go as said, rooms spoken by name, refusal endings counted apart

Fix agent, 2026-12-13. Build commit 73049c1; criteria `docs/sprint/M56-criteria.md`
("Test rulings"); findings `docs/sprint/M56-test.md`. Dev pair only, `MUSIC_DRY_RUN=1`,
checked before the first request, before every live request (the harness ran
`voice_replay.require_dry_run`) and after the last. No deploy, tag, HA or MA restart or
change, blueprint change, or command to a Shield or player. Hand-off texts went to
`/dev/voice/api/chat` with no stamp, never through HA's `kronk` or `kronk-dev` pipeline.
Production containers were not touched: `kronk-orchestrator-1` and `kronk-tool_service-1`
stayed "Up 6 days" through both dev rebuilds.

## Verdict

F1 is fixed in the shape the rulings ordered. The model now reads the user's sentence
without the clause. The clause becomes the request's origin, and a fact line says where the
request was heard.

- Live, a short-name hand-off reached the Sonos 5 of 7. It went to the Kitchen 0 of 7.
  Before the fix: Sonos 1 of 6, Kitchen 3 of 3.
- On the bench, the four new casual-name rows reached the Sonos 3 of 3 in both runs.

F2, F3 and F4 are in. One regression came out of my own first bench, and I fixed it in this
round (**Decision 3**). With the room gone from the sentence, the model sent "Pandora" and
"YouTube Music" as the player, and 5 of the 41 touched rows were refused.

Two things are not settled, both A6-class. Each was seen on one try:

- the incident row sent "Sonos Move Dirt" twice and ended refused, 1 of 4 tries in all;
- chat "play some blues on the basement speaker" omitted `player` and played on the default,
  1 of 1.

See "Not settled".

## What changed

### F1: the hand-off's clause becomes the heard room (voice shim only)

- `orchestrator/origin.py:119` `handoff_clause(text, rooms, players)`. It recognises exactly
  what `kronk_text` appends (`ha/blueprints/mass_assist_kronk.yaml:444-452`), at the very end
  of the text, with a non-empty sentence before it:
  - ` in the <room>`, where `<room>` is a room holding a player;
  - ` on the <player>`.

  Names are compared exactly as HA writes them, case included, and the longest wins. It
  returns the sentence and an `Origin`: `area` for the room, `player` for the own player, and
  `clause`, the words taken off (`:51`). `Origin.handoff` (`:54`) is True when a clause was
  taken. `may_hold_clause` (`:113`) is the cheap pre-check. `heard_line` (`:142`) writes the
  fact line.
- `orchestrator/main.py:1340` `_handoff_origin`, called at `:1383`. It runs only on
  `/voice/api/chat`, only when the request has no `[kronk-origin]` stamp, and only when the
  last message is the turn's own words (`said == text`).
  - One read of `GET /music/players` (`agents.speaker_listing`, `orchestrator/agents.py:115`,
    1 s timeout).
  - On a match, `text` (routing and the model) and `said` (`origin.said`, sent to
    tool_service) become the sentence, and the request's origin becomes the heard room.
  - On no match, or a failed read, the text is left untouched.
  - The chat routes `/api/chat` and `/v1/chat/completions`, and `/message`, never reach it.
- `orchestrator/main.py:367`, `:411`. The `request` event and the pipeline trace's input
  keep the text as it arrived (`text + origin.clause`), as M19 keeps a lead-in.
  `voice_replay.kronk_evidence` finds a request by its first 60 characters. Without this, the
  bench and the replay would have lost the trace of every hand-off row.
- `orchestrator/agents.py:132` `speaker_context`. When the request's origin came from a
  clause, it appends one line after the lists, "This request was heard in the Kitchen." (or
  "… heard by the <player>."). The lists keep their bytes. A stamped origin gets no line:
  A1 stands.
- The origin travels to tool_service as the origin has always travelled:
  - `origin_area` for a room, already sent on `/music`, `/music/control`, `/music/rate` and
    `/music/now_playing`;
  - `origin_player` for the own player, on `/music` only (`orchestrator/tools.py:949`).
- `tool_service/main.py:1336` `MusicRequest.origin_player`. `resolve_players` treats it as
  rung 5 (own device) by name when there is no `origin_key` (`:1592`, `_own_by_name` `:1648`,
  on `strict_key`). `_fallback_source` reports it as `origin`.
- Telemetry, for tenet 7:
  - the `origin` event gets `player` and `handoff`;
  - the pipeline span gets `kronk.origin.player` and `kronk.origin.handoff`
    (`orchestrator/telemetry.py:481`).
- The prompt line about a trailing clause is gone from both copies:
  `config/prompts/music.md:21` and `orchestrator/prompt_defaults.py:68`. Neither live config
  has `prompts/music.md`, so dev ran the built-in default.

### F2: the block header and `player` description agree with the prompt

- Block header (`orchestrator/agents.py:98`): "[Speakers in the house: play_music's player is
  one name from these two lists, written exactly as here, with nothing added. A speaker or
  room the user named that is on neither list goes as the user said it, and Kronk will say it
  does not know it]".
- `tools.PLAYER_FROM_LIST_DESCRIPTION` (`orchestrator/tools.py:810`): "… written exactly as
  listed there. A speaker or room the user named that is on neither list: exactly as the user
  said it. Omit only when the user named none."
- No code check for an omitted `player` (A6 stays deferred).

### F3: a name pick of a room's one player is spoken as the room

- `tool_service/main.py:1547`. With the strict flag, a rung-1 pick whose player has a room,
  and is what that room plays on (`_by_area(players, room) == [player]`), is labelled "the
  <room> speaker". Which player plays is unchanged.
- A player that shares its room (another player, or a group) or has no room keeps its name.
  Without the flag (`/music/voice`, home), labels are as before.

### F4: `music_no_tool_call` fields

- `orchestrator/agents.py:845`: `after_candidates = turn.undecided > 0` (a candidate round
  ran), and the new `after_refusal = turn.refusals > 0`.
- Seen live on dev, on the bench row that ended on a repeated refusal:
  `{"event": "music_no_tool_call", "agent": "music", "cause": "duplicate_call",
  "after_candidates": false, "after_refusal": true, …}` (trace
  `16c7570d9cca3a3151449f592e62369d`).

### Beyond the rulings: the services line (Decision 3)

- `tool_service/main.py:1790`. `GET /music/players` also answers `services`: the streaming
  service names from `taste.SERVICE_NAMES` (Pandora, Spotify, YouTube Music; the local
  library entry is left out). That is the table tool_service already reads a named service
  from `said` with (M46).
- `orchestrator/agents.py:110`. The block's last line: "Music services, not speakers:
  Pandora, Spotify, YouTube Music. A service the user named never goes in player; Kronk reads
  it from the sentence."

### Docs

`docs/features/voice-music-control.md`, M56 section:

- the block header;
- the new "The hand-off's room is where it was heard (fix round 1)" item;
- the services line;
- F3's "How the pick is spoken";
- F4's fields;
- the test file and the new corpus rows.

## Decisions

1. **" on the <own player>" maps to the own player, not to a room.** The blueprint writes
   this shape when the satellite's room does not hold exactly its own player:
   - the own player has no room;
   - it shares its room with another player or a group;
   - it sits in another room.

   In each case the blueprint plays the own player alone. A room would play the wrong
   speakers: both players, the group, or the default. So the shim takes the clause off and
   sends the name as `origin_player`, and tool_service plays it through the own-device rung
   by name.

   The fact line reads "This request was heard by the <player>." No satellite in the house
   renders this shape today: each puck is the one player in its room, so every live hand-off
   is " in the <room>". The rendered cases in `tests/test_blueprint_handoff.py` cover all four
   shapes.
2. **A stamp and a clause both present: the stamp wins, and the text is untouched.** A
   hand-off goes through `conversation.process`, which cannot carry a device id, so a request
   that carries a stamp did not come from the blueprint. A trailing "in the Kitchen" on it is
   the user's own words. The clause is not read and the origin is the stamp, exactly as
   before (`test_a_stamp_wins_and_the_text_is_untouched`).
3. **Services named as not speakers.** This was not in the rulings, and I'm stating it here.
   My first bench (`m56-fix1`, below) had 8 of the 41 touched rows miss where post2 had
   played them in the room:
   - 5 named a service and sent it as `player`: 'Pandora' ×2, 'YouTube Music' ×2,
     'YouTube music'. Each was refused and ended on "I don't know a speaker or room called
     'Pandora'".
   - 2 made no `play_music` call. One was a coordinator answer; the other was the music
     agent's escalate, "I cannot access Pandora. …".
   - 1 was `inc-1121-fatboy-slim-heard-as-two-sentences`, which also missed in post2, so it
     is not a regression.

   With the clause, post2's model wrote "Kitchen" and never looked at the service. The model
   had never been told what a service is: the home prompt says "'X on Pandora' means radio",
   the music prompt says nothing. Tenet 5 says to give it the fact. tool_service owns the
   names and already reads a named service from the sentence, so the list comes from there
   (one source). Rerun on all 41 rows (`m56-fix1b`): the 7 rows played in their room, 7 of 7.
   No sentence parsing and no new rung: the strict check is as the build left it.
4. **The request event and the trace keep the text as it arrived** (see F1). Without this,
   every hand-off row's trace is lost to `kronk_evidence`.
5. **Corpus rows** (`tests/voice_corpus.jsonl`, the last four):
   - `m56f1-jazz-on-the-sonos-from-kitchen`: "play some jazz on the sonos", Kitchen;
   - `m56f1-journey-on-the-sonos-from-office`: "play journey on the sonos", Office;
   - `m56f1-jazz-on-the-move-from-kitchen`: "play some jazz on the move", Kitchen;
   - `m56f1-jazz-on-the-bathroom-boombox-from-kitchen`: "play some jazz on the bathroom
     boombox", Kitchen, expecting `unknown:bathroom boombox`.

   The first three expect `entity:media_player.sonos_move_derp_2`. Each carries
   `origin.device`, so the bench appends the clause.

   - **Snapshot reads.** The boombox row's M11 shadow reads were not in the snapshot:
     `test_music_shadow.py::test_live_answer_is_the_pinned_one_with_shadow_on[m56f1-jazz-on-the-bathroom-boombox-from-kitchen]`
     failed on `.missing` in the first full run. I recorded them with
     `scripts/music_snapshot_record.py --path both --id …` (MA reads only, merging): "4
     rows, 8 reads asked, 45 reused, 389 in snapshot". Only the file's `recorded` and `rows`
     header lines changed among existing lines.
   - **Live pins.** Written with `KRONK_WRITE_MUSIC_PIN=1`. No existing pin changed.
   - **The one xfail.** The boombox row carries `xfail.parser`, measured: the M11 sentence
     parser reads 'jazz on the bathroom boombox' as the name and plays on the origin
     (`tests/test_voice_corpus.py`). That is the blueprint's `/music/voice` reading, not the
     music agent's.

   No other row is xfail.

## Tests

`tests/test_m56_fix1.py`: 50 cases, 25 functions.

- **F1, the rendered texts.** `test_the_clause_comes_off_and_is_where_it_was_heard` covers
  all 11 `SHAPES` of `tests/test_blueprint_handoff.py`, rendered from the real blueprint. For
  each it checks:
  - the sentence the model reads;
  - the heard `Origin`;
  - with no `player`, tool_service's target equals the blueprint's `mass_player_entity_id`,
    source `origin`.

  The bare-sentence and named-target shapes are untouched. Related tests:
  - `test_a_title_holding_on_the_keeps_its_words`: Spirit on the Water. in the Kitchen;
  - `test_the_live_shapes`: rows 32/40/41, 43/44, the bench's stand-in, the incident, row 31;
  - `test_anything_else_is_not_the_clause`: eight texts, including the user's own lower-case
    "in the kitchen.";
  - `test_the_longest_room_wins`;
  - `test_the_fact_line`.
- **F1, the shim.**
  - `test_the_voice_shim_takes_the_clause_off_and_sets_the_heard_room`;
  - `test_chat_is_untouched`;
  - `test_a_stamp_wins_and_the_text_is_untouched`;
  - `test_a_failed_list_read_leaves_the_text`;
  - `test_a_text_with_no_clause_reads_nothing`;
  - `test_a_hand_off_end_to_end_on_the_voice_mount`, through the real pipeline: the model's
    user message, the fact line, `/music`'s `origin_area` and `said`, the `request` event's
    text as it arrived, and the `origin` event.
- **F1, the run and tool_service.**
  - `test_the_heard_room_is_one_line_after_the_lists_and_travels_as_the_origin`;
  - `test_the_own_player_travels_as_origin_player`;
  - `test_a_stamped_request_gets_no_fact_line`;
  - `test_a_named_speaker_beats_the_heard_room`;
  - `test_origin_player_is_the_own_device_rung`.
- **F2.** `test_the_block_and_the_player_description_send_an_unlisted_name_as_said`. Also the
  updated `BLOCK`/`HEADER` in `tests/test_m56_speaker_list.py`.
- **Services.** `test_the_services_are_named_as_not_speakers`. Also the endpoint answer in
  `test_the_endpoint_answer_names_rooms_and_groups_only`.
- **F3.**
  - `test_a_name_pick_is_spoken_as_its_room`, 5 cases;
  - `test_a_player_sharing_its_room_keeps_its_name`;
  - `test_without_the_flag_a_name_pick_keeps_its_name`.
- **F4.**
  - `test_a_refusal_ending_is_not_counted_as_a_candidate_ending`;
  - `test_a_candidate_ending_is_not_counted_as_a_refusal`.

Edited in `tests/test_m56_speaker_list.py`, each for a ruled change:

- the block header (F2);
- the endpoint answer (services);
- `test_the_prompt_says_the_trailing_clause_is_where_it_was_heard` became
  `test_the_prompt_reads_the_users_sentence_alone`, because the line went (F1).

**On 73049c1** (the new and edited files copied into a worktree at that commit):

- `tests/test_m56_fix1.py`: `44 failed, 6 passed`. The F1 tests fail on the missing
  `origin.handoff_clause` and `Origin` fields; F2-F4 and the services test fail on their
  assertions. The 6 that pass guard behaviour meant to stay:
  - `test_every_rendered_shape_is_listed`;
  - `test_a_named_speaker_beats_the_heard_room`;
  - two F3 cases whose label was already right (the Sonos with no room; a room pick);
  - `test_a_player_sharing_its_room_keeps_its_name`;
  - `test_without_the_flag_a_name_pick_keeps_its_name`.
- `tests/test_m56_speaker_list.py`: `7 failed, 31 passed`. The 7 are the header, endpoint
  and prompt changes.

**Suite** (`./scripts/run_tests.sh`, final tree): `9427 passed, 3 skipped, 65 xfailed`; see "Suite result".

## Measured once

### Bench (`scripts/music_stages.py bench`, `--id` on the touched rows)

The rows whose shape this touches are the 41 whose bench text carries the hand-off clause
(`bench_text` adds " in the <origin.area>"): the 37 existing hand-off rows and the 4 new
ones. Files:

- `docs/bench/music_stages_2026-12-13_m56-fix1.{json,md}`, before Decision 3;
- `docs/bench/music_stages_2026-12-13_m56-fix1b.{json,md}`, final code;
- `docs/bench/music_stages_2026-12-13_m56-fix1-players.md`: per row, the `player` sent on
  each call and the target, beside post2.

Each run: "41 rows (0 skipped)", dry run on.

| | post2 (build) | fix1 | fix1b (final) |
|---|---|---|---|
| target as the corpus expects, 37 existing rows | 36 | 29 | 36 |
| new rows as expected (3 casual names → Sonos, 1 unknown → refused) | n/a | 4 of 4 | 3 of 4 |
| rows worse than post2 | n/a | 7 | 1 |

**fix1b, row by row against post2:**

- The 36 unnamed or room rows play in their room, now by the origin rung (source `origin`;
  the model sends no `player`) or by the model naming the room.
- `inc-1121-fatboy-slim-heard-as-two-sentences` missed in post2. It played in the Kitchen
  (origin) in fix1b.
- **Worse (1):** `inc-1207-day-before-on-sonos-move-dirt`. The model sent 'Sonos Move Dirt',
  was refused, sent it again, and the turn ended on "I couldn't play that. I don't know a
  speaker or room called 'Sonos Move Dirt'. …" (trace `16c7570d9cca3a3151449f592e62369d`).
  It never played in the Kitchen. In fix1 the same row sent 'Sonos Move Derp' → Sonos. Live,
  3 of 3 reached the Sonos (below).
- **New rows:**
  - the three casual names sent 'Sonos Move Derp' → Sonos, in both runs;
  - the boombox row sent 'bathroom boombox' and was refused in fix1, but sent no `player` in
    fix1b and played in the Kitchen (origin). Live it was refused 3 of 3 (below).

### The test report's F1 reproductions, and rows 29-31, 34-39 (`/dev/voice/api/chat`, no stamp)

Final code. One try each, except where noted. Replies verbatim, truncated at 150 characters.

| # | request | player sent | target (source) | reply | trace |
|---|---|---|---|---|---|
| 32 | `Play some jazz on the sonos. in the Kitchen` | 'Sonos' | - (model) | I couldn't play that. I don't know a speaker or room called 'Sonos'. Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, Home Assistant Voic | `1994d01896bbe33e988bc20721e9b8e1` |
| 40 | `Play some jazz on the sonos. in the Kitchen` | 'Sonos Move Derp' | sonos (model) | Dry run: would play MF DOOM, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `73c925bed2dbacd9ee5e9ebb303d7f8d` |
| 41 | `Play some jazz on the sonos. in the Kitchen` | 'Sonos Move Derp' | sonos (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `d9e730af756e6e30d8a6176d1e7a73ed` |
| 33 | `Play some jazz on the move. in the Kitchen` | 'Sonos Move Derp' | sonos (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `1560b3adb67b5a3f6259429a13e6cd3b` |
| 42 | `Play pink floyd on the sonos move. in the Kitchen` | 'Sonos Move Derp' | sonos (model) | Dry run: would play the artist Pink Floyd on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `6075bb521110dae23842c0c01fad4b58` |
| 43 | `Play journey on the sonos. in the Office` | (none) | office (origin) | Dry run: would play the artist Journey on the Office speaker. Nothing was sent to the speaker. | `922c9798ac375bab7394077f12def235` |
| 44 | `Play journey on the sonos. in the Office` | 'Sonos Move Derp' | sonos (model) | Dry run: would play the artist Journey on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `f5abadc814e1bf7319a1cd491e920013` |
| 29 ×3 | `Play the album The Day Before by DJ Day on Sonos Move Dirt. in the Kitchen` | 'Sonos Move Derp' each time | sonos (model), 3 of 3 | Dry run: would play the album The Day Before by DJ Day on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `bc940bda13efc6b285622c42951c0ae0`, `ee89231939c722acd57deba769b671bc`, `62c71867a280024325dbe33e5e759139` |
| 30 | `Play some jazz. in the Kitchen` | (none) | kitchen (origin) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Kitchen speaker. Nothing was sent to the speaker. | `d70913e5732a8463fa9a092e98e69e95` |
| 31 | `Play some music. in the Basement Theater` | (none) | basement (origin) | Dry run: would play Emancipator on the Basement Theater speaker. Nothing was sent to the speaker. | `525a2b4d442ff6ca1f22f7327181d790` |
| 34 | `Play pink floyd in the basement. in the Office` | 'Basement Theater' | basement (model) | Dry run: would play the artist Pink Floyd on the Basement Theater speaker. Nothing was sent to the speaker. | `be2e579e1c4b6f4a9c123267fbd3c800` |
| 35 | `Play some jazz in the bedroom. in the Kitchen` | 'bedroom' | - | I couldn't play that. The Bedroom has no Music Assistant speaker. Rooms with a speaker: Basement Theater, Kitchen, Office. | `bec0b4fa69438644ea30233c04aa461a` |
| 36 | `Play some jazz in the living room. in the Kitchen` | 'Living Room Sony Bravia' | living_room_sony_bravia (model) | Dry run: would play Kruder & Dorfmeister Radio, for jazz, on the Living Room Sony Bravia speaker. Nothing was sent to the speaker. | `0fa7d27fee9f03b21534950057312a4d` |
| 37 | `Play some jazz on the bathroom boombox. in the Kitchen` | 'bathroom boombox' | - (model) | I couldn't play that. I don't know a speaker or room called 'bathroom boombox'. Speakers: Cameron’s MacBook Pro, Home Assistant Voice 0ab117, Home Ass | `23e92d16e4fb6b66335621bbe1333f71` |
| 38 | (same) | 'bathroom boombox' | - (model) | (same answer) | `2d99b8c81eeebad563c68cac344fcf22` |
| 39 | (same) | 'bathroom boombox' | - (model) | (same answer) | `6e01ca73728d296b6e3a96bf3be0a336` |

**Tallies, live:**

- **Short-name hand-offs** (rows 32, 33, 40-44; 7 tries):
  - the Sonos 5 of 7;
  - the Kitchen 0 of 7;
  - the Office once (row 43, no `player`, so the origin rung played the heard room);
  - refused once (row 32, 'Sonos', then the same call, which ended on the refusal).

  The test report had the Sonos 1 of 6 and the Kitchen 3 of 3 on the same rows less row 42.
  On those 6 the Sonos is now 4 of 6. "Play some jazz on the sonos. in the Kitchen" itself
  reached the Sonos 2 of 3, Kitchen 0 of 3.
- **The incident sentence:** the Sonos 3 of 3.
- **Unnamed hand-offs** (rows 30, 31): the heard room 2 of 2, source `origin`.
- **A named room on a hand-off** (row 34): the named room.
- **An unknown room or speaker on a hand-off** (rows 35, 37-39):
  - the bedroom got M22's sentence (was the Kitchen puck);
  - the bathroom boombox was refused 3 of 3 (was the Kitchen 3 of 3).

  No unknown name played in the heard room.
- **"in the living room"** (row 36): the Bravia, as on chat (test F6, the criteria's choice
  to list every player). With the clause before the fix it was the Kitchen.

### Chat rows 1, 14, 28 (`/dev/v1/chat/completions`), once each

| # | request | player sent | target (source) | reply | trace |
|---|---|---|---|---|---|
| 1 | `play some jazz on the sonos` | 'Sonos Move Derp' | sonos (model) | Dry run: would play MF DOOM, for jazz, on the Sonos Move Derp speaker. Nothing was sent to the speaker. | `813773f4ddb193e8cfb9fd6e86ea3ca4` |
| 14 | `play some blues on the basement speaker` | (none) | office (default) | Dry run: would play Blind Melon, for blues, on the Office speaker. Nothing was sent to the speaker. | `2ca6b5214a992c605c03c73b5b7df721` |
| 28 | `play that in the basement` (after: play some blues in the kitchen) | 'Basement Theater' | basement (model) | Dry run: would play 38 Special, for blues, on the Basement Theater speaker. Nothing was sent to the speaker. | `d1abafd46d73d4a2d1a0a7abc30c4c99` |

- Row 28 is F3's case. The model picked the room this time, so F3's label was not exercised
  live. The unit tests cover it.
- Row 14 is the A6 case below.

### Voice replay (`scripts/voice_replay.py --label m56-fix1`, once)

`docs/bench/voice_replay_2026-12-13_155817_m56-fix1.json`:

```
voice_replay: {'pass': 126, 'xfail': 18, 'skip': 30, 'xpass': 2, 'fail': 2}; executed 50, checked read-only 98; players unchanged (16 checked)
```

The latest baseline is the build's `voice_replay_2026-12-12_144340_m56-post.json`: pass 143,
xfail 21, skip 5, xpass 3, fail 2.

- **Fails:** the same two as the baseline, `inc-1119-get-a-grit-aerosmith-basement` and
  `inc-1204-sea-monster-album-office`, both `[ha.trigger catchall]`.
- **Skips:** 25 rows that passed, xfailed or xpassed in the baseline were skipped. Each
  reason reads "fuzzy local match (…) while a player is active; not executed". A household
  player was playing during the run, and the replay does not execute those rows then. This
  is its own guard, not a result.
- **New rows:** all four `m56f1-*` rows pass their read-only checks.
- **Regression:** no row went from pass to fail.

### Suite

`./scripts/run_tests.sh` on the final tree: `9427 passed, 3 skipped, 65 xfailed, 6 warnings`, quoted in "Suite result" at the end.

## Not settled

1. **An omitted `player` while the user named a speaker** (A6, still deferred), seen in
   this round:
   - chat row 14, "play some blues on the basement speaker", 1 of 1. The build's test run
     sent 'Home Assistant Voice 0ab117' on that row.
   - hand-off row 43, "Play journey on the sonos. in the Office", 1 of 2. Not the Kitchen:
     the heard room.
   - the bench's boombox row in fix1b, 1 of 1, where live tries were refused 3 of 3.

   F2's "Omit only when the user named none" did not stop it. The rulings rule out a code
   check here, since it would need sentence parsing. I can't tell whether the services line
   moved these rates: each is one or two tries. That is the coordinator's call, on more data
   than measure-once gives.
2. **A short name the model copies instead of matching** (row 32). It sent 'Sonos', was
   refused, then sent 'Sonos' again. The duplicate-call rule ended the turn on the refusal,
   and nothing played, as A5 designed. The incident row did the same once on the bench
   ('Sonos Move Dirt' ×2). Live it was 3 of 3 on the Sonos. A refusal round that does not
   change the model's mind ends safely, but on an answer the user did not want.
3. **A user's own trailing "in the <Room>"** on an unstamped voice request, in HA's exact
   case and with no full stop, is read as the clause. This happens when the blueprint's rung
   1 passes the sentence bare because the user named a room. The play lands in that same room
   (the origin rung), but the fact line says the request was heard there. No such text was
   seen; the measured hand-offs all carry the blueprint's own clause.
4. **A history turn's clause.** HA resends earlier turns on the voice path. Only the current
   turn loses its clause; earlier user turns keep theirs. Blueprint hand-offs are single
   `conversation.process` calls, so none was seen.
5. **The cost of the block** grew by the header's added words and the services line. I did
   not measure it: criterion 6's cost check is the build's, and nothing here asks for it
   again. Both lines are in the stable prefix.

## Guard rails kept

- Dev only, dry run on throughout.
- No request to production chat or music routes, HA's pipelines, a player or a Shield.
- MA was asked read commands only, by `music_snapshot_record.py`.
- HA was read, never written: the bench gate's states, the replay's checks and the snapshot
  recorder's players template.
- The dev pair was rebuilt twice with `docker compose --profile dev up -d --build
  tool_service-dev orchestrator-dev`. `orchestrator-dev` depends only on `tool_service-dev`.
  After each rebuild, the md5 of each changed module in the containers matched the tree.
- No live config, `.env` or `./data` edited.
- The scratch harness lives outside the repo:
  `/tmp/claude-1000/s/290961159375/scratchpad/h/`.
- The worktrees at 73049c1 used for the pre-fix runs were removed.

## Suite result

`./scripts/run_tests.sh`, final code:

```
9427 passed, 3 skipped, 65 xfailed, 6 warnings in 278.01s (0:04:38)
```

An earlier full run on this round's code, before the snapshot reads were recorded:
`1 failed, 9425 passed, 3 skipped, 65 xfailed, 6 warnings in 239.71s (0:03:59)`. The failure
was `tests/test_music_shadow.py::test_live_answer_is_the_pinned_one_with_shadow_on[m56f1-jazz-on-the-bathroom-boombox-from-kitchen]`,
on reads missing from the snapshot (Decision 5).
