# M46 promotion: genre requests play what was asked

Coordinator, 2026-11-29. Tag `item-M46` at `22a869e`, deployed 15:03 UTC.

## What shipped

- The genre path (`tool_service/taste.py`, `tool_service/main.py`;
  build `9b19570`, fix `66f458a`): a phrase that is a genre of its own is
  not rewritten by a mapped word inside it ("chill hop" is not "chill");
  tags and result names match the whole phrase, with hyphens, spaces and
  joined words folded ("lo-fi" = "lofi", "chillhop" = "chill hop"); the
  phrase is searched first; a service named in the request ("YouTube
  Music", "Pandora", "Spotify", from `_PROVIDERS`) leads, and "Nothing on
  <service> here" is said only when that service returned nothing; a
  station-seeded artist plays the household's station; choose's head
  comes from the household's own picks unless a service is named; a
  trailing "radio" / "station" leaves a genre phrase.
- Telemetry: `music.genre_plan` and `music.dry_run` carry the phrase,
  terms, named service, miss, first pick's kind, provider and source.
- Corpus: three rows with `expect.pick`; the bench checks the pick.
- Done separately on Drew's word before the build: MA Don't Stop The Music
  on the three puck queues (`M46-criteria.md`).

## Checks

- Suite on the tagged tree: `9029 passed, 3 skipped, 64 xfailed, 6
  warnings in 234.13s`.
- `deploy_tag.sh plan item-M46`: six kronk containers to recreate; the
  config diff against `kronk-config/prod` is the known one (the live
  directory lacks shipped keys, as since M43). Quiet house before the
  deploy (pucks idle, nothing playing, no chat request in five minutes).
- `deploy item-M46`: `ok /api/status`, `ok /api/chat (shim)`; every kronk
  container `tag item-M46`.
- Both shim paths by hand, non-music: `/voice/api/chat` ("what is two
  plus two" → "Four."), `/api/chat` (a joke). The new functions are in
  `kronk-tool_service-1:/app/taste.py`; no error line in its log.
- Test (`M46-e2e.md`, ITEM PASSES): "chill hop" with YouTube Music named
  → a YTM chill hop playlist 8 of 8; "anime pop" → Anime Pop Radio; jazz,
  deep house, trip hop, japanese city pop, "play some music" still their
  genre; music bench against `m45-post`: no row that played fails through
  the genre path, no-call rows 0; voice replay: no row that passed fails
  because of M46; `music.genre_plan` p50 30 ms against 29.
- Fix round 1 (`M46-fix1.md`, F1): Drew's sentence "… lo-fi chill hop and
  start a radio station based on that" → a YTM lofi chillhop playlist 6
  of 8 (4 of 8 before the fix), the false "Nothing on YouTube Music" 0 of
  8; the two others took the named-radio path (out of scope).

## Rulings at promotion

- The replay's `pick-10` ("trip hop radio" with no sentence now reads as
  "trip hop"): accepted; a spoken "… trip hop radio" takes the named-radio
  path to the household's Trip Hop Radio.
- No narrow retest after the fix: the fix agent ran the failing sentence 8
  times and "chill hop" 3 times on dev, and the suite passed; that is the
  check F1 needs.
- No music request to production by the coordinator (sound). The keep
  check is Drew's spoken test and the next genre picks' outcomes in
  `music_taste.db` `picks`.

## Testing cost

Design review 1 (found the phrase was never searched, Pandora results
reading as library, and that the ranking change would have overridden the
household's own mapping; it was dropped). Build 1. Test 1 (found F1, a
false spoken claim in ordinary use). Fix round 1. Escapes: none.
