# M61-step3 promotion checks

Item: the music agent decides every play with the house's music in front
of it: the library's stations and playlists, what each speaker plays,
recent plays, the household's taste and which music services are up, each
read live per request.

Tag `item-M61-step3` (103df89; build 7e43f1a, report 6ada163; test
524c87c). Deployed 2026-12-14 with `scripts/deploy_tag.sh deploy
item-M61-step3`. Tier 3. **Criterion 1's misheard-station clause and
criterion 5 were not met**; Drew ordered the promotion (decision #212,
2026-12-14: "(a) promote as is; rows 14 and 42 stay a known limit").

## Criterion 1, as shipped

The 47 graded production plays, dev, dry run, one try per row
(`docs/bench/music_stages_2026-12-14_m61s2-fix1.*` before,
`..._m61s3-post.*` after):

| | Before (step 2) | After | Bar |
|---|---|---|---|
| W/X accepted (of 11) | 2 | 6 | ≥ 6 |
| of them among rows 14, 42, 45, 46 | 0 | 2 | ≥ 3 (missed) |
| R/N not accepted (of 36) | 5 | 5 | ≤ 5 |
| Wrong played as success (of 47) | 2 | 2 | ≤ 2 |

Rows 39 and 40 moved because the model took "Nujabes" from the facts; 45
and 46 now pick Nujabes Radio. Rows 14 ("Tower of Stellar") and 42
("Nutrivis") still answer pick 0 with the right station first and on the
station list; the not-found names it as closest. Latency (criterion 5):
rows exact in both runs +0.42 s p50 against a bar of +0.4 s, accepted under
M61 ruling 1.1's +0.6 s.

## Checks (coordinator, 2026-12-14)

- **Suite on the tagged tree:** `9745 passed, 3 skipped, 34 xfailed, 6
  warnings in 235.83s (0:03:55)`. Two doc-only fixes before it: the
  ROADMAP's M61-step2 Shipped line folded into M61's entry (it failed
  `test_every_other_shipped_entry_links_what_its_lead_names`), and the e2e
  report's verdict line put in the form the work export reads.
- **Doc:** `docs/features/voice-music-control.md` takes the after-bench's
  latency (test F8).
- **Deploy plan:** `production live config against item-M61-step3's
  schema: valid`. Nothing was playing (`/music/playing`: "Nothing is
  playing on any speaker."). The deploy recreated Kronk's containers only
  (HA and MA not touched).
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production (no sound):**
  - `GET :8003/music/facts`: stations built 50, playlists built 21, recent
    built 10, taste built, services built 5; route 46 ms.
  - In `kronk-orchestrator-1`, `agents.read_music_facts()` (GETs only, no
    model call): `music.facts.*` all `built`, counts 50 / 21 / 10 / 16 / 5,
    `music.facts_ms` 46.
  - "how hot is the hot tub right now" on `/voice/api/chat` → "The hot tub
    is currently at 101.0°F."; on `/api/chat` → "The hot tub is 101.0°F."
- No real play was sent on production. The spoken "Okay Nabu" test is
  Drew's (below).

## Testing cost

Review 0 (M61's design review covers this step). Build 1, with the
before-replay. Test rounds 1: no defect; two bars missed (above), both
taken to Drew or ruled. Fix rounds 0.

## Left over

- Drew: spoken test after M61-step3 (below).
- Coordinator: #209 (the taste fact's learned artists not filtered by the
  never list or the AI-artist block), #210 (the coordinator spoke a text
  tool call, 1 replay run of 2, 0 of 278 production), #211 (a recent
  YouTube Music search play cannot be named back).

No escape recorded.
