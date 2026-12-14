# M61-step2 fix round 1

Fix agent, 2026-12-14. Ordered by the coordinator's "Rulings on the test"
in `docs/sprint/M61-step2-criteria.md`: F1, F2, F4, F5, F6. Nothing else.

Commit `9a33455`: code, tests and the feature doc. This report is the next
commit.

## F1: the facts the model decides without

**What changed** (`orchestrator/tools.py`, `tool_service/main.py`):

- `tool_service` `_candidates` gives each candidate a `library` field,
  which is `Candidate.in_library` (the copy's uri is `library://`). The
  merge already keeps the library copy when one exists.
- `tools.candidates_text` builds the candidate result, in code text. The
  prompt files are unchanged. The result has these parts, in order:
  1. The status line: `CANDIDATES_FIRST_TEXT` or `CANDIDATES_LAST_TEXT`,
     now only "[Music candidates…: no exact match; nothing is playing.]".
  2. On a voice request only (`origin.voice`), `CANDIDATES_HEARD_FACT`: the
     request was spoken; speech recognition heard "<origin.said>"; it often
     mishears names, so the name meant may sound like the name heard and
     be spelled differently, and it is still the one meant.
  3. When any candidate is owned, `CANDIDATES_LIBRARY_FACT`: items marked
     "in the household's library" are ones the household owns.
  4. `CANDIDATES_RANKED_FACT`: the list is ranked, and number 1 is the
     closest match to the name asked for.
  5. The numbered list. Each owned item carries "; in the household's
     library".
  6. The ask, last: `CANDIDATES_FIRST_ASK` or `CANDIDATES_LAST_ASK`. "pick
     0 if none of them could be what the user meant". The first ask still
     offers one more search.
- There is no floor and no code pick. The model chooses, and code plays
  only the number it picks.

**Tests** (`tests/test_m61s2_fix1.py`):

- `test_a_voice_candidate_round_says_it_was_heard_and_what_was_heard`
- `test_a_typed_candidate_round_has_no_speech_fact`
- `test_the_list_marks_what_the_household_library_holds`
- `test_no_library_fact_when_nothing_is_owned`
- `test_tool_service_candidates_carry_the_library_flag`

`tests/test_m43_music_agent.py::test_music_candidates_when_nothing_is_exact`
now expects the `library` key.

**Tries on dev.** Each try used
`scripts/music_stages.py bench --id <row> …` for rows 13, 14, 15, 16, 25,
33, 42, 44 and 45. Every try ran on the voice shim with dry run on
(`MUSIC_DRY_RUN=1` was checked in the container, and `/dev/api/status`
reported `music_dry_run: true` before each run). The dev pair was rebuilt
before each try. The bench files are in the scratchpad and are not
committed. A try is one form of the text, run once on all nine rows.

- **Try 1:** facts after the head, with no ranked fact. The ask stayed in
  the head: "pick 0 if none of them could be what the user meant".
  **5 of 9 accepted.**
  - The facts reached the model. Round-2 input tokens rose by about 110 on
    the radio rows (row 42: 1,765 before, 1,876 now).
- **Try 2:** the ask moved after the list. The heard fact gained "that
  name is still the one the user meant". **5 of 9 accepted.**
  - The tool output in Tempo shows the text as built.
- **Try 3 (kept):** added the ranked fact, and fixed a doubled period
  after the quote. **7 of 9 accepted.**

| Row | Try 1 | Try 2 | Try 3 (kept) |
|---|---|---|---|
| 13 Parapstellar Radio | pick 0 `dd770bbb0dad0820b045e5a50cebec9e` | pick 0 `d9ade50c01a74c17a2a8c6240e7e6501` | **accepted** `a0d6ea2a1a61541f2581071d5740fabc` |
| 14 Tower of Stellar Radio | pick 0 `94959a32fb27fc20284ef2e771640d71` | pick 0 `42f9c5a7810de7a62cf068ba0df76506` | **accepted** `6b383d38e285bb7268f3abada3b93f11` |
| 15 Powerpuff Stellar Radio | accepted `8ec5785ca63183e7567b1329683d17e4` | pick 0 `efecda2a6ddf56a6f90884fa6fb696f1` | **accepted** `6a06824d2a9383f009abafb95b28f8f0` |
| 16 Ulrich Schnauss and Jonas Monk | accepted `3e0e4dfc18287b1733fef77a45519bc2` | accepted `3981751b4ee18e1ec8b28dc96f940641` | not accepted `64b92b88899bb3f7027cfdd1c016a004` |
| 25 Beans and Cornbread | accepted `113b905d8b770361db385ea891cab94a` | accepted `825c3ef75ba8f59e5d169e6fb4e7070f` | **accepted** `e9d3741742405471ae567e4184d37a2d` |
| 33 Chocolate Cake for Breakfast | pick 0 `d347aae56b56f510cea032a8a7876c80` | accepted `e79a482d09d5060ffd2f9533c0437481` | **accepted** `e6b4b2e970a020b5d196a9dfca5ab77b` |
| 42 Nutrivis Radio | pick 0 `2b19f0a3c7823c29553ce289bc74cae0` | pick 0 `f80f0da753a5ffa499fdb1f2635bd793` | pick 0 `e8ed35bbb571c7736d2666eaf09cc0ce` |
| 44 The Division Bell | accepted `1a64491ddf555205bbb1524e6277071f` | accepted `55ca96c24fbf65ab52fb6d059e571508` | **accepted** `af229e2e2445c5f62b018a96d2c78a90` |
| 45 Nugivus Radio | accepted `1a87d70005e7b34659673c86ca3e136f` | accepted `0d634d120c307af78747ab240941538c` | **accepted** `07db278e5eaad9b4edda0ceab47d75ca` |

Notes on the tries:

- **Row 16, try 3:**
  - The first call was `query: "Album"`, `artist: "Ulrich Schnauss and
    Jonas Monk"`, the same call shape the e2e test saw.
  - The model's second call had no `pick` and an empty `query`. It ended
    on "[play_music error: query is required]", spoken as "That didn't
    work — I didn't get enough detail to ask the music service. Try saying
    it again."
  - Tries 1 and 2 picked the right album from the same list. This is the
    model's call shape, not the candidate text. The existing path handled
    it; nothing played.
- **Row 42:** pick 0 in all three tries, with Nujabes Radio first (0.70)
  and every station marked as owned. "Nutrivis" against "Nujabes" is the
  widest mishearing of the nine.
- **Row 33, try 1:** shows F2 live: "I found Chocolate Cake For Breakfast
  by Bill Cosby and by Toni Land, and couldn't tell which you meant."
- **Row 25:** still a candidate round, because other artists' copies
  exist. The F5 merge joined the two Louis Jordan copies: try 1's offer
  lists five "Beans and Cornbread" items near 1.0, where the e2e list had
  six.
- **Variance:** each row is one sample per try. Row 15 flipped between
  tries 1 and 2 under nearly the same text. The retest's 47 are the
  measure.
- **Risk for the retest:**
  - The ranked fact tells the model that number 1 is the closest match.
    On a row whose right ending is a not-found, the model may now pick
    number 1.
  - Row 43 ("Hipster Holiday Radio", N) is that row in the 47. Row 20's
    accept set includes the first candidate.
  - Neither was run here: the brief limits the tries to the failing rows.

## F2: same-named items are named, never "couldn't find"

**What changed:**

- `music_resolve.Resolution.ties`: when there is no winner because two or
  more merged items match the query exactly (`exact_matches`), the tied
  items are listed. `main._resolve_named` returns them through a `ties`
  out-list.
- `main._same_name_sentence(ties)` builds the sentence. Examples:
  - "I found The Division Bell by Pink Floyd and by Amiteve, and couldn't
    tell which you meant."
  - "… by Aerosmith, by Moonalice, by Treehouse and 6 more, …"
  - When the items differ in type or name: "the album Pulse by Pink Floyd
    and the artist Pulse".
- That sentence replaces the not-found everywhere: the 502's `detail`, and
  the undecided answer's `not_found` with a new `same_name: true` (the
  `music.undecided` span carries `music.same_name`).
- The orchestrator (`Turn.same_name`) says it as written after pick 0,
  after a refused pick or third search (`_undecided_end`), and as the
  turn's closing.
- Home's not-found, when not handed back, becomes "I couldn't play that.
  I found …".
- **Reading of "the asked name":** the rule is the exact rule's match. It
  covers the name, plus the artist and the type when the call gives them.
  - "Sea Monster by Jellyfish", where only Joey Pecoraro's "Sea Monster"
    exists, keeps "I couldn't find an album called Sea Monster by
    Jellyfish … The closest I found was Sea Monster by Joey Pecoraro."
    That is true, because the artist differs.
  - If the ruling meant the name alone, whatever the artist asked, that
    is a one-line change in `resolve_named` and is the coordinator's to
    order.
- **Live pin:** `tests/fixtures/music_live_pin.json` was regenerated
  (`KRONK_WRITE_MUSIC_PIN=1`). One row changed:
  `eval-played-the-album-toys-in-the-attic` (no artist, nine albums of
  that name). The not-found "… The closest I found was Toys In The Attic
  by Aerosmith." became "I found Toys In The Attic by Aerosmith, by
  Moonalice, by Treehouse and 6 more, and couldn't tell which you meant."

**Tests:**

- `test_two_same_named_items_answer_with_the_same_name_sentence` (the
  undecided answer and the 502)
- `test_no_same_named_item_keeps_the_not_found`
- `test_the_same_name_sentence_shapes`
- `test_pick_zero_on_same_named_items_speaks_the_same_name_sentence`
- `test_an_undecided_ending_on_same_named_items_speaks_the_same_name_sentence`
  (a refused pick, and the closing)

## F4: row 9's genre call and the candidate round

**Cause:**

- `/music` sends a `kind: genre` call to `_genre_plan(forced=True)`. When
  the plan answers `None` ("asset jazz": `music.outcome not_a_genre`), the
  code falls through to the named resolver.
- Once there, it was treated like any named play. Before the step that
  meant a winner at 0.75 or more played, candidates at 0.70 or more were
  offered, and anything else was a 502. After the step it means eight
  candidates with no floor.

**It predates the step.** The fall-through has been there since the
resolver (`4394732`) and the candidate round since M43 (`3b72627`). At
`a05e521` the same branch is present.

- Before-bench trace `410815269393a1e8b180557ecff03347`: the genre plan
  answered `not_a_genre`, and `music.resolve` answered `below_threshold`
  (best 0.724).
- `music.undecided` offered 2 candidates, "Asset" among them ("The
  closest I found was Asset"). The model answered pick 0.
- After the step (`f7b0ca60be5f86ad11437b20c0c24bd4`), 8 were offered and
  the model picked the playlist "Asset".
- So the path is old. What is new is a longer list and a model that
  picked from it.

**What changed:**

- A `kind: genre` call the genre plan does not read as a genre gets no
  candidate round (`kind != "genre"` on the undecided branch). It plays an
  exact name, else ends on the 502 not-found.
- Through the music agent, a genre call can no longer end in a named
  pick. The pre-step path could offer one (it offered "Asset"), so the
  only way to meet "never ends in a named candidate pick it did not
  before" is no candidate round at all.
- A sentence that names a station still turns a genre call into a named
  radio play (`said_station`, unchanged).
- An undeclared call (`kind` absent) keeps the candidate round.

**Live check** on dev after the fix: row 9, one dry run, trace
`eb7be10000fe0905192020c1cf11cfff`.

- The call was `{"kind": "genre", "query": "Asset Jazz"}`. The genre plan
  answered `not_a_genre`, and `/music` answered 502 with no candidate
  round.
- Reply: "I couldn't play that. I couldn't find anything called Asset Jazz
  in Music Assistant. The closest I found was Asset."
- Graded `not_found`, the same as the before-bench.

**Tests:**

- `test_a_genre_call_the_genre_plan_does_not_read_is_not_found_not_candidates`
- `test_a_genre_call_that_names_one_item_exactly_still_plays` (guard)
- `test_a_named_call_keeps_the_candidate_round` (guard)

## F5: inverted credits merge

**What changed:** `music_resolve.artist_key` reads a credit with exactly
one comma, words on both sides, and no "and" or "&" on either side, as
"First Last". So "Jordan, Louis" becomes "louis jordan", while "Crosby,
Stills & Nash" and "Earth, Wind & Fire" stay as they are.

- `_merge_key` uses it, so the two copies are one item.
- `_credits` adds it, so `artist: "Louis Jordan"` matches a copy credited
  "Jordan, Louis".

**Tests:**

- `test_an_inverted_credit_is_the_same_item` (merge and exact)
- `test_an_inverted_credit_matches_the_artist_asked`
- `test_artist_key`, parametrized: the inversion, the plain name, two band
  names with commas, and a two-comma list

## F6: the doc's latency

`docs/features/voice-music-control.md` ("Exact plays only", Latency) now
says a candidate round adds about +2.1 s (`llm_music_round_2` p50 2,097
ms; a median of 2.09 s over the 17 rows that went from no round to one),
citing `M61-step2-e2e.md` criterion 6. The same section gains short
paragraphs for F1, F2, F4 and F5.

## Each new test fails before the change

The three code files were stashed and `tests/test_m61s2_fix1.py` was run
against the pre-fix code: `18 failed, 3 passed`. The three that pass
there are guards:

- the typed round has no speech fact;
- an exact genre name still plays;
- a named call keeps its round.

With the fix: 21 passed.

## Suite

`./scripts/run_tests.sh` at `9a33455`:

    FAILED tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict
    1 failed, 9710 passed, 3 skipped, 34 xfailed, 6 warnings in 234.87s (0:03:54)

**The one failure predates this round:**

- It fails at `029fbe5` with the fix stashed: `1 failed, 151 deselected`.
- The message is `AssertionError: assert ['M61-step2-e2e.md'] == []`. The
  work export reads a verdict only in a report's first 40 lines, and
  `M61-step2-e2e.md` has "**Verdict: ITEM FAILS.**" at its end.
- That is the test report's file, not this round's. M62 had the same fix,
  made by the coordinator (`b370b85`, "verdict line in the form the work
  export reads").
- Left for the coordinator. This round has no other failure.

## Dev pair

- Rebuilt at `9a33455` with `docker compose --profile dev up -d --build
  tool_service-dev orchestrator-dev`.
- `tools.py`, `main.py` and `music_resolve.py` in the containers match the
  tree byte for byte.
- `MUSIC_DRY_RUN=1`, and `/dev/api/status` reports `music_dry_run: true`.
- Production's container set (names and ids) was the same before and
  after every rebuild.
- Nothing was played, and no player was touched.

## For the coordinator

- The retest runs the 47 on the kept form (try 3). The ranked fact is the
  change most likely to move the R/N count either way (row 43). The
  coordinator decides whether to keep it if the retest shows a wrong
  pick there.
- F2's reading (exact-rule ties, not name-only matches) is stated above.
- `M61-step2-e2e.md` needs its verdict line in the first 40 lines for the
  suite to pass.
