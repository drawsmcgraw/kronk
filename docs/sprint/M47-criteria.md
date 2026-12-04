# M47 pass criteria: a handed-off play goes to the room the blueprint named

Source: Drew, 2026-12-04: "I asked it to play the album 'sea monster' and
it's playing in the kitchen. … the expected behavior is that device
playback goes to the device from where the utterance came from. Add this
problem to the queue and fix it."

Handoff line: when the music blueprint hands a play to Kronk with the
room in the sentence, tool_service plays in that room even if the model
leaves the player out.

Plan doc: this file. **Tier 2**: one resolution step in tool_service's
play path; no routing, shim, agent loop, prompt or HA change. Not large by
WORKFLOW.md step 3, so no design review. One build agent, one test agent,
one fix round by default.

## What the investigation found (coordinator, 2026-12-04, about 20:45 UTC)

- **The run.** 2026-12-04 20:38:22 UTC, office Satellite1
  (`satellite1_d8d1bc`, just back after its firmware update). Kronk request
  `b5c69bf3`, trace `85d45c1cad01ad5494c2da098b7cfea8`, text "Play the
  album Sea Monster by Joey Pecoraro. in the Office", route `music`. The
  music agent called `play_music` with `artist, media_type, query,
  shuffle`, no `player`. tool_service: `music request query='Sea Monster'
  artist='Joey Pecoraro' media_type='album' player=None ->
  ['media_player.home_assistant_voice_0ac919_pe_01']`, the kitchen puck,
  which is `MUSIC_DEFAULT_PLAYER`. The M11 shadow logged `"agree": false,
  "why": "different speaker"`: the parser read the room the model dropped.
- **Why no origin.** A blueprint hand-off goes through
  `conversation.process`, which can't carry the device id
  (`ha/blueprints/mass_assist_kronk.yaml:416`); the orchestrator logged no
  `origin` event for the request. The blueprint puts the room into the
  text instead (`:444-452`): `<sentence> in the <room>` or `<sentence> on
  the <player friendly name>`, or the sentence alone when the sentence
  already names a player or room. So on this path the room reaches
  tool_service only if the model copies it into `player`.
- **How much rides on it.** Since M43 the blueprint hands every track and
  album play to Kronk (`kronk_plans_types`), plus loose and catch-all
  sentences. The model dropping `player` was seen before: M45 test
  ("satellite 1 ma is unavailable … the model sent play_music with no
  player arg"), M46 bench (two rows, "the model dropped the player").
  Voice requests through HA's own Kronk pipeline (not a hand-off) carry
  the `[kronk-origin]` stamp and are not affected.

## Scope

1. In tool_service's play path (`/music`): when the request has no
   `player`, read the blueprint's hand-off suffix from `said` (a trailing
   `in the <room>` or `on the <player name>`, after the sentence's end
   punctuation or directly after it) and use it as the spoken target,
   resolved by the existing `resolve_players` order. Only when it resolves
   to a real player or room; otherwise the order is unchanged (origin,
   then default). An explicit `player` from the model still wins.
2. The same for the other tools that carry `said` and resolve a player,
   if any share the hand-off (the build lists which; playback control is
   not handed off by the blueprint, so likely none).
3. Telemetry: the play span records where the target came from (`model`,
   `said`, `origin`, `default`), so the next wrong room is one trace away
   (tenet 7). A play that fell to the default player while `said` names a
   room logs a warning.
4. Tests: the exact hand-off texts the blueprint renders
   (`tests/test_blueprint_handoff.py` has them) with `player` missing
   resolve to that room's player; "on the Kitchen speaker" form; a
   sentence that names a room mid-sentence and no suffix is unchanged; a
   suffix naming no known room falls through; the model's `player` beats
   the suffix.
5. Corpus: a row for "Play the album Sea Monster by Joey Pecoraro" from
   the office satellite (the incident), marked as the fix's.

## Out of scope

- The blueprint, HA, the Ollama integration's prompt (no HA change).
- The music agent's prompt or tool schema (tenet 5: the loop, not the
  prompt).
- `MUSIC_DEFAULT_PLAYER` itself.

## Decisions (coordinator, 2026-12-04)

- **Read the suffix in tool_service,** beside `radio_name(said)` and
  `taste.said_request(said)`, which already read `said` there; tool_service
  knows the players and areas to check it against. No new model argument.
- **Only the blueprint's own forms** (a trailing `in the X` / `on the X`),
  not any room word anywhere, so a sentence like "play Kitchen Sink by
  Twenty One Pilots" is not read as a room.

## Expected latency (tenet 12)

None added: a regex on `said` and the player list already fetched.

## Wall-clock waits

None.

## Pass criteria

1. The scope 4 tests pass; `./scripts/run_tests.sh` passes before the
   build commits.
2. Ordinary use on dev (the test agent), nothing playing and
   `MUSIC_DRY_RUN=1`: the incident text "Play the album Sea Monster by
   Joey Pecoraro. in the Office" sent through `/dev/voice/api/chat` with no
   origin stamp, 5 times: every dry-run reply names the office player, and
   the span says where the target came from. The same for a track ("Play
   the song Spirit on the Water by Bob Dylan. in the Kitchen") and the
   "on the <name>" form. Then a play with an origin stamp and no suffix,
   and a typed play naming a room, still go where they did.
3. No regressions: the music bench (`music_stages.py bench`, dev, dry run,
   as `m46-post` ran) against `m46-post`: no row that played now fails,
   and every row whose target changed is listed; the voice replay against
   `m46-post`.
4. Docs: `docs/features/voice-music-control.md` (the hand-off's room and
   how tool_service reads it).

## At promotion (the coordinator's)

Suite; tag `item-M47`; `deploy_tag.sh plan`, `deploy`; both production
shims with a non-music request. No music request to production by the
coordinator. Drew's spoken test: "Okay Nabu, play the album Sea Monster by
Joey Pecoraro" in the office; it should play on the office satellite.

## Rulings on the build (coordinator, 2026-12-04)

`docs/sprint/M47-build.md`.

- **A said target beats the origin:** accepted. A sentence that ends "in
  the Kitchen" means the Kitchen whoever heard it, the same order as a
  spoken room in `resolve_players`.
- **The warning on any room word** (a title like "Kitchen Sink" that
  plays on the default logs it): accepted; a log line and a span
  attribute, no behaviour.
- **The dev request the build held** (the kitchen puck was playing): the
  test agent runs it. Drew is listening on the kitchen puck; dev is a
  dry run (`MUSIC_DRY_RUN=1`) and sends nothing to a speaker, so the test
  may send dry-run requests while a player plays, after checking dry run
  is on, and must not touch any player. The music bench keeps its own gate
  and waits for a quiet house (`--gate-wait`).

## Rulings on the test (Drew, 2026-12-04)

`docs/sprint/M47-e2e.md`.

- **Criterion 3 waived.** The bench and the voice replay never ran: the
  kitchen puck played throughout and the bench's gate waited on it. Drew
  tested the fix on production himself ("I actually just tested it on prod
  and it works. I think we're good.") and closed the item on that.
- **Dry-run tests run while players play, from now on.** "Future runs
  should definitely run tests and proceed with them if speakers are playing
  BUT the tests don't actually make speakers play music. Otherwise, we'll
  never get any work done." A playing speaker no longer holds a test that
  sends nothing to a speaker; the brief's guard rail says so
  (`WORKFLOW.md`, "Guard rails in every brief"). `scripts/music_stages.py`
  `gate()` still waits on any playing Music Assistant player (`ma_playing`);
  dropping that rung is a code change for a later item or session.
  `scripts/voice_replay.py` keeps its own guards, which the ruling does not
  cover: it skips a fuzzy built-in row (one HA executes for real) while any
  player plays, and it stops on any change in a player's state or media
  title, so a track change on a playing speaker stops a replay. Running it
  beside music needs the snapshot to tolerate a playing player's track
  changes: also code, also later.
