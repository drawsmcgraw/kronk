# M47 build report: a handed-off play goes to the room the blueprint named

Build agent, 2026-12-04. Criteria: `docs/sprint/M47-criteria.md`. Code
commit: `6f21056`. Suite on that tree: `./scripts/run_tests.sh`: 9070
passed, 3 skipped, 64 xfailed.

## What changed

All file:line references are to `6f21056`.

- **Reading the suffix (scope 1).** `tool_service/main.py:1556`
  `_SAID_TARGET_RE` and `said_target` (`main.py:1559`): every
  `in the ` / `on the ` in `said`, tried from the right-hand end; the rest
  of the sentence after it (trailing `.!?,;:` stripped) is the target only
  when its `_norm` key is exactly a Music Assistant player's name or a room
  that holds a player (the comparison `resolve_players`' exact rungs use,
  so "on the Kitchen speaker" is the Kitchen). No substring rung: "in the
  Off" and "Walking on the Sun" read nothing. Works after the sentence's
  full stop and directly after the sentence.
- **The order (scope 1).** `resolve_play_target` (`main.py:1601`): the
  model's `player` → the said target, resolved through `resolve_players`
  (group-preferred, as for a spoken room) → origin → default. A said
  target that `resolve_players` refuses (an ambiguous name) is logged and
  falls through, never refused. `_play_music_live` calls it at
  `main.py:1721` in place of the bare `resolve_players` call. A said target
  beats the origin: on the stamped path a sentence ending "in the Kitchen"
  means the Kitchen, as the model's `player` would.
- **Telemetry (scope 3).** A `music.target` span with
  `music.target_source` (`model`, `said`, `origin`, `default`),
  `music.targets`, `music.target_said` (the words read), and
  `music.default_but_said_names`. `_fallback_source` (`main.py:1577`)
  tells origin from default by the same two rungs `resolve_players` uses.
  `_said_names_room` (`main.py:1587`): when the target is the default and
  the sentence holds a player name, a player room or any HA area as whole
  words, a warning `music: no player named and none read from the
  sentence, but it names 'Basement Theater'; playing on the default [...]`.
  Room and player names come from HA's list, so they are logged as is, not
  through `telemetry.text`. The `music request` log line ends
  `(target from <source>)` (`main.py:1732`); `voice_replay.py` reads that
  line by substring, so the tail does not disturb it.
- **Other tools (scope 2).** None changed. `/music/control`,
  `/music/rate` and `/music/now_playing` have no `said` field and the
  orchestrator sends `said` only with `play_music`
  (`orchestrator/tools.py:910`); the blueprint does not hand them off.
  `/music/voice` shares `_play_music_live`, but `ha/rest_command.yaml`
  sends no `said`, so nothing changes there. `/music/say` reads the room
  with the M11 parser and does not go through this path.

## Tests

`tests/test_m47_handoff_room.py`, 34 cases:

- every `SHAPES` row of `tests/test_blueprint_handoff.py`, rendered from
  the blueprint, with `player` missing: the suffixed texts and the
  named-target sentence resolve to the blueprint's own player with source
  `said`; the bare sentence stays on the default;
- the incident text "Play the album Sea Monster by Joey Pecoraro. in the
  Office" → `media_player.satellite1_d8d1bc`;
- "Spirit on the Water by Bob Dylan. in the Kitchen" (and "… in the
  Office") reads the right-hand clause;
- "on the basement voice pe ma", "on the Kitchen speaker", a sync-group
  room, a suffix with no punctuation before it;
- unchanged: a room mid-sentence ("… in the office on shuffle"), "Play
  Kitchen Sink by Twenty One Pilots", "Spirit on the Water" with no
  suffix, the bare sentence, no `said`;
- falls through: "in the Attic" (to default, and to origin when there is
  one), "in the Basement Theater" while it holds no player (not refused);
- model's `player` beats the suffix; the suffix beats origin; origin
  without a suffix (own room, own device) unchanged;
- the warning, and no warning when the sentence names no room;
- `/music` end to end in dry run: `music.target` carries `said` / `model`
  / `default`, and `music.dry_run`'s targets are the office player.

## Corpus (scope 5)

`tests/voice_corpus.jsonl`: `inc-1204-sea-monster-album-office`, "Play
the album Sea Monster by Joey Pecoraro." from `office_sat1`, `ha_local`
trigger `album`, `player: origin`, source `docs/sprint/M47-criteria.md`,
tag `handoff`, `ref.trace` the incident's. The live-path pin
(`tests/test_music_live_pin.py`) requires every play row pinned, so the
row's Music Assistant reads were recorded with
`scripts/music_snapshot_record.py --path both --id
inc-1204-sea-monster-album-office` (reads only: 3 asked, 8 reused) and
the pin was regenerated with `KRONK_WRITE_MUSIC_PIN=1`. The pin diff adds
that one row and changes no other; the snapshot diff adds the three reads
and its `recorded`/`rows` header. Note for the replay: the row's stamped
path carries the origin, so it plays on the office player with or without
this fix; the hand-off itself is covered offline.

## Docs

`docs/features/voice-music-control.md:317`, "tool_service reads the
hand-off's room": the order, what is and is not read, the span and the
warning, which routes read it.

## Dev

Dev pair rebuilt at about 20:58 UTC (`docker compose --profile dev up -d
--build tool_service-dev orchestrator-dev`); `tool_service-dev` has
`MUSIC_DRY_RUN=1` and the new code.

**The dev request was not sent.** At each check (about 20:58, 21:00 UTC)
`media_player.home_assistant_voice_0ac919_pe_01`, the kitchen puck, was
`playing` (since 20:50:52 UTC), and the brief says nothing may be playing
before a dev music request. Dry run would send nothing to a speaker, but
the rule is plain, so the request waits for the test agent or the
coordinator: "Play the album Sea Monster by Joey Pecoraro. in the Office"
once to `/dev/voice/api/chat`, no origin stamp, when nothing plays.

## Unsettled

- The dev reply above: not run.
- A said target beats the origin (on the stamped and typed paths too).
  The criteria orders said before origin only for a request with no
  `player`; this reads it the same way, so a sentence ending in a room
  goes to that room whoever heard it. Stated in case the coordinator reads
  scope 1 as origin first.
- The warning reads any HA area or player name as whole words anywhere in
  the sentence, so a title holding a room word ("Kitchen Sink") that plays
  on the default logs it too. It is a log line and a span attribute, not a
  behaviour change.
