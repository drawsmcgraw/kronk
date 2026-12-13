# M56 pass criteria: the music agent picks the speaker from the house's live speaker list, and Kronk plays only a speaker or room on that list

Source: Drew, 2026-12-07 evening: "I just made several requests to play
specifically on the device named 'Sonos Move Derp', but the music played on
the default speaker which is in the kitchen instead. Figure out why and add
the work item to the queue to fix it." Investigation:
`docs/incidents/INVESTIGATION_2026-12-07_sonos_move_played_in_kitchen.md`.

Then Drew, 2026-12-12, on the first draft of this item (code rungs that
parse the sentence and near-match a misheard name): "We need to start
moving to a state where more decisions are made by the model and we write
less logic in the code. The intention here is to arm the music agents with
as much precise information as possible, so that way we're not constantly
trying to code around corner cases like this." The first draft (commits
cc97086, 18808aa, 4c99fef) is replaced by this file; tenet 5 in CLAUDE.md
now says facts go to the model and code checks its pick.

Handoff line: the music agent sees every speaker in the house and its
room with each request, picks the speaker itself, and Kronk plays only a
speaker or room on that list, sending an unknown name back to the model
once before it says it does not know it.

Plan doc: this file. **Tier 3** (it changes what the agent loop sends the
music agent, and the voice path's plays): design review (done,
`docs/sprint/M56-review.md`, every blocker taken, see "Review rulings"),
build, test.

## What the investigation found

1. **Voice.** Whisper heard "Sonos Move **Dirt**". The blueprint's
   exact-name match failed and its hand-off appended the satellite's room:
   `… on Sonos Move Dirt. in the Kitchen`. The model sent `player: "Sonos
   Move Dirt in the Kitchen"`; `resolve_players` rung 4 (substring room)
   found "kitchen" → the Kitchen puck. Same on 2026-11-30.
2. **Chat.** "… on Sonos Move Derp": the model sent no `player` (about 2
   in 29 on the replay row of that shape since 11-28); M47's `said_target`
   needs "the"; the default.

The model has never been told which speakers exist. Its whole house
knowledge is the date and home location (`agents.kronk_facts`); the
`player` field says "exactly as the user said it". It could not have
picked "Sonos Move Derp" for "Dirt": it had no list to pick from. The
regression premise did not hold (incident doc).

Measured 2026-12-12 (HA `/api/template`, read-only, the `_PLAYERS_TEMPLATE`
tool_service already renders on every play): 9 Music Assistant players
(Kitchen, Office and Basement Theater pucks; no room: Sonos Move Derp,
SHIELD, Upper Shield, Living Room Sony Bravia, two MacBooks), 5 HA areas,
no sync groups; rendered in 8, 1 and 2 ms. Neither live config has
`prompts/music.md`: both run the built-in default
(`prompt_defaults.PROMPTS["music"]`). The blueprint's hand-off carries no
device id (`conversation.process` cannot; `voice-music-control.md:276`):
the appended `in the <room>` is the only place a hand-off's room travels
(review B1).

## Scope

1. **The house, with every music request.** For the music agent, the
   orchestrator appends a speaker block to the system text after the
   ambient facts, built per request from a live read (precedent: the home
   agent's `weather_context()`). The block lists every Music Assistant
   player by name and room, marks a group player as a group (a room plays
   on its group), and lists the rooms that hold a player. It says nothing
   about where the request came from: no origin line (review A1; the
   hand-off has no origin, and a direct satellite request's omitted
   `player` is the code's origin rungs). No prompt or file holds the list:
   a speaker added in HA or MA reaches the agent on the next request.
2. **The model picks.** The music agent's `play_music` `player` asks for a
   speaker or room from that list, written as listed, and to leave it out
   when the user named none. The music prompt's line about the hand-off's
   trailing `in the <room>`: it is the room the request was heard in; pass
   it as `player` only when the user named no speaker (review B1 option a).
   The home agent keeps today's "as the user said it" wording (review B4).
3. **The code checks, and no longer guesses.** A `play_music` call from a
   run that had the block is checked against the list on a strict key
   (case, a leading "the"/"my", a trailing "speaker"/"player"/"room",
   punctuation including a trailing full stop, and curly against straight
   apostrophes do not matter): an exact player name plays (rung 1); an
   exact room holding a player plays (rung 2); an exact HA area with no
   player gets M22's "has no Music Assistant speaker" sentence; anything
   else is refused. The substring rungs (3 and 4) and the substring branch
   of the no-speaker check do not apply to it. A missing `player` keeps
   today's path (M47's `said_target`, then origin, then default).
4. **A refused name goes back to the model once.** The first refusal in a
   run is returned to the model as a tool result (the refusal text, which
   names the speakers and rooms), and the model calls `play_music` again,
   as the candidate round does (`continue_turn`). A second refusal ends
   the turn with the unknown-speaker answer; nothing plays. A model that
   sent "Sonos Move Dirt" and is told it is not on the list can pick
   "Sonos Move Derp" (review A5).
5. **Callers without the block keep today's behaviour.** The blueprint's
   `/music/voice` parser, `control_music`, the home agent's `play_music`
   and a music run whose list read failed keep every rung of
   `resolve_players` as it is.

## Out of scope

- The blueprint's appended room (`ha/blueprints/mass_assist_kronk.yaml`
  `:444-452`): unchanged, and not redundant: it is the hand-off's only
  carrier of the room until a hand-off carries the device id (M11's
  `rest_command` cutover, `voice-music-control.md:313-315`).
- M47's `said_target`: stays as the backstop for an omitted `player`
  while hand-offs carry no device id.
- An omitted `player` while the sentence names a listed speaker (review
  A6; tool_service already detects it, `music.default_but_said_names`):
  decided on this item's measured omission rate, not built here.
- The speaker block for the home agent (`control_music`, "pause the
  move").
- Whisper's vocabulary prompt on production (dev has one, M13).
- Sentence parsing, near-name matching, or any new guessing rung in
  tool_service.

## Decisions (coordinator)

- **Where the list comes from.** tool_service, one new read endpoint,
  `GET /music/players` (no parameters), built on `_fetch_players`: each
  player's name, room and whether it is a group, and the rooms with a
  player. Names and rooms only: no state, entity id or volume, so the text
  is the same from one request to the next. One HA source of truth for
  which players exist, the one the check uses.
- **Which players.** Every Music Assistant player, the Shields, the TV and
  the MacBooks included: they are reachable by name today through the
  substring rungs ("living room" already reaches the Bravia by rung 3), and
  listing them changes what the model can see, not what the household can
  play. Drew may ask for an exclude list in config later (review A3).
- **When it is read.** Once per music-agent run, before the first LLM
  call, with a timeout of 1 s or less (the build says why). No cache.
- **Placement.** The block goes in the system text after `kronk_facts`
  (stable from request to request; review A1). Same list in, same bytes
  out.
- **A name equal to a room.** Rung 1 (name) wins, as today; the block
  builder logs a warning when a player's strict key equals a room's
  (review A4).
- **The flag.** A field on `tools.Turn` set by the run when the block was
  built; `_tool_play_music` sends it on `/music` (the build names it).
  `Turn` exists only for the music agent, so home never sends it, the pick
  call of a candidate round carries it, and a music run reached through
  `ask_music` gets the block and the flag the same way (review A2).
- **The strict key.** A new key function in tool_service for the strict
  check; `music_resolve.room_key` is shared with the M11 parser and is left
  as it is (review B5).
- **The player description.** `TOOL_DEFINITIONS` keeps today's wording;
  the music agent's tool definitions swap in the list wording, the mirror
  of `without_candidates` for home (review B4).
- **Round budget.** `agent_loop.max_rounds.music` goes from 2 to 3 in the
  shipped default and both live configs (`kronk-config/prod`, `/dev`,
  committed there, `scripts/config_reload.sh dev`), so a refusal round and
  a candidate round both fit. The extra round is spent only on a refusal.
  The build states the order when both happen.
- **A read that fails.** No block, a warning logged, a span attribute
  set, no flag: the run behaves as today. A music request never fails
  because the list could not be read.
- **Prompt text.** The shipped default (`config/prompts/music.md`) and
  the built-in (`orchestrator/prompt_defaults.py`) change together; no
  live config prompt file is added.
- **Telemetry.** The music agent's run span: `music.speaker_list` (built
  | failed) and the player count. The `music.target` span:
  `music.player_listed` (the flag) and, for a refused name, the name. The
  refusal round is visible as a second `tool.play_music` span.
- **Corpus.** "Play the album The Day Before by DJ Day on Sonos Move
  Dirt." goes into `tests/voice_corpus.jsonl` in the build commit with
  `origin.area: "Kitchen"` (so the bench appends the hand-off clause as
  the blueprint did), expect `media_player.sonos_move_derp_2`; marked
  `xfail` with the measured reason only if the post-build bench misses
  it. The chat sentence ("… on Sonos Move Derp") said aloud is an
  exact-name blueprint match, so it is not a voice row; it is criterion
  5's chat check (review A8).
- **Measurement tool.** `scripts/music_stages.py bench`
  (`docs/features/music-measurement.md`), which posts every `play_music`
  corpus row to `/dev/voice/api/chat` as the hand-off would.
  `voice_replay.py` never executes HA-local rows, which most Sonos rows
  are (review B3). The voice replay still runs once after, as the general
  regression check. No pipeline bench: its battery has no music play and
  it clears chat history.

## Review rulings

All six blockers taken: B1 (no origin line; prompt option a; blueprint
clause and M47 stay), B2 (criterion 5's voice half posts the hand-off text
to `/dev/voice/api/chat`; the `kronk-dev` pipeline hands off to production
Kronk), B3 (`music_stages.py bench`), B4 (music-only `player` wording), B5
(strict key drops punctuation), B6 (M22's no-speaker sentence kept).
Advice: A1, A2, A4, A5, A7, A8, A9 taken; A3 decided (list every player);
A6 deferred to this item's numbers.

## Pass criteria

1. **Unit, the block.** For a fixed player list (with a group and a
   player with no room): the text is exact and stable (same list in, same
   bytes out), players sorted; a failed read yields no block and no flag;
   a name equal to a room logs the warning.
2. **Unit, the check.** With the flag: "Sonos Move Derp", "sonos move
   derp", "Sonos Move Derp.", "the Sonos Move Derp speaker", "Kitchen",
   "the office", and "Cameron's MacBook Pro" against HA's "Cameron’s
   MacBook Pro" play where they name; "Bedroom" gets M22's no-speaker
   sentence; "Sonos Move Dirt", "Sonos Move Dirt in the Kitchen", "sonos"
   and "Bathroom Boombox" are refused and play nothing. Without the flag:
   every existing `resolve_players`, `said_target` and
   `resolve_play_target` test passes unchanged.
3. **Unit, the refusal round.** A first refusal returns to the model with
   the refusal text; a valid second call plays; a second refusal ends the
   turn with the unknown-speaker answer and plays nothing; a refusal then
   a candidate answer both fit the round budget. The home agent's tool
   definition keeps today's `player` wording, the music agent's has the
   list wording.
4. **Before and after, measured once.** `scripts/music_stages.py bench`
   labelled `m56-pre` on the dev pair at the pre-build commit, `m56-post`
   after. For every row: the `player` the model sent on each call and the
   target, side by side. Pass: no row's target gets worse; the casual names
   in the corpus ("play journey on the sonos", "play pink floyd on the
   sonos move", "play some jazz on the sonos move") play on the Sonos
   (ordinary use; a miss is a blocker); unnamed hand-off rows ("… in the
   Kitchen") still play in their room. Reported, not gated: how many rows
   that name a speaker in the user's own words (the appended clause does
   not count) came back with no `player`, pre and post; how many refusal
   rounds ran and how they ended. Then `scripts/voice_replay.py --label
   m56-post` once, no regression against the latest baseline in
   `docs/bench/`.
5. **Tonight's two, live on dev (dry-run).** The chat sentence ("Play the
   album "The Day Before" by DJ day on Sonos Move Derp") through
   `/dev/v1/chat/completions`, 3 tries: the Sonos 3 of 3. The hand-off's
   exact text ("Play the album The Day Before by DJ Day on Sonos Move
   Dirt. in the Kitchen") posted to `/dev/voice/api/chat` with no origin
   stamp, 3 tries: never the Kitchen speaker; how many reached the Sonos
   reported. Never through HA's `kronk-dev` pipeline (it hands off to
   production Kronk, which plays). Then, ordinary use on the chat path: a
   play with no speaker; a play "in the office"; "play that album on the
   sonos" after a play (review A9).
6. **Cost (tenet 12).** From the bench's music-agent first calls, pre and
   post: the block's size as the change in `llama.prompt_n +
   llama.cache_n`, and its cost as `llama.prompt_n` and `llama.prompt_ms`
   (whether the prefix survives in a slot between music requests is
   measured, not assumed); the music agent's median time. Expected: about
   150 tokens of input, under 100 ms median added. Over 300 tokens or
   300 ms is reported to Drew before promotion.
7. **Telemetry.** One dev request's spans carry `music.speaker_list`,
   the player count and `music.player_listed`; a refused name is on its
   `music.target` span.
8. **Docs.** `docs/features/voice-music-control.md`: how the agent gets
   the speakers, how its pick is checked, the refusal round; the incident
   doc gets the fix line.
9. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   pre-build code.

## Wall-clock waits

None named. A bench run and the voice replay take about 5 minutes each;
the suite about 4.

## Test rulings (coordinator, 2026-12-13, on `docs/sprint/M56-test.md`)

- **F1, blocker, upheld.** "on the sonos" / "on the move" said to a puck
  is ordinary use (the corpus's casual-name rows come from household
  requests), and it is the incident's class: a named speaker losing to
  the hand-off's room. Fix, within tenet 5 (facts, not instructions): on
  the voice shim only, the orchestrator recognises the blueprint's own
  appended clause, the exact shapes `kronk_text` renders
  (`ha/blueprints/mass_assist_kronk.yaml:444-452`: ` in the <room>` with
  `<room>` an HA area holding a player, or ` on the <the satellite's own
  player's name>`, at the very end of the text), takes it off the user's
  sentence, and makes it the request's heard room: the origin area for
  this request, so tool_service's origin rungs play there when the model
  names no speaker. The model sees the user's sentence alone plus one
  fact line in the speaker block ("This request was heard in the
  <room>."); that line comes after the lists so the stable part of the
  block keeps its bytes. Chat and every other transport are untouched. A
  text with no such clause is untouched. The prompt's trailing-clause line
  goes. `tests/test_blueprint_handoff.py`'s rendered texts are the cases.
- **F2, should-fix, partly in this round.** The block's header ("plays
  only on one name from these two lists") and the `player` description
  ("Omit when the user named none") pull the model toward omitting an
  unlisted name rather than sending it. Make them agree with the prompt:
  a speaker or room the user named that is on neither list is passed as
  said, and Kronk will say it does not know it. No code check for an
  omitted `player` (A6 stays deferred: it would need sentence parsing).
- **F3, should-fix, in this round.** A pick by a player's name, where the
  player has a room, is spoken as the room ("the Basement Theater
  speaker"), as before the build. Presentation only; which player plays
  is unchanged.
- **F4, should-fix, in this round.** `music_no_tool_call`'s
  `after_candidates` is true only after a candidate round; a refusal
  ending says so in its own field.
- **F5-F8, notes.** No action in M56. F7 (the music agent's `escalate`
  answering an unknown speaker in model words) is a leftover.
- **Measurement.** Measure once still holds: the fix re-runs the bench on
  the rows it adds and the rows whose shape it touches (`--id`), not the
  whole corpus, plus the suite and one voice replay.
