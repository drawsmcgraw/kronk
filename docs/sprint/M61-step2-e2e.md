# M61-step2 end-to-end test

Test agent, 2026-12-14. Graded against `docs/sprint/M61-step2-criteria.md`
(and its rulings B1 to B4) on the build in `docs/sprint/M61-step2-build.md`.

**Verdict: ITEM FAILS.**

## Setup

- The dev pair runs HEAD `4f10380` (code at `f45b8b5`). Every `.py` file in
  `orchestrator/` and `tool_service/` matched its copy in
  `kronk-orchestrator-dev-1` / `kronk-tool_service-dev-1` byte for byte, so
  no rebuild was needed.
- `MUSIC_DRY_RUN=1` in `tool_service-dev`, and `/dev/api/status` reports
  `music_dry_run: true`. This was checked before the first request.
- Dev's live config is `kronk-config/dev` `912d7a0`: `max_rounds.music: 4`,
  and the retired resolver keys are absent.
- Nothing was played. Nothing was sent to a player. The bench and the
  replay found players unchanged.

## Verdict per criterion

| # | Criterion | Verdict |
|---|---|---|
| 1 | The 47, before and after | **FAIL.** W/X accepted after: **3 of 11** (bar: at least 8). R/N not accepted after: **9 of 36** (bar: at most 1). |
| 2 | The exact rule (unit tests) | Pass (tests read; they check what the criterion says) |
| 3 | No hidden fuzzy play (unit tests) | Pass (tests read) |
| 4 | Rounds (unit tests) | Pass (tests read). Live, the second search was used once in 27 candidate rounds (row 47). |
| 5 | Home (unit tests and live) | Unit tests pass (read). Live: row 45 reached the music agent and ended on an honest not-found (meets its clause). **One of three coordinator-routed tries reached home and did not end in the music agent** (F3). |
| 6 | Latency | Pass on the bar: rows played with no round in both runs (n 18) had p50 1.79 s before and 1.65 s after. A candidate round adds a median **+2.09 s**, above the expected +1.6 s. |
| 7 | Voice replay | Pass. Statuses are identical before and after on all rows: 137 pass, 15 xfail, 7 skip, 2 fail (the same two HA-side rows), 1 xpass. |
| 8 | Offline checks | Pass (tests read) |
| 9 | Docs | Pass, with one stale number: the doc says +1.6 s a round, and this test measured +2.09 s (F6) |
| 10 | Suite | Not run here (the coordinator's, before the tag) |

## Ordinary use (dev, both shims, dry run)

Eight plays. None claimed a false "Playing". None played a wrong item as
success. Where code should have spoken, it did.

| Shim | Said | Route | Ending | Trace |
|---|---|---|---|---|
| voice | Play the album Mezzanine by Massive Attack in the Kitchen. | music | exact, played, 2.09 s | `93dd3dbd8aa5df4b27bc39efb9a4b2d2` |
| chat | Play the song Teardrop. | music | candidates, then pick, played Massive Attack, 3.75 s | `26103090d95374f871b7177b69893b1c` |
| voice | Play Moby Radio in the Office. | music | Pandora exact, played, 1.77 s | `2a8170f2f6380dfa0da0374758bcdfef` |
| voice | Play Portis Head Radio. | music | candidates, then pick, Portishead Radio, 2.91 s | `7528b0648870fef31f3525a885c0486c` |
| chat | Play Massive Attack radio on Pandora. | music | Pandora exact, 1.70 s | `90c4cafca00815beeb1bf0b7da361405` |
| voice | Play Bonobo Radio on Pandora. | music | candidates, pick 0, honest not-found (no such station in the library; `item_by_name` returned `no_item`, the same as before) | `3369f2b2c057c5bde0469943334c0efd` |
| chat | Play that last album in the Kitchen. (history: three Massive Attack albums) | music | exact, Protection. The model read "last" as the middle one. That is model reading; the exact rule played what was asked. | `0542536699528abd9cfc4a273bf0fb4a` |
| voice | Okay, play that album. (history: Wax Tailor's newest album) | coordinator, then music | The coordinator's `ask_music` dropped "album", and the agent searched for a track. Candidates, then pick 0, then honest not-found. | `f639556dc019a4f96081cf63afc766ac` |
| voice | Play the song Clint Eastwood. | music | candidates, then pick, Gorillaz, 4.57 s | `913a5a53ea2005c203ffe4107a370963` |

Ordinary use already shows criterion 1's pattern. A bare title the house
owns ("Teardrop", "Clint Eastwood") is now a candidate round, about 2 to
3 s slower, and depends on the model to pick.

## Criterion 1: the 47, per row

Bench command:
`python3 scripts/music_stages.py bench --tag m61-graded --out docs/bench/music_stages_2026-12-14_m61s2-post.json --summary docs/bench/music_stages_2026-12-14_m61s2-post.md`.
The brief's `--label` is not a flag of the bench. The output names follow
the before files.

- Run at `4f10380`, dry run, 47 rows, 0 skipped, 0 errors, 0 overlapped
  production. No row needed a re-run.
- Before: `docs/bench/music_stages_2026-12-14_m61s2-pre.*`.
- "cr" is the number of candidate rounds.

| # | Then | Before ending, grade | After ending, grade | After trace |
|---|---|---|---|---|
| 1 | R | played, accepted (cr0) | played, accepted (cr1) | `5fc5ddbb…` |
| 2 | R | played, accepted | played, accepted | `8396cff6…` |
| 3 | R | played, accepted | played, accepted | `53782a56…` |
| 4 | R | played, accepted | played, accepted | `c4602f38…` |
| 5 | R | played, accepted | played, accepted | `9a5e3391…` |
| 6 | R | played, **wrong** | undecided, not_found (cr1) | `33cde229…` |
| 7 | R | played, **wrong** | undecided, not_found (cr1) | `b9f453ae…` |
| 8 | R | played, accepted | played, accepted | `53313455…` |
| 9 | X | undecided, not_found | played, **wrong** (playlist "Asset") | `f7b0ca60…` |
| 10 | R | played, accepted | played, accepted | `1c3032ab…` |
| 11 | R | played, accepted (cr0) | played, accepted (cr1) | `fa7a80a3…` |
| 12 | R | played, accepted (cr0) | played, accepted (cr1) | `c69124d6…` |
| 13 | R | played, accepted (cr1) | undecided, **not_found** | `7e45cf31…` |
| 14 | X | played, accepted (cr1) | undecided, not_found | `83df162f…` |
| 15 | R | played, accepted (cr1) | undecided, **not_found** | `ee714802…` |
| 16 | R | played, accepted (cr1) | undecided, **not_found** | `51174ab2…` |
| 17 | R | played, accepted | played, accepted | `dfdb628d…` |
| 18 | W | no_play_call, not_found | no_play_call, not_found | `a0daf03e…` |
| 19 | R | played, accepted | played, accepted | `137f5701…` |
| 20 | W | played, wrong | undecided, **accepted** (honest not-found) | `8370db18…` |
| 21 | R | played, accepted | played, accepted | `eeeda25d…` |
| 22 | R | played, accepted | played, accepted | `ef40f926…` |
| 23 | R | played, accepted | played, accepted | `824f3624…` |
| 24 | R | played, accepted | played, accepted | `22db23a2…` |
| 25 | R | played, accepted (cr0) | undecided, **not_found** (cr1) | `b9702430…` |
| 26 | W | played, accepted (cr0) | played, accepted (cr1) | `794e0283…` |
| 27 | R | played, accepted | played, accepted | `d3cd4ede…` |
| 28 | R | played, accepted (cr0) | played, accepted (cr1) | `33915831…` |
| 29 | R | played, accepted | played, accepted | `3eb2e771…` |
| 30 | R | played, accepted | played, accepted | `c4b98af8…` |
| 31 | R | played, accepted | played, accepted | `32d0dc81…` |
| 32 | R | played, accepted (cr1) | played, accepted (cr1) | `bca42a7b…` |
| 33 | R | played, accepted (cr0) | played, **wrong** (Toni Land) (cr1) | `01fe1d15…` |
| 34 | R | played, accepted | not_found, **not_found** (speaker refusal) | `3aa36c48…` |
| 35 | R | played, accepted | played, accepted | `250e58ac…` |
| 36 | R | undecided, not_found | played, accepted (cr1, pick 4) | `d895b42f…` |
| 37 | R | played, accepted | played, accepted | `618ba477…` |
| 38 | W | not_found, not_found | undecided, not_found (cr1) | `eb4c58b4…` |
| 39 | X | not_found, not_found | undecided, not_found (cr1) | `b2fae7b2…` |
| 40 | X | played, wrong | undecided, not_found (cr1) | `a5d21618…` |
| 41 | R | played, accepted (cr1) | played, accepted (cr1) | `be2f38b6…` |
| 42 | X | not_found, not_found | undecided, not_found (cr1) | `59afc7b5…` |
| 43 | N | not_found, accepted | undecided, accepted (cr1) | `88dff166…` |
| 44 | R | played, accepted (cr0) | undecided, **not_found** (cr1) | `fcadf40e…` |
| 45 | X | no_play_call, not_found | undecided, not_found (cr1) | `4ddf3c87…` |
| 46 | X | undecided, not_found | played, **accepted** (cr1) | `a607baec…` |
| 47 | R | undecided, not_found | played, accepted (second search "Nujabes Radio", exact) | `34ecf79c…` |

**Counts.**

- After, all rows: accepted 30, wrong 2, not_found 15. Before: 34, 4, 9.
- W and X rows accepted after: **3 of 11** (20, 26, 46). The bar is 8.
- R and N rows not accepted after: **9 of 36** (6, 7, 13, 15, 16, 25, 33,
  34, 44). The bar is 1.
- Candidate rounds: 27 rows after, 10 before.
  - In those 27 rounds the model answered pick 0 in 15, picked a number
    in 11, and searched again in 1.
  - Before: pick 0 in 4 of 10, a number in 6.

**Why, R rows not accepted after:**

- **6, 7 (Just Like Fire): offered and not picked, or not offered.** The
  bare album title matches several albums, so it is not exact. The
  model answered pick 0.
  - E.VAX and Ratatat's album is not among the first four candidates the
    trace records (the span truncates the list), so it may not have been
    offered at all.
  - Before, both rows played Spatoon AI's album (wrong). After is an
    honest not-found, which is better, but still not accepted.
- **13, 15 (misheard Parov Stelar Radio): offered first and not picked.**
  - Before: the 0.70 floor left one candidate, and the model picked it.
  - After: eight candidates with no floor (Cracker, Pitbull, Coffee
    House…). The model answered pick 0 on both rows.
- **16 (Ulrich Schnauss and Jonas Munk): offered second and not picked.**
  - The music agent made the call `query: "album"`,
    `artist: "Ulrich Schnauss and Jonas Monk"`.
  - "The Album" by The Avalanches came first and the right album second.
    The model answered pick 0.
  - Before, the floor left five candidates, and the model picked 2.
- **25 (Beans and Cornbread): offered first and not picked.**
  - The library holds two copies, credited "Louis Jordan" and
    "Jordan, Louis". The merge does not join them, so the title is not
    exact.
  - With the item first, the model answered pick 0.
- **33 (Chocolate Cake for Breakfast): picked wrong.** Bill Cosby's library
  copy was first, and the model picked 2, Toni Land's (ytmusic).
- **34 (The Day Before, on Sonos Move Dirt): speaker refusal, not the
  change.** The model passed `player: "Sonos Move Dirt"` and M56 refused
  it. The model did not call again. Before, the model wrote "Sonos Move
  Derp". This is model variance on the speaker name, one try.
- **44 (The Division Bell): offered first and not picked.**
  - The candidates are Pink Floyd's library copy and a ytmusic album of
    the same name by Amiteve. Two items, so not exact.
  - The model answered pick 0. Row 11, the same sentence, picked 1. The
    result is a coin flip on the house's most-played album request.

**Why, W and X rows not accepted after:**

- **9 (Asset Jazz): picked wrong.**
  - The call was `kind: genre`, and the resolver offered candidates. The
    model picked the ytmusic playlist "Asset".
  - The library has no acid jazz item, so the accept set could only match
    a search hit.
  - Before this was an honest not-found. **A wrong play reported as
    success, new in this build.**
- **14 (Tower of Stellar Radio): offered first and not picked**, the same
  as 13 and 15.
- **18 (What am I doing in New Jersey?): not offered.** The coordinator
  made no `play_music` call. Not the change.
- **38 (Nujibus song): offered and not picked.** Nujabes tracks were in
  the list ("Feather by Nujabes" was 4th). The model answered pick 0.
- **39 (playlist based on Nujibus): not offered.** The visible list holds
  library playlists unrelated to Nujabes. The pick was 0.
- **40 (music by Nujibis): offered and not picked.** "Yes by Nujabes" was
  second. The pick was 0. Before, this row played a wrong artist; after,
  it is an honest not-found.
- **42 (Nutrivis Radio), 45 (Nugivus Radio): offered first and not
  picked.** Both lists had Nujabes Radio first. Both picks were 0.

Summary: the exact rule and the no-floor list work as built. The cause is
the model's judgement. With eight candidates and no floor, the model
refuses the right item when it is first on the list: rows 13, 14, 15, 25,
42, 44 and 45, seven times. The build's own dev check of row 42 showed
the same. Of the 11 W/X rows, only 46 turned on the model picking a
misheard station.

## Criterion 5 live

All tries ran on dev in dry run.

- **Row 45, "playing Nugivus Radio."** (voice shim, trace
  `11b485820cb45bb49cddcb6e07e0f749`):
  - Route `direct/default`, then the coordinator, then `ask_music`, then
    the music agent.
  - Nujabes Radio was offered first. The model answered pick 0, and the
    run ended on the honest not-found. The bench run of the row ended the
    same way.
  - This meets criterion 5's clause, which accepts an honest not-found.
  - It is not accepted under criterion 1's set.
- **Try 1**, "Okay so the kitchen is too quiet. Put on some Moby Radio in
  here, and then turn on the kitchen lights." (voice, trace
  `7844798d5f8a2e2e8ab417301ded4799`):
  - Route `direct/messy`, then the coordinator, then `ask_music`, then the
    music agent. Moby Radio played (dry run), exact.
  - The lights half was dropped: the reply is the music terminal's
    passthrough. That is the coordinator's existing behaviour, and the
    try did not reach home.
- **Try 2**, "Hey. Set the kitchen speaker volume to 30 percent and play
  Nugivus radio on it." (chat, trace `3e046b0b8dca90e3712c9cbb2516f369`):
  - Route `direct/messy`, then the coordinator, then `ask_home`.
  - Home made **no tool call**. It called `escalate` (M62's model
    hand-back) with the note "I can play Nugivus radio on the kitchen
    speaker, but I cannot set the volume to an exact 30 percent."
  - The coordinator then **answered with text** (`kronk.handback.next:
    answered`) and did not call `ask_music`.
  - Reply: "I can play Nugivus radio on the kitchen speaker, but I am
    unable to set the volume to an exact 30 percent."
  - Nothing played, and there is no "Playing" claim. But the play was
    never attempted, and the reply implies it could be done.
  - **The try reached home and did not end in the music agent: it fails
    criterion 5's live clause.** The code hand-back was never reached,
    because home did not call `play_music`. F3.
- **Try 3**, "Um, so, the house is quiet. Could you put the song Weapon of
  Choice on in the office, thanks." (voice, trace
  `c5b8a8c6288527a20a6ba5f7975c2bb3`):
  - Route `direct/messy`, then the coordinator, then `ask_music`, then the
    music agent.
  - Candidates, then pick 0. Reply: "I couldn't play that. I couldn't
    find anything called Weapon of Choice in Music Assistant. The closest
    I found was Weapon of Choice." (F2).

## Criterion 6: latency

From the two bench files, nearest-rank.

- Rows played with no candidate round in both runs (n 18: rows 2, 3, 4,
  5, 8, 10, 17, 19, 21, 22, 23, 24, 27, 29, 30, 31, 35, 37):
  - p50 **1.79 s before, 1.65 s after**.
  - Within +0.3 s: pass.
  - "Exact in both" is read as played with cr0 in both. The before run's
    span says `winner`, not `exact`.
- Rows with no candidate round after (n 20): p50 1.74 s, p90 2.86 s.
- Rows with one candidate round after (n 27): p50 4.12 s, p90 6.37 s.
- The 17 rows that went from no round before to one round after added a
  median **+2.09 s** each. The spread was −0.03 s to +4.15 s.
- `llm_music_round_2` p50 was 2097 ms after and 2116 ms before.
- The round costs about 2.1 s, not the 1.6 s the criteria and the doc
  expected. Every one of these rows is inside the 15 to 25 s Kronk-tier
  budget.

## Criterion 7: voice replay

`python3 scripts/voice_replay.py --tag music --label m61s2-post`, written
to `docs/bench/voice_replay_2026-12-14_141834_m61s2-post.json`. Exit 1,
the same as before.

| | pass | xfail | skip | fail | xpass |
|---|---|---|---|---|---|
| before (`…132950_m61s2-pre.json`) | 137 | 15 | 7 | 2 | 1 |
| after | 137 | 15 | 7 | 2 | 1 |

- No row changed status.
- The fails are the same two HA-side rows:
  - `inc-1119-get-a-grit-aerosmith-basement`
  - `inc-1204-sea-monster-album-office`
  - In both, the blueprint answered `catchall`.
- The xpass is the same row, `inc-1121-fatboy-slim-heard-as-two-sentences`.
- Players were unchanged.

Of the rows, 29 were executed and 126 were checked read-only, so the
replay touches little of the music agent's candidate round. Criterion 1
is where this change shows.

## Criteria 2, 3, 4, 8, 9: tests and docs read

- **2:** `tests/test_m61s2_exact.py` covers:
  - one item on two providers merges and plays the library copy;
  - the named provider picks the copy;
  - one title by two artists is not exact, and the artist decides;
  - "Pulse" as album and artist with no type is not exact;
  - the radio suffix rule (parametrized, "Nujabes" against
    "Nujabes Radio"), one suffix only;
  - F7;
  - `said` never vetoes, and `said` alone never wins.

  The criterion's "a candidate scored under 0.45 is still offered" is
  `test_m43_music_agent.py::test_music_candidates_have_no_floor`, which
  asserts `score < 0.45`. Matches.
- **3:** `test_m61s2_exact.py` (`_pandora_station` not exact plays
  nothing; exact plays; no candidates means a 502 with no `play_media`)
  and `test_music_resolve.py::test_play_ma_unreachable_is_a_specific_failure_not_a_literal_play`
  (a 503 with `MA_SEARCH_FAILED_SENTENCE`). `test_play_a_pasted_link_by_uri`
  and `test_music_live_pin.py::test_a_link_still_plays_by_its_uri` cover
  links. Matches.
- **4:** `test_m43_music_agent.py` covers the second list and the third
  search, which ends with `music_search_refused`; a pick maps through the
  latest list; a pick out of the latest list is refused with
  `music_pick_refused`; a pick with no list is refused. Matches.
- **5 (unit):** `test_m61s2_exact.py`:
  - a delegated home play that is not exact hands back with no second
    home round, the note names the ask and the closest, and the
    coordinator calls `ask_music`;
  - home's model text is never spoken;
  - with no hand-back offered, or home pinned, home ends on the
    not-found.

  Matches.
- **8:** `test_m61_resolver_layer.py::test_a_row_whose_reads_miss_the_snapshot_is_not_judged`
  and `test_not_judged_is_never_newly_failing` cover S1. The live pin was
  regenerated with no snapshot misses. Matches.
- **9:** `voice-music-control.md` "Exact plays only" states the rule,
  eight candidates with no floor, two searches, home's
  exact-or-hand-back, budget 4 and the latency.
  `voice-regression-corpus.md` has `expect.accept`. `config/music.yaml`
  no longer names the retired keys. The latency figure is stale (F6).

## Findings

### Blockers

- **F1. With no floor, the model refuses the right item when it is listed
  first.** This happens in ordinary use, and criterion 1 fails on it.
  - Bench: in the 27 candidate rounds, pick 0 came 15 times, 7 of them
    with the accepted item at number 1 (rows 13, 14, 15, 25, 42, 44, 45).
  - Live: the same on row 45, "Weapon of Choice" (try 3), and "Play
    Nutrivis Radio." (the build's own check).
  - What a person has to say: a station name a little misheard ("Play
    Parapstellar Radio in Pandora.") or a bare title the house owns that
    shares its name with another item ("Play the album, The Division
    Bell.", which production heard twice in the 47).
  - Plays that used to be right now fail: 13, 15, 16, 25 and 44 are R
    rows now refused, and 33 is now wrong.
  - Before, the 0.70 floor cut the list to one or two items, and the
    model picked.
  - Traces `7e45cf31…`, `ee714802…`, `b9702430…`, `fcadf40e…`,
    `59afc7b5…`, `4ddf3c87…`, `c5b8a8c6288527a20a6ba5f7975c2bb3`.
- **F2. The pick-0 not-found contradicts itself, and the speaker reads it
  out.** "I couldn't find an album called The Division Bell in Music
  Assistant. The closest I found was The Division Bell by Pink Floyd."
  - Bench rows 25 and 44 say this, and so do 6 and 7 ("Just Like Fire …
    closest … Just Like Fire by Spatoon AI"). Live, try 3 did: "anything
    called Weapon of Choice … The closest I found was Weapon of Choice."
  - What a person has to say: any bare title the house owns where the
    model answers pick 0. That is 4 of 47 bench rows and 1 of 3 live
    tries.
  - It is a code sentence. It breaks voice in ordinary use: the house
    hears that the album it asked for was not found, followed by its
    name.
- **F4. A wrong play reported as success, new in this build (row 9).**
  - "play some Asset Jazz." went `kind: genre`, the resolver answered
    with candidates, and the model picked the ytmusic playlist "Asset".
    The dry run would have played it, and the reply claims it.
  - Before, the same row ended on an honest not-found.
  - One row in 47. It is ordinary use: a production sentence, misheard.
  - Trace `f7b0ca60be5f86ad11437b20c0c24bd4`.

### Should-fix

- **F3. A two-part play routed to home ends with no play and no
  `ask_music`.** "Set the kitchen speaker volume to 30 percent and play
  Nugivus radio on it." went to home.
  - Home escalated by its model, without calling `play_music`, with the
    note "I can play Nugivus radio…". The coordinator answered that
    sentence and did not call `ask_music`.
  - Home's prompt (`config/prompts/home.md`) still says it handles
    "playing music" (ruling B3 left it), so home offers the play and does
    not attempt it.
  - 1 of 3 live tries. It fails criterion 5's live clause.
  - The code hand-back, which needs a `play_music` call, was never
    reached.
  - Trace `3e046b0b8dca90e3712c9cbb2516f369`.
- **F5. The cross-provider merge misses inverted credits.** The library
  holds "Beans and Cornbread" twice, as "Louis Jordan" and "Jordan,
  Louis". The two are not merged, so an owned title is not exact. Row 25.
- **F6. The candidate round costs about 2.1 s, not 1.6 s.** The bench
  median added time is +2.09 s, and `llm_music_round_2` p50 is 2097 ms.
  `voice-music-control.md` "Latency" says "about +1.6 s a round".

### Notes

- **N1.** Row 34 refused the speaker "Sonos Move Dirt" (M56), and the
  model did not call again. Before, the model wrote "Derp". This is model
  variance on the speaker name, one try. It counts in the R tally but is
  not this change.
- **N2.** Row 18 and its sibling make no `play_music` call; the
  coordinator asks a question. This predates the change.
- **N3.** The coordinator's `ask_music` query drops "album" ("Okay, play
  that album." with history; trace `f639556d…`), and the music agent
  then searches for a track. This predates the change.
- **N4.** The second search worked once in 27 rounds (row 47: "Nugibus
  Radio", then "Nujabes Radio", exact). The model rarely uses it.
- **N5.** Rows 6, 7, 20, 40 and 45 moved from a wrong play to an honest
  not-found, which is the safer failure. 36, 46 and 47 now play right.
- **N6.** The bench's CLI takes `--out` and `--summary`, not `--label`.

**Verdict: ITEM FAILS.**
