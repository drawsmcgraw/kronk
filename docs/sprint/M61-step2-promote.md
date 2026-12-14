# M61-step2 promotion checks

Item: code plays only an exact music match; every other named play goes to
the music agent as ranked candidates (up to 8, no score floor), and home
plays exact matches only and hands the rest back to the coordinator by
code.

Tag `item-M61-step2` (build f45b8b5, fix 9a33455, rulings 5a02852).
Deployed 2026-12-14 with `scripts/deploy_tag.sh deploy item-M61-step2`.
Tier 3. **Criterion 1 was not met**; Drew ordered the promotion (decision
#205, 2026-12-14: "promote step 2 as is; re-measure the 47 at step 3
against a reachable bar").

## Criterion 1, as shipped

The 47 graded production plays, dev, dry run, one try per row
(`docs/bench/music_stages_2026-12-14_m61s2-{pre,post,fix1}.*`):

| | accepted | wrong, played as success | honest not-found |
|---|---|---|---|
| Before (today's code, the 0.70 floor) | 34 | 4 | 9 |
| After fix round 1 | 33 | 2 | 12 |

W/X accepted 2 of 11 (bar 8, unreachable at this step: rows 9, 18, 39, 40
cannot be accepted by any pick, so 7 is the ceiling); R/N not accepted 5
of 36 (bar 1; row 34 is speaker-name variance, row 32 the owned ".mp3"
copy). The misheard stations listed first and refused (rows 14, 42, 45,
46) are what step 3's station list is aimed at.

## Checks (coordinator, 2026-12-14)

- **Suite on the tagged tree:** `9711 passed, 3 skipped, 34 xfailed, 6
  warnings in 235.46s (0:03:55)`.
- **Live config first.** `play_min_score` and `coverage_min` (equal to
  the code defaults) removed and `max_rounds.music` set to 4 in
  `kronk-config/dev` (912d7a0, before the build) and `kronk-config/prod`
  (4e3c459, before the plan).
- **Deploy plan:** `production live config against item-M61-step2's
  schema: valid`. No media player was playing; the deploy recreated
  Kronk's containers only (HA and MA not touched).
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production (no sound):**
  - `GET :8003/config/status` → `source files, ok true, errors []`.
  - In `kronk-orchestrator-1`: `MAX_CANDIDATES 8`, `MAX_UNDECIDED 2`;
    home's description offers "controlling music playback", not playing.
  - The resolver read-only in `kronk-tool_service-1` (MA searches, no
    play): "Protection" by Massive Attack, album, built as `/music` builds
    it (`combine_artist=True`) → `EXACT album 'Protection' by 'Massive
    Attack'`; "Nutrivis Radio", radio → not exact, ranked Nujabes Radio
    (0.70), Trip Hop Radio, Tosca Radio (the candidate round).
  - "how hot is the hot tub right now" on `/voice/api/chat` → "The hot tub
    is currently online and the temperature is 101.0°F."; on `/api/chat`
    → "The hot tub is currently 101.0°F."
- No real play was sent on production. The spoken "Okay Nabu" test is
  Drew's (below).

## Testing cost

Review 0 (M61's design review covers this step). Build 1, with the
before-bench (47 rows) and before-replay. Test rounds 2: the first found
F1 (the model refused the right item listed first, 7 of 27 rounds), F2
(a self-contradicting not-found) and F4 (a new wrong play, row 9), all in
ordinary use; the narrow retest found F7/F8 (misheard stations still
refused; one wrong pick, row 16), also ordinary use, which went to Drew.
Fix rounds 1.

## Left over

- Drew: the spoken test — "Okay Nabu, play Nugibus Radio" (a misheard
  station: the candidate round should play Nujabes Radio) and "Okay Nabu,
  play the album The Division Bell" (an owned title with a same-named
  copy). Decision #203 (the junk "WOODSTOCK Radio" in MA's library).
- Coordinator: #204 (F3, home's model answers a two-part play without
  trying it), #206 (the ".mp3" copy not merged), #207 (long same-name
  sentence on a typeless call).
- M61-step3 sets its criterion 1 bar on the reachable rows.

No escape recorded.
