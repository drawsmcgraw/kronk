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

Handoff line: the music agent sees every speaker in the house, its room
and where the request was heard, picks the speaker itself, and Kronk plays
only a speaker or room on that list or says it does not know it.

Plan doc: this file. **Tier 3** (it changes what the agent loop sends the
music agent, and the voice path's plays): design review, build, test.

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
tool_service already renders on every play): 9 Music Assistant players,
5 HA areas, 3 rooms holding a player; rendered in 8, 1 and 2 ms. Neither
live config (`kronk-config/prod`, `kronk-config/dev`) has
`prompts/music.md`: both run the built-in default
(`prompt_defaults.PROMPTS["music"]`).

## Scope

1. **The house, with every music request.** For the music agent, the
   orchestrator appends a speaker block to the system text after the
   ambient facts, built per request from a live read (precedent: the home
   agent's `weather_context()`, `orchestrator/agents.py` near "if
   agent.name == \"home\""). The block lists every Music Assistant player
   by its name and room, the rooms that hold a player, and where this
   request was heard (the origin's room; for a request with no origin,
   that it was typed and plays on the default speaker). No prompt or file
   holds the list: a speaker added in HA or MA reaches the agent on the
   next request.
2. **The model picks.** `play_music`'s `player` asks for a speaker or room
   from that list, written as listed, and to leave it out when the user
   named none. The music prompt's line about the hand-off's trailing
   `in the <room>` says it is where the request was heard, not a speaker
   the user named.
3. **The code checks, and no longer guesses.** A `play_music` call from a
   run that had the block is checked against the list: an exact speaker
   name or room (after `_norm`, so case, "the" and "speaker" do not
   matter) plays; anything else is answered with the existing
   unknown-speaker text and plays nothing. The substring rungs (3 and 4)
   do not apply to it. A missing `player` keeps today's path (M47's
   `said_target`, then origin, then default).
4. **Callers without the block keep today's behaviour.** The blueprint's
   `/music/voice` parser, `control_music`, the home agent's `play_music`
   and a music run whose list read failed keep every rung of
   `resolve_players` as it is.

## Out of scope

- The blueprint's appended room (`ha/blueprints/mass_assist_kronk.yaml`
  `:444-452`): unchanged. Once the model is told where it was asked, the
  appended clause is redundant; dropping it is an HA change for a later
  item, after this one's numbers.
- The speaker block for the home agent (`control_music`, "pause the
  move"): a follow-up once this item's numbers are in.
- M47's `said_target`: kept. Whether it goes is decided on this item's
  measured omission rate (see Pass criteria 4).
- Whisper's vocabulary prompt on production (dev has one, M13).
- Sentence parsing, near-name matching, or any new rung in tool_service.

## Decisions (coordinator)

- **Where the list comes from.** tool_service, one new read endpoint,
  `GET /music/players` (`origin_device` optional query), built on
  `_fetch_players`: each player's name and room, the rooms with a player,
  the origin's room. Names and rooms only: no state, entity id or volume,
  so the text is the same from one request to the next and llama.cpp's
  prompt cache keeps it. One HA source of truth for "which players exist",
  the same one `resolve_players` checks against.
- **When it is read.** Once per music-agent run, before the first LLM
  call, with a short timeout (the build picks it, 1 s or less, and says
  why). No cache: the render is a few milliseconds.
- **The block's form.** Plain lines, players sorted by name, a header
  that says it is live. The build writes it; the review may propose a
  form. A player with no room is listed as such.
- **How tool_service knows the run had the list.** The orchestrator's
  `play_music` sends a flag on `/music` (the build names it) only from a
  run whose block was built. No flag, no change.
- **A read that fails.** No block, a warning logged, a span attribute
  set, no flag: the run behaves as today. A music request never fails
  because the list could not be read.
- **Prompt text.** The shipped default (`config/prompts/music.md`) and
  the built-in (`orchestrator/prompt_defaults.py`) change together; no
  live config file is added. The `player` schema description in
  `orchestrator/tools.py` changes with them.
- **Telemetry.** The music agent's run span records whether the block
  was built (`music.speaker_list`: built | failed) and how many players it
  held; the `music.target` span records `music.player_listed` (the flag)
  and, for a refused name, the name refused.
- **Corpus.** Tonight's two utterances go into `tests/voice_corpus.jsonl`
  in the build commit: "Play the album The Day Before by DJ Day on Sonos
  Move Dirt." (voice, through the hand-off, expect
  `media_player.sonos_move_derp_2`) and "Play the album The Day Before by
  DJ day on Sonos Move Derp" (expect the same). Either is marked `xfail`
  with the measured reason only if the post-build replay shows it fails.
- **No pipeline bench.** Its battery has no music play and it clears chat
  history; the voice replay is this item's before and after.

## Pass criteria

1. **Unit, the block.** For a fixed player list: the text is exact and
   stable (same list in, same bytes out), players sorted, the origin's
   room stated, the typed case stated; a failed read yields no block and
   no flag.
2. **Unit, the check.** With the flag: "Sonos Move Derp", "sonos move
   derp", "the Sonos Move Derp speaker", "Kitchen", "the office" play
   where they name; "Sonos Move Dirt", "Sonos Move Dirt in the Kitchen",
   "sonos" and "Bathroom Boombox" get the unknown-speaker text and play
   nothing. Without the flag: every existing `resolve_players`,
   `said_target` and `resolve_play_target` test passes unchanged.
3. **Before and after, measured once.** `scripts/voice_replay.py --label
   m56-pre` on the dev pair at the pre-build commit, then `--label
   m56-post` after. For every music row: the `player` the model sent and
   the target, side by side, from the replay's records and the
   `tool.play_music` spans. Pass: no row's target gets worse; the casual
   names already in the corpus ("play journey on the sonos", "play pink
   floyd on the sonos move", "play some jazz on the sonos move") still
   play on the Sonos (ordinary use; a miss here is a blocker).
4. **The model's omission rate.** From the same two replays: how many
   music rows that name a speaker came back with no `player`, pre and
   post. Reported, not gated; it decides M47's fallback later.
5. **Tonight's two, live on dev (dry-run).** The chat sentence through
   `/dev/v1/chat/completions`, 3 tries; the voice sentence through the
   `kronk-dev` pipeline (the hand-off path, "Dirt"), 3 tries. Pass: the
   chat sentence plays on the Sonos 3 of 3; the "Dirt" sentence never
   plays in the Kitchen (the Sonos or the unknown-speaker answer), and
   how many of 3 reached the Sonos is reported.
6. **Cost (tenet 12).** Prompt tokens the block adds (`llama.prompt_n`
   on the music agent's first call, pre and post) and the music agent's
   median time on the replay rows, pre and post. Expected: about 150
   tokens, most from cache after the first request; under 100 ms median.
   Over 300 tokens or 300 ms is reported to Drew before promotion.
7. **Telemetry.** One dev request's spans carry `music.speaker_list`,
   the player count and `music.player_listed`; a refused name is on its
   `music.target` span.
8. **Docs.** `docs/features/voice-music-control.md`: how the agent gets
   the speakers and how its pick is checked; the incident doc gets the fix
   line.
9. **Suite.** `./scripts/run_tests.sh` passes; the new tests fail on the
   pre-build code.

## Wall-clock waits

None named. Each voice replay takes about 5 minutes; the suite about 4.
