# M56 promotion checks

Item: the music agent picks the speaker from the house's live speaker
list, and Kronk plays only a speaker or room on that list.

Tag `item-M56` on 533b747 (build 73049c1, fix round 1 6beab34). Deployed
2026-12-13 with `scripts/deploy_tag.sh deploy item-M56`. Tier 3: design
review, build, test, one fix round, fresh narrow test.

## Checks (coordinator, 2026-12-13)

- **Suite on the tagged tree:** `9427 passed, 3 skipped, 65 xfailed, 6
  warnings in 240.13s (0:04:00)`.
- **Deploy plan:** no pin changed between the running tag
  (`upgrade-20261207T131652Z-searxng`) and `item-M56`
  (`git diff --stat` on compose, litellm, searxng, nginx and lockfiles:
  empty).
- **Production live config:** `kronk-config/prod/tuning.yaml`
  `agent_loop.max_rounds.music: 3`, committed there as `6e919bb` before
  the deploy (the code default is also 3). No prod `prompts/music.md`:
  the built-in default runs, as on dev.
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production, no play sent:**
  - `/voice/api/chat` "What day is it today?" → "Today is Sunday,
    December 13, 2026."; `/api/chat` the same.
  - `/voice/api/chat` "What is the weather today. in the Kitchen" →
    the weather; `origin` event `"area": "Kitchen", "player": null,
    "handoff": true` (trace `d1637747efe6688c38a8276b2bcbe166`): the
    clause came off on the voice shim. `/api/chat` with the same text
    kept it (the reply mentions the Kitchen).
  - tool_service `GET /music/players`: 9 players; rooms Basement
    Theater, Kitchen, Office; services Pandora, Spotify, YouTube Music.
  - No music request was sent to production: production has no dry run.
    The first household play after the deploy is the live check of the
    block and the strict check; read its `agent.music`
    (`music.speaker_list`) and `music.target` (`music.player_listed`)
    spans.

## Measured (once, by the build and the fix; quoted from their reports)

- Bench, 108 rows: target as the corpus expects 95 (pre) → 103 (post2);
  casual names on the Sonos 4 of 4; the four rows naming a Sonos by a
  misheard or short name moved to the Sonos.
- The incident's sentences on dev: chat 3 of 3, hand-off "… on Sonos
  Move Dirt. in the Kitchen" 3 of 3 the Sonos.
- Short-name hand-off ("on the sonos. in the Kitchen"): before the fix,
  the Sonos 1 of 6 and the Kitchen 3 of 3; after it, the Sonos 5 of 7
  (fix report) and 4 of 7 (retest), the puck's room 0 of 7 by the clause.
- Cost: +181 input tokens, nearly all cached; first call +103 ms median,
  the music agent −64 ms median (fewer second rounds).
- Voice replay after the fix: the same two failures as the baseline, no
  row from pass to fail.

## Rulings at promotion

- **Retest finding A (should-fix):** a short speaker name still plays in
  the heard room when the model omits `player` (3 of 7 on the retest).
  It is the model's sampling (the same text with no clause omits too) and
  the deferred A6, not the fix. Promoted with it; it becomes its own
  item, queued next (M59), so the omission gets a structural fix rather
  than a second round here.
- Retest notes B (the unknown-speaker answer reads out all 9 players on
  voice, 333 characters), C and D: B is a leftover; C and D are outside
  M56.

## Testing cost

Design review 5 min; build ~45 min of work plus two benches and a replay;
test 11 min; fix round 1 with two benches and a replay; retest. One fix
round.

## Left over

- M59: an omitted `player` while the user named a speaker (A6), queued.
- The unknown-speaker answer on voice reads every player (retest B).
- The music agent can `escalate` an unknown speaker into a model-written
  answer (test F7; leftover 173).
- `agent.py wait` should count an agent with its own shell running as
  working (leftover 172).
