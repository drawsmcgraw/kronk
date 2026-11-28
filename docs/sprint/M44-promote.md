# M44 promotion: music speed (step 1 reverted, step 2 shipped)

Coordinator, 2026-11-28. Tag `item-M44` at `a2fbf7b`, deployed 21:39 UTC.
Promotes M44 and its split step M44-step2 together.

## What shipped

- **Step 2** (`docs/sprint/M44-step2-criteria.md`, build `d6bfa8b`): the
  play verify reads the player as soon as `play_media` returns, then every
  `verify.poll_s` (0.25 s, `config/music.yaml`), instead of sleeping a
  fixed second first. Expected: `verify_lag` p50 from 1,003 ms to under
  300 ms on production.
- **Step 1** (`docs/sprint/M44-criteria.md`): reasoning off for the music
  agent. Failed its test (`M44-e2e.md`: 16 of 103 bench rows with no
  `play_music` call against 3, 15 deadline stalls against 1, 8
  regressions) and was reverted whole (`86eed2f`, `M44-fix1.md`; the code
  equals item-M43's on every path it touched). Not shipped. The feature
  doc records what was tried.

## Checks

- Suite on the tagged tree: `8918 passed, 3 skipped, 62 xfailed, 6
  warnings in 233.09s`.
- `scripts/deploy_tag.sh plan item-M44`: six kronk containers to
  recreate; config diff release vs `kronk-config/prod` is the known one
  (the live directory lacks shipped keys, e.g. `max_rounds.music`, and
  runs on the built-in defaults, as since M43).
- `deploy item-M44`: `ok /api/status`, `ok /api/chat (shim)`; every
  kronk container `tag item-M44`.
- Both shim paths by hand, non-music: `/voice/api/chat` 200 ("what is two
  plus two" → "Four."), `/api/chat` 200 (a joke).
- `/api/settings` (production): `verify.poll_s` 0.25, source "code
  default", `config_errors: []`. `kronk-tool_service-1:/app/main.py:2045`
  reads `poll_s`.
- No music request to production (it would make sound). The keep figure
  is read from the first real plays: `music_stages.py report --since
  2026-11-28T21:39:00Z`, `verify_lag` p50 under 300 ms over three plays,
  and the spoken title matching the resolved item (step 2 test, bounded
  read case 1: a player reporting `playing` before its new title would now
  be caught early; 0 of 36 transitions into `playing` in ten days of HA
  history did that). Recorded as a leftover.

## Rulings at promotion

- Step 2 build's unsettled points: the "third check" count in the
  criteria is one off when the read at once is counted; the test asserts
  the time, which is what was meant. No `tests/fixtures/m21` pin row for
  `verify.poll_s`: the new tests and the defaults test cover it. No work.
- **M44 stops here** by its stop rule (`M44-criteria.md`): the largest
  remaining slice, the music agent's round 1 (p50 1,731 ms), and the
  coordinator's round 1 can only be cut by the model and server (step 1
  showed reasoning off breaks tool calls on b9611), which needs a
  llama.cpp build, its own item (leftover #124, beside decision #110).
  The other candidates (the playback-control verify loops, MA searches)
  need production figures from the new path that household use has not
  produced yet (#114). Proposed to Drew as next items, not queued.

## Testing cost

Design review 1 (step 1; found two criteria that named a call that does
not exist; no build fault). Step 1: build 1, test 1 (found faults that
happen: 15 deadline stalls, 16 no-call rows, a 90 s hang on a typed
two-turn play), fix round 1 (the revert; checked by an empty diff to
item-M43 and the suite, no fresh test agent: it would retest item-M43's
tested code). Step 2: build 1, test 1 (found nothing that happens).
Escapes: none.
