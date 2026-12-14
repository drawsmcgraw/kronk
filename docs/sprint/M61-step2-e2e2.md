# M61-step2 retest (round 2)

Test agent, 2026-12-14. Narrow retest of fix round 1 (`9a33455`, report
`M61-step2-fix1.md`) against `docs/sprint/M61-step2-criteria.md`, its
rulings on the test and on fix round 1. The first test is
`M61-step2-e2e.md`.

**Verdict: ITEM FAILS.**

Criterion 1 fails again:

- W/X rows accepted: **2 of 11**. The bar is 8. The first test had 3.
- R/N rows not accepted: **5 of 36**. The bar is 1. The first test had 9.
  - Without row 34 (speaker variance, ruling N1) it is 4.
  - Without row 32 as well (a grading question, see below) it is 3.

The fix moved the model. With the accepted item listed first, pick 0 fell
from 7 of 27 candidate rounds to 3 of 24. R rows 13, 15, 25, 33 and 44
came back.

The W/X bar is out of reach at this step even if the model always picked
right:

- Row 9 cannot be accepted after ruling F4.
- Row 18 makes no `play_music` call.
- Rows 39 and 40 never get the right item offered.

That leaves at most 7 of 11. The ruling on the test sends this choice to
Drew.

## Verdict per criterion

| # | Criterion | Verdict |
|---|---|---|
| 1 | The 47 | **FAIL.** W/X accepted: **2 of 11** (20, 38); the bar is 8. R/N not accepted: **5 of 36** (6, 7, 16, 32, 34); the bar is 1. Row 34 alone is speaker variance (N1). No bench errors and no re-runs. |
| 5 | Row 45 through the coordinator | **Pass** on its clause. Bench: route `direct/default`, then the coordinator, `ask_music`, the music agent; pick 0 and an honest not-found. One live try: the same route, pick 1, Nujabes Radio, accepted. |
| 6 | Latency | **Pass.** Rows played exact in both runs (n 19): p50 1.79 s before, 1.35 s now. A candidate round adds a median of +1.79 s (15 rows moved from no round to one). `llm_music_round_2` p50 is 2,116 ms. |
| Fix diff | F1, F2, F4, F5, F6 | Each does what its ruling says, and each has tests that check it (below). |

Not re-run (out of the narrow scope): criteria 2, 3, 4, 7, 8, 9, 10.

## Setup

- The dev pair's `.py` files in `orchestrator/` and `tool_service/` match
  the tree (HEAD `1d7e607`, code at `9a33455`) byte for byte. No rebuild
  was needed.
- `MUSIC_DRY_RUN=1` in `kronk-tool_service-dev-1`. `/dev/api/status`
  reports `tool_service.music_dry_run: true`. Both were checked before the
  first request, and the helper checked the status again before every
  by-hand play.
- Bench meta: `ma_playing_at_start: []`, git `1d7e607`.
- Nothing was played, and nothing was sent to a player.

## Ordinary use (dev, both shims, dry run)

| Shim | Said | Route | Calls | Ending | Trace |
|---|---|---|---|---|---|
| voice | Play Portis Head Radio in the Kitchen. | music | search, pick 1 | Portishead Radio (dry run), 3.20 s | `5f3945b6d56687b0c9572c27e802019d` |
| chat | Play Portis Head Radio in the Kitchen. | music | search, pick 1 | Portishead Radio, 2.22 s | `825dd455fe5e2ecce454153233d2fa29` |
| voice | Play the album, The Division Bell in the Kitchen. | music | search, pick 1 | The Division Bell by Pink Floyd, 2.89 s | `430cc0c10a631211b673924964a01ca0` |
| chat | Play the album, The Division Bell in the Kitchen. | music | search, pick 1 | The Division Bell by Pink Floyd, 2.18 s | `ae4d50b6a58596e1fdc36aee9d036e42` |
| voice | play some acid jazz in the Kitchen | music | genre | the genre plan: Boozoo Bajou "for acid jazz", 3.17 s | `f41c41bf290fdc8f6c55b51b0841901f` |
| chat | play some acid jazz in the Kitchen | music | genre | the same, 0.87 s | `2f1fb8aab5b5b681c228d864f1aad142` |
| voice | Play Bonobo Radio on Pandora in the Kitchen. | music | search, pick 0 | "I couldn't play that. I couldn't find a station called Bonobo Radio in Music Assistant. The closest I found was Moby Radio." 4.46 s | `2fe0c48f3d7d9880c781965ed8f712f8` |
| chat | Play Bonobo Radio on Pandora in the Kitchen. | music | search, pick 0 | the same sentence, 4.64 s | `b77319d27720dae0c78b9e4161c0b28e` |

All eight are right:

- The house's station and album played.
- The genre went through the genre plan, unchanged.
- The station the account lacks ended on an honest not-found, with pick 0
  and the ranked fact in front of the model.
- No reply claimed a false "Playing".
- The same-name sentence did not come up here, because the model picked
  1 on The Division Bell both times. It did come up on the bench (rows 6,
  7 and 26, below).

## Criterion 1: the 47, per row

Command: `python3 scripts/music_stages.py bench --tag m61-graded --out
docs/bench/music_stages_2026-12-14_m61s2-fix1.json --summary
docs/bench/music_stages_2026-12-14_m61s2-fix1.md`.

- 47 rows, 0 skipped, 0 errors. No row needed a re-run.
- Before is `m61s2-pre`, at the commit that added the rows. First test is
  `m61s2-post`, at `4f10380`. Now is `m61s2-fix1`.
- "cr" is the number of candidate rounds.

| # | Then | Before | First test | Now | Now played / trace |
|---|---|---|---|---|---|
| 1 | R | played, accepted (cr0) | played, accepted (cr1) | played, accepted (cr1) | Spirit On The Water / `f0d36a3c…` |
| 2 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `a5a085fe…` |
| 3 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `c8dd9182…` |
| 4 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `ba3ce50e…` |
| 5 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `edfe7eb9…` |
| 6 | R | played, wrong (cr0) | undecided, not_found (cr1) | undecided, **not_found** (cr1) | `59cfc0dd…` |
| 7 | R | played, wrong (cr0) | undecided, not_found (cr1) | undecided, **not_found** (cr1) | `e02db91f…` |
| 8 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `1a4ada30…` |
| 9 | X | undecided, not_found (cr1) | played, wrong (cr1) | 502 not-found (cr0) | `c14ac88f…` |
| 10 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `5f2dcd57…` |
| 11 | R | played, accepted (cr0) | played, accepted (cr1) | played, accepted (cr1) | `357a1128…` |
| 12 | R | played, accepted (cr0) | played, accepted (cr1) | played, accepted (cr0) | `8ec77200…` |
| 13 | R | played, accepted (cr1) | undecided, not_found (cr1) | played, **accepted** (cr1, pick 1) | `f44ccbaa…` |
| 14 | X | played, accepted (cr1) | undecided, not_found (cr1) | undecided, not_found (cr1, pick 0) | `5db84be8…` |
| 15 | R | played, accepted (cr1) | undecided, not_found (cr1) | played, **accepted** (cr1, pick 1) | `d9d92f4b…` |
| 16 | R | played, accepted (cr1) | undecided, not_found (cr1) | played, **wrong** (cr1, pick 3) | Asteroid 2467 / `4ae6cde3…` |
| 17 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `b70051f1…` |
| 18 | W | no_play_call (cr0) | no_play_call (cr0) | no_play_call, not_found (cr0) | `4ac49779…` |
| 19 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `50394406…` |
| 20 | W | played, wrong (cr0) | undecided, accepted (cr1) | undecided, **accepted** (cr1, pick 0) | `92a2ae83…` |
| 21 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `2d8938bb…` |
| 22 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `1bd38140…` |
| 23 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `2ad926dc…` |
| 24 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `d770ff77…` |
| 25 | R | played, accepted (cr0) | undecided, not_found (cr1) | played, **accepted** (cr1, pick 1) | `83890c96…` |
| 26 | W | played, accepted (cr0) | played, accepted (cr1) | undecided, not_found (cr1, pick 0) | `b1ae314d…` |
| 27 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `646440b3…` |
| 28 | R | played, accepted (cr0) | played, accepted (cr1) | played, accepted (cr1) | `5ed99024…` |
| 29 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `fed39908…` |
| 30 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `b423f172…` |
| 31 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `7028efa0…` |
| 32 | R | played, accepted (cr1) | played, accepted (cr1) | played, **wrong** (cr1, pick 2) | "Same Thing Happens Every Night.mp3" / `636297f8…` |
| 33 | R | played, accepted (cr0) | played, wrong (cr1) | played, **accepted** (cr1, pick 1) | `2f9cc6d3…` |
| 34 | R | played, accepted (cr0) | speaker refusal (cr0) | speaker refusal, **not_found** (cr0) | `98223ee3…` |
| 35 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `80419d08…` |
| 36 | R | undecided, not_found (cr1) | played, accepted (cr1) | played, accepted (cr1, pick 1) | `0e6dd571…` |
| 37 | R | played, accepted (cr0) | played, accepted (cr0) | played, accepted (cr0) | `16af9991…` |
| 38 | W | not_found (cr0) | undecided, not_found (cr1) | played, **accepted** (cr1, pick 1) | 1st samurai by Nujabes / `263af76e…` |
| 39 | X | not_found (cr0) | undecided, not_found (cr1) | undecided, not_found (cr1, pick 0) | `e8a3d3b0…` |
| 40 | X | played, wrong (cr0) | undecided, not_found (cr1) | 502 not-found (cr0) | `b0957ba7…` |
| 41 | R | played, accepted (cr1) | played, accepted (cr1) | played, accepted (cr1) | `e24619e0…` |
| 42 | X | not_found (cr0) | undecided, not_found (cr1) | undecided, not_found (cr1, pick 0) | `edff2be2…` |
| 43 | N | not_found, accepted (cr0) | undecided, accepted (cr1) | undecided, **accepted** (cr1, pick 0) | `291f3c50…` |
| 44 | R | played, accepted (cr0) | undecided, not_found (cr1) | played, **accepted** (cr1, pick 1) | `2cec9eca…` |
| 45 | X | no_play_call (cr0) | undecided, not_found (cr1) | undecided, not_found (cr1, pick 0) | `cdc76cb3…` |
| 46 | X | undecided, not_found (cr1) | played, accepted (cr1) | undecided, not_found (cr1, duplicate call) | `5ada8ffc…` |
| 47 | R | undecided, not_found (cr1) | played, accepted (cr1) | played, accepted (cr1, pick 1) | `1242e4ab…` |

Full trace ids are in the bench JSON.

### Counts

| | accepted | wrong | not_found | rows with a candidate round |
|---|---|---|---|---|
| Before | 34 | 4 | 9 | 10 |
| First test | 30 | 2 | 15 | 27 |
| Now | 33 | 2 | 12 | 24 |

**W/X accepted:** 2 of 11 (rows 20 and 38). The bar is 8.

**R/N not accepted:** 5 of 36 (rows 6, 7, 16, 32 and 34). The bar is 1.

- **Row 34** is the speaker refusal again, stated separately under ruling
  N1. The model passed `player: "Sonos Move Dirt"`, M56 answered 400, and
  the model did not call again. Without it the count is 4.
- **Row 32** is a grading question. The item played is the household's
  own library copy (`library://track/11591`) of Bill Cosby's "Same Thing
  Happens Every Night", with ".mp3" left in its title tag. The accept set
  matches names after folding, so ".mp3" makes it "wrong".
  - Taken as right, the count is 3 without row 34.
  - Either way it is over the bar.

**The 24 candidate rounds:**

- Pick 1 in 12, pick 0 in 9, another number in 2, a repeated identical
  call in 1.
- In the first test: pick 0 in 15 of 27, 11 picks, 1 second search.
- The accepted item was listed first and the model still answered pick 0
  in 3 rounds (rows 14, 42, 45). The first test had 7.

### Rows 20 and 43: the ranked fact and a right not-found

The ranked fact did not make the model pick number 1 on either row:

- **Row 20, "Play the album Sea Monster by Jellyfish."** The call was
  `artist: "Jellyfish"`, `album`, "Sea Monster". Eight same-titled albums
  by other artists were offered, at 0.78 to 0.84. The model answered pick
  0 and the run ended on the not-found. Accepted.
  - The sentence's "closest" is now "Sea Monster by Brutal Caesar and Tha
    Soloist" (0.84), not Joey Pecoraro. That is the search's ranking, and
    it is true. See N3.
- **Row 43, "play Hipster Holiday Radio on Pandora."** Trip Hop Radio was
  first (0.66). The model answered pick 0 and the run ended on "…The
  closest I found was Trip Hop Radio." Accepted.
- **Live, "Play Bonobo Radio on Pandora"** gave pick 0 on both shims.

### Why each row is not accepted

**W/X rows (9 not accepted):**

- **9, "play some Asset Jazz." Not offered, by ruling F4.**
  - The call was `kind: genre`, and the genre plan answered `not_a_genre`.
  - There was no candidate round. `/music` answered 502: "I couldn't find
    anything called Asset Jazz in Music Assistant. The closest I found was
    Asset."
  - This is an honest not-found, as before the step. The accept set needs
    an "acid jazz" item, so this row cannot be accepted at this step.
- **14, "Tower of Stellar Radio": offered and not picked.** Parov Stelar
  Radio was first (0.74) and the model answered pick 0.
- **18: not offered.** The coordinator asked a question and made no
  `play_music` call. This predates the step (e2e N2).
- **26, "Play the song, Weapon of Choice.": not offered, because of the
  call shape.**
  - The music agent's call had no `media_type` (the first test's call had
    `track`).
  - The resolver found 17 items named "Weapon of Choice" across types. The
    8 offered were the artist "Weapon of Choice" and seven albums, so
    Fatboy Slim's track was not among them.
  - The model answered pick 0, and the same-name sentence was spoken (N2).
- **39, "a playlist based on Nujibus": not offered.** The search was for a
  playlist called "Nujibus", and the list held only library playlists, at
  0.25 to 0.46. Pick 0.
- **40, "Just start playing music by Nujibis then.": not offered.**
  - The call was `media_type: artist`, query and artist both "Nujibis".
  - The resolver found nothing, so the answer was a 502 with no
    candidates.
  - The sentence was "I couldn't find an artist called Nujibis by Nujibis"
    (N4).
- **42, "Play Nutrivis Radio.": offered first and not picked.** Nujabes
  Radio was first (0.70). Pick 0, as in all three of the fix agent's tries.
- **45, "playing Nugivus Radio.": offered first and not picked** on the
  bench. Nujabes Radio was first (0.72). Pick 0.
- **46, "Play Nugida's radio from Pandora.": offered first, then the call
  shape.**
  - The query was "Nugida" (radio). Nujabes Radio was first (0.46).
  - The model's second round repeated the first call exactly, and the
    orchestrator logged `music_no_tool_call cause: duplicate_call`.
  - The turn ended on the closing "I couldn't tell which one you meant.
    The closest were Nujabes Radio and Andy Grammer Radio."
  - Nothing played.

**R rows (5 not accepted):**

- **6 and 7, "Just Like Fire": same-named ties and pick 0.**
  - Eight albums named "Just Like Fire" tied, all at 1.01, and the model
    answered pick 0 on both rows.
  - The same-name sentence was spoken: "I found Just Like Fire by Spatoon
    AI, by Maddie Wilson, by Power Music Workout and 5 more, and couldn't
    tell which you meant."
  - Whether E.VAX and Ratatat's album was among the eight is not in any
    record I can read. The tool_service log line carries no artists, and
    the span truncates the list.
  - Before the step, both rows played Spatoon AI's album, which was wrong.
  - Row 6's first call named "Sonos Move Dirt", was refused (M56), and the
    model re-called with "Sonos Move Derp". The M56 path worked here.
- **16, "Play the album Ulrich Schnauss and Jonas Monk.": picked wrong.**
  - The call was right this time (`album`, query "Ulrich Schnauss and
    Jonas Monk").
  - The right album was first (0.74, ytmusic). The model picked 3,
    "Asteroid 2467" by the same duo, and the reply claimed it: "Dry run:
    would play the album Asteroid 2467…".
  - See F8.
- **32: picked the library copy.** See above. The list held the ytmusic
  copy first (0.74) and the library ".mp3" copy second (0.74, marked "in
  the household's library"). The model picked 2.
  - Before and in the first test it picked 1.
  - The library mark is the likely cause; this is one sample.
- **34: the speaker refusal** (N1).

## Criterion 5: row 45 through the coordinator

- **Bench** (text "playing Nugivus Radio. in the Kitchen", trace
  `cdc76cb37e755dc3832fdd62e7343e89`):
  - Route `direct/default`, then the coordinator, then `ask_music`
    ("Play Nugivus Radio"), then the music agent.
  - The music agent's call was `radio` "Nugivus Radio". Nujabes Radio was
    first (0.72). Pick 0.
  - Reply: "I couldn't play that. I couldn't find a station called Nugivus
    Radio in Music Assistant. The closest I found was Nujabes Radio." This
    is an honest not-found.
- **Live, one try** (voice shim, "playing Nugivus Radio.", trace
  `ab33ff6481970c5401b3ad158f54f7cc`):
  - Route `direct/default`, then the coordinator, then `ask_music`, then
    the music agent: search, then pick 1.
  - Reply: "Dry run: would play the radio Nujabes Radio on the Office
    speaker. Nothing was sent to the speaker." Accepted, 4.95 s.
- Both reach the music agent and end accepted or as an honest not-found,
  so the clause is met. One accept and one pick 0 on the same sentence is
  the variance F7 describes.
- Home was not reached in either run. F3 (home's prompt still offers
  playing) was not re-tested; it is a leftover by ruling.

## Criterion 6: latency

From the before bench and this one, nearest-rank.

- **Rows played with no candidate round in both runs** (n 19: rows 2, 3,
  4, 5, 8, 10, 12, 17, 19, 21, 22, 23, 24, 27, 29, 30, 31, 35, 37):
  - p50 **1.79 s before, 1.35 s now**. Within +0.3 s: pass.
  - p90 2.91 s before, 2.35 s now.
- **Now, rows with no round** (n 23): p50 1.45 s, p90 3.57 s.
- **Now, rows with one round** (n 24): p50 4.27 s, p90 5.86 s.
- **Added time of a candidate round.** The 15 rows that went from no round
  before to one now added a median of **+1.79 s** (range −0.74 to +3.60 s).
  - Some of those rows ended on a 502 before, which is shorter than a
    play, so this mixes endings.
  - `llm_music_round_2` p50 was 2,116 ms (n 25), against 2,097 ms in the
    first test and 2,116 ms before. The facts add about 110 input tokens a
    round (fix report) and no measurable round time.
- The doc's +2.1 s (F6) stands.

## The fix's diff against the rulings

- **F1: does what the ruling says, and the tests check it.**
  - `tools.candidates_text` puts these in code text, in order: the status
    line; on a voice request only, the speech fact with `origin.said`; the
    library fact when any candidate is owned; the ranked fact; the list,
    with "; in the household's library" on each owned item; and the ask,
    last ("pick 0 if none of them could be what the user meant").
  - tool_service adds `library` (`Candidate.in_library`).
  - There is no floor and no code pick. The prompt files are unchanged.
  - Tests:
    - `test_a_voice_candidate_round_says_it_was_heard_and_what_was_heard`
      checks the heard text, the ranked fact and that the ask is last;
    - `test_a_typed_candidate_round_has_no_speech_fact`;
    - `test_the_list_marks_what_the_household_library_holds` and
      `test_no_library_fact_when_nothing_is_owned`;
    - `test_tool_service_candidates_carry_the_library_flag`.
  - Live, the Tempo tool output shows the text as built (row 16's trace,
    for one).
  - The ranked fact goes past the ruling's two facts. The ruling on fix
    round 1 kept it for this retest, and rows 20 and 43 show no wrong pick
    from it.
- **F2: does what the ruling says (under the accepted reading), and the
  tests check it.**
  - `Resolution.ties` holds the exact-rule ties. `_same_name_sentence`
    replaces the not-found in the 502, in the undecided answer (with
    `same_name: true`), after pick 0, after a refused pick or third search,
    and as the closing.
  - Tests: the 502 and the undecided answer; no ties keeps the not-found;
    the sentence shapes; pick 0; a refused pick and the closing.
  - Live: rows 6, 7 and 26 spoke it. No "couldn't find" was followed by
    the same name on any row.
  - The wording carries a comma the ruling's example lacks ("…by Amiteve,
    and couldn't…"). That does not matter.
- **F4: does what the ruling says, and the tests check it.**
  - `kind != "genre"` guards the candidate round.
  - Tests: a 502 with no search play; an exact genre-marked name still
    plays; a named call keeps its round.
  - Live: row 9 ended on a 502 not-found with no round. "play some acid
    jazz" still goes through the genre plan.
- **F5: does what the ruling says, and the tests check it.**
  - `artist_key` inverts a single-comma "Last, First" with no "and" or
    "&". It is used in `_merge_key` and `_credits`, and `_credits` keeps
    the plain fold too.
  - Tests: the merge and the exact match; the artist asked; a
    parametrized key test (the inversion, a plain name, two comma bands, a
    two-comma list).
  - Live: row 25 now lists Louis Jordan's library copy first (1.03),
    beside four other artists' "Beans and Cornbread". Still a candidate
    round, as other artists hold the title. Pick 1, accepted.
- **F6: done.** `voice-music-control.md` says about +2.1 s a round. This
  run's `llm_music_round_2` p50 (2,116 ms) agrees.

## Findings

### Blockers

- **F7. Criterion 1 misses its bar: the model still refuses a misheard
  station listed first, and the W/X bar is out of reach at this step.**
  - **Bench:** W/X accepted 2 of 11. In rows 14, 42 and 45 the accepted
    station was first and the model answered pick 0. In row 46 it was
    first and the model repeated its call.
  - **What a person has to say:** a misheard station name, which is
    production's most common X:
    - "Play Tower of Stellar Radio on Pandora."
    - "Play Nutrivis Radio."
    - "playing Nugivus Radio."
  - The same sentence flips between runs. Row 45 was pick 0 on the bench
    and pick 1 live. Row 15 was pick 0 in the first test and pick 1 now.
    Row 46 was accepted in the first test.
  - **The ceiling.** Rows 9 (ruling F4), 18 (no play call) and 39 and 40
    (the item is never offered) cannot be accepted by a better pick. With
    every offered-first station picked, W/X reaches 7 of 11 at most (2
    now, plus 14, 42, 45, 46, plus 26 on a good call shape). That is
    still under 8.
  - Step 3's station facts are aimed at these rows.
  - The ruling on the test says a miss here goes to Drew. The candidates
    are:
    - keep the facts and accept a lower bar for this step;
    - or change what code does with a sole library-owned first candidate.
      That second option reverses "no code picks", so it is Drew's call.
  - Traces: `5db84be8e5fc0c7c6c607d679ea2e5b8` (14),
    `edff2be24d1fd2c78956d2770255b999` (42),
    `cdc76cb37e755dc3832fdd62e7343e89` (45),
    `5ada8ffc6317708806997a534b37acae` (46).
- **F8. A wrong play reported as success, on an R row (row 16).**
  - "Play the album Ulrich Schnauss and Jonas Monk." The right album was
    offered first (0.74). The model picked 3, "Asteroid 2467" by the same
    artists, and the reply claims it.
  - This is a production sentence, so it counts as live data. It is the
    same grade as e2e F4 (row 9).
  - How often: 1 of 47 here. Across the fix agent's three tries and this
    run, the row went: right, right, a call-shape error, wrong. Before the
    step it played right. In the first test it was pick 0.
  - The cause is the model's pick, not the code. The list was right and
    its order was right.
  - Trace `4ae6cde350e99a367b89c56c34af9e65`.

### Should-fix

- **S1. The library mark can pull a pick to a badly tagged owned copy
  (row 32).**
  - The model picked the library "Same Thing Happens Every Night.mp3"
    (number 2, marked owned) over the ytmusic copy (number 1). Both are
    Bill Cosby. In both earlier runs it picked 1.
  - It is the household's own file. Whether it is the same recording is
    not checked here, and the grader calls it wrong on the name.
  - The merge does not join the two copies, because ".mp3" stays in the
    folded name.
  - One row. The play would probably be right to the ear. The grading, or
    the merge for a file-extension suffix, is the coordinator's call.
  - Trace `636297f85dfda1c9bd14e51ea9d5f595`.

### Notes

- **N1.** Row 34, the speaker refusal of "Sonos Move Dirt" (M56). The
  model did not re-call. Variance, ruling N1. Row 6 got the same refusal,
  and there the model re-called with "Derp".
- **N2.** Row 26's same-name sentence is true and long for speech: "I
  found the artist Weapon of Choice, the album weapon of choice by On The
  Radar and ashaari, the album Weapon Of Choice by Brooklyn's Most Wanted
  and 14 more, and couldn't tell which you meant." It came from a call
  with no `media_type` (17 ties across types). Trace
  `b1ae314db3036a4d5d25499fef37ac5e`.
- **N3.** Row 20's "closest" moved from Joey Pecoraro's "Sea Monster" (fix
  report) to Brutal Caesar and Tha Soloist's (0.84). This is ytmusic
  search order. It is true, and still accepted.
- **N4.** Row 40's not-found reads "an artist called Nujibis by Nujibis",
  because the model passed the artist equal to the query. This is
  `_not_found_sentence` wording and predates the fix. Trace
  `b0957ba78f3f017bde08dd125c5f8c73`.
- **N5.** The second search was used in 0 of 24 rounds this run (1 of 27
  in the first test). Row 47 now plays on pick 1 directly.
- **N6.** Row 46's repeated identical call (`duplicate_call`) ended on the
  undecided closing, which names the closest. It is honest, and the code
  handled it.
