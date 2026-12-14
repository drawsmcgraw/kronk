# M58 fix round 1: findings 1 and 2

Fix agent, 2026-12-13. Tree at e2f98fa. Scope: the coordinator's rulings
on the test (`M58-criteria.md`, "Rulings on the test"), findings 1 and 2.
Findings 3, 4 and 5 are left alone.

Nothing was sent to Music Assistant or any player. Artist names went only
to MusicBrainz and SearXNG, from the dev pair. Nothing ran against
production's orchestrator or its `data/ai_artists.db`. `../kronk-config/`
was not edited. No dev night was run.

## Changes, file by file

**`orchestrator/tools.py`** (record_verdict's validation)
- `is_url` and `not_urls`: a source is one http(s) URL, with no space and
  something after the scheme. There is no regex, because
  `tests/test_mm_update_pin.py` forbids `re.compile` in tools.py.
- `record_verdict` refuses a list holding any non-URL source, as it
  refuses a bad enum: `failed=True, continue_turn=True`, with
  "every source must be one http(s) URL copied from the fact sheet or a
  tool result, not words ("<first prose entry>"); put what you mean in
  reasons. Call it again."
- `verdict_rule`, a new ContextVar holding a callable. When it is set,
  `record_verdict` calls it on a call whose shape is already valid, and a
  returned sentence is handed back the same way.
- **What I chose for the evidence rule, and why.** `record_verdict` cannot
  see the sheet. The sheet is only the agent's first message. tools.py
  also cannot import `agents.tool_log` (agents imports tools). So the run
  installs the rule for the artist in hand. Outside a nightly run nothing
  is installed, and only the shape and URL checks apply. The agent loop is
  unchanged: the refusal travels the existing `continue_turn` path.

**`orchestrator/ai_artist_review.py`** (the verdict check)
- `norm_url`: drops the scheme, a leading `www.` and a trailing slash
  (after the existing strip of trailing punctuation).
- A source or a reason URL now counts as seen when it appears exactly in
  the sheet or tool results, as before, or when it equals a seen URL
  after `norm_url`.
- `positive_evidence(verdict, task_text, results)`. A likely_ai verdict
  passes on any one of:
  - a source equal (normalised) to a URL on a sheet line marked
    `[names AI generation]`;
  - a source equal (normalised) to a URL in one of the agent's own tool
    results this run;
  - `MusicBrainz tag: ` in the "Signals code found" line. That signal is
    raised only from the sheet's AI tags, so the check uses it and keeps no
    second copy of `AI_TAGS`;
  - the burst figure from the signal line (`burst: N`) among the reasons'
    numbers. A burst under the threshold raises no signal and does not
    count.

  An absence alone (no MusicBrainz entry, no label, no Wikipedia) matches
  none of these.
- `evidence_problem`: the hand-back sentence for `record_verdict`.
  `NO_EVIDENCE` says what is needed and ends with "answer unsure or human,
  or look further with your tools".
- `check_verdict` is still the last gate. In order it gives:
  1. `source is not a URL: …`
  2. `source not seen: …` (normalised)
  3. `URL not seen: …` (normalised)
  4. `number not seen: …`
  5. `likely_ai with no positive evidence (no AI-naming source, AI tag or burst figure)`

  The last one replaces the old "likely_ai with no source and no
  fact-sheet figure". Its effect: a sheet figure that is not the burst no
  longer carries a likely_ai verdict.
- `run_agent` sets `tools.verdict_rule` to
  `evidence_problem(v, task, tool_results(log))` and resets it in
  `finally`. The rule reads the log when it is called, so it sees every
  earlier tool result of the run. Tools run in sequence in the loop.
- `tool_results(log)` is a helper, and `check_verdict` uses it too.
- `_review_one` now checks against the same task text the agent was shown.
  On a `force_agent` run with no signal, the signal text is "none
  (calibration run)" in both. Before, the check used an empty signal line.
- `Outcome.handed_back`: how many `record_verdict` calls were refused in
  the run. I added it so the spot checks could report the hand-back. It
  is returned by `/internal/ai_artists/check`. Nothing else reads it.

**`tool_service/ai_artists.py`** (finding 2)
- `names_artist` has a new rule; see the next section.
- `web_search` tests the title and the snippet separately
  (`names_artist(title) or names_artist(snippet)`), so a title's last
  word cannot run on into the snippet's first.

**Prompt**: `orchestrator/prompt_defaults.py` and
`config/prompts/artist_check.md` say the same thing. The sentence "A
likely_ai verdict needs at least one source or one figure from the fact
sheet." became:

> A source is a URL only, never words. A likely_ai verdict needs a source
> that names the act as AI (a search result marked [names AI generation],
> or a page your tools returned), a MusicBrainz AI tag, or the burst
> figure; an absence alone (no MusicBrainz entry, no label, no Wikipedia)
> is not enough.

**The prompt changed: copy `config/prompts/artist_check.md` into
`kronk-config/dev` (and `prod` at promotion).** Dev still runs the old
text: `kronk-config/dev/prompts/artist_check.md` matches the shipped
default at e2f98fa. `test_the_prompt_is_the_shipped_file` passes.
`tests/test_m21_pins.py` excludes artist_check, so no change was needed
there.

**`docs/features/ai-artist-review.md`**
- The search mark's naming rule.
- The hand-back during the run (`tools.verdict_rule`).
- The verdict check's URL normalisation and evidence rule.

**Tests**

`tests/test_m58_ai_artists.py`:
- `test_likely_ai_needs_positive_evidence` replaces
  `test_likely_ai_needs_a_source_or_a_sheet_figure`. It covers the four
  ways to pass, a figure that is not the burst, and human and unsure
  needing none.
- `test_the_night_prose_sources_are_refused_and_handed_back`: the night's
  three prose shapes, verbatim in form:
  - `"no MusicBrainz entry"` / `"Signals code found: …"`;
  - a markdown link string;
  - `"Fact sheet, gathered by code: …"`.

  Each is discarded by `check_verdict` and handed back by
  `record_verdict`.
- `test_likely_ai_on_an_absence_alone_is_discarded`: no sources, or an
  unmarked sheet URL. Both are refused, and an unsure verdict on the same
  facts passes.
- `test_a_www_variant_of_a_sheet_url_passes`: The Beatles' shape
  (`https://www.musicbrainz.org/…`), plus `http://…/`. A marked result
  cited with `www.` and a trailing slash still counts as evidence. An
  unseen URL is still discarded.
- `test_likely_ai_on_an_absence_is_handed_back_in_the_run`: through
  `run_agent` and the real loop. The first call is likely_ai on an absence
  and is refused with "needs positive evidence". The second, unsure, is
  the verdict. The rule is unset afterwards.
- `test_a_snippet_must_call_the_artist_ai` gained the Bitter:Sweet cases,
  positive cases from the calibration acts' live snippets, a whole-word
  check, and the title-case limit (next section).

`tests/test_tool_failure_flag.py`: `_args` gives record_verdict
`sources = []`. Its poison strings now ride in `reasons`, because a
poison source is a refused call, which that test does not cover.

## Finding 2: the rule

**A text names the artist when its folded name occurs as whole words at
least once without running straight on into a capitalised word.**

- "Running straight on" means the next word follows after whitespace
  only, with no punctuation between.
- Title and snippet are tested separately.

Examples:
- "Bitter Sweet Symphony" and "“Bitter Sweet Symphony” by The Verve" do
  not name Bitter:Sweet.
- "Bitter Sweet is an AI band", "Bitter Sweet: the AI band", "… called
  Bitter Sweet." and "BITTER SWEET - AI artist" do.

**The limit, which changes one existing case.** A title-case headline
whose only mention runs on into a capital no longer names the act by
itself. Examples: "Does 19s Soulers Use AI-Generated Music?" and "Is Cain
Walker Real or AI?".

- The existing unit case for 19s Soulers was one string: that title
  joined to the SlopTracker snippet's second sentence, with no other
  mention of the act. Under the rule it fails.
- In live data the same result counts through its snippet's first
  sentence, "19s Soulers is listed on SlopTracker" (2 of 2 hits kept,
  below).
- I put that sentence into the unit case and added an assertion that the
  title alone does not count. **This is the one place the brief's "the
  existing positive cases still count" is met on the live result, not on
  the test's original string.** Coordinator's call if that is not
  acceptable. The alternative I rejected is a list of headline verbs
  ("Use", "Is", …) exempt from the run-on test.
- Every other existing positive case passes unchanged.

## Hit counts before and after (facts only, dev pair)

Both passes called tool_service-dev's `GET /ai_artists/facts` through
`docker exec`, once per artist, in sequence, 4 s apart. MusicBrainz was
paced by tool_service's own limiter (1.1 s). Nothing was written.

I did not use `POST /internal/ai_artists/check`: it runs the agent
whenever there is a signal, and all twelve have one. The facts route is
the same gather with no model call.

- Before: dev on e2f98fa code.
- After: dev rebuilt with this fix.

Each cell is AI-marked results out of results returned.

| Artist | Before | After | Other signal after |
|---|---|---|---|
| Aerosmith | 1/7 | 1/7 | none |
| Aether | 1/7 | 1/7 | none |
| BABYMETAL | 1/7 | 1/7 | none |
| Blazo | 1/7 | 1/7 | none |
| **Bitter:Sweet** | **2/7** | **0/7** | none (MB entry, first 251 months ago, burst 2): **no signal** |
| The Velvet Sundown | 3/7 | 3/7 | MB tags ai, ai-generated; new (18 months) |
| Breaking Rust | 5/7 | 5/7 | MB tags ai, ai-generated; new (14) |
| Xania Monet | 4/7 | 4/7 | MB tag ai; new (16) |
| Aventhis | 3/7 | 3/7 | no MB entry |
| Cain Walker | 6/7 | 6/7 | MB tags ai, ai-generated |
| The Devil Inside | 1/7 | 1/7 | MB tag ai |
| 19s Soulers | 2/7 | 2/7 | no MB entry |

- Bitter:Sweet's first after-pass got four MusicBrainz 503s in a row
  (`MusicBrainz busy (HTTP 503) 4 times in a row`), though its web search
  ran (0/7). One re-run 10 s later was clean: MB entry dcebc476, 0 of 7
  results marked, and no signal of any kind.
- Replaying the new rule offline on the before-pass's own results gives
  the same table: Bitter:Sweet 2 → 0, every other artist unchanged. So
  the change is not SearXNG variance.
- Aerosmith, Aether, BABYMETAL and Blazo keep their one hit each. Their
  hits name the act in prose: "Aether is an AI MIDI generator plugin",
  "Blazo is an AI growth platform", "What if Aerosmith was Muse",
  "'Kingslayer' ft. BABYMETAL |". Fixing those is outside this rule's
  scope (namesake products and fan covers).

## The two spot checks (`POST /internal/ai_artists/check`, force_agent, once each)

Dev orchestrator on the fixed code, at 19:18 EST. The live dev prompt was
the **old** text, since the prompt copy is yours, so the code guard did
the work here.

| Artist | Outcome | Hand-back fired | What happened |
|---|---|---|---|
| Brought To You | **unsure** | **yes, 1** | Round 1: likely_ai with sources `"MusicBrainz: no artist named exactly …"` and `"Signals code found: no MusicBrainz entry."`, refused for a prose source. Round 2: **unsure**, reasons "No MusicBrainz entry exists …" and "The signals code confirms …", source a Guardian URL from the sheet. Passed the check. |
| BLUES AND SOUL | **discarded** ("the agent ended without record_verdict") | **yes, 4** | All four rounds kept `"Fact sheet, gathered by code: MusicBrainz: no artist named exactly …"` as a source. Rounds 1 and 4 were likely_ai on the absence only. Rounds 2 and 3 added an AI-blues playlist (in reasons, then as a source) beside the prose. Each was refused for the prose source, and the four rounds ran out. |

- Neither came back likely_ai. In the test, both came back likely_ai and
  passed.
- Live, every refusal was the URL rule. The model never sent a
  URL-only likely_ai, so the absence rule did not get its turn. It is
  covered by the unit tests and the in-loop test above.
- BLUES AND SOUL's discard follows the existing path: it is queued with
  an attempt, and after `max_attempts` (5) it is written unsure, "no
  checked verdict after 5 tries".
- The new prompt sentence, "A source is a URL only, never words", is
  aimed at this artist's repeat. It is untested live until you copy the
  prompt in.
- Traces: `e498dfd1fbe4b8e9ff30243acd5c59a8` (BLUES AND SOUL) and
  `ceeca33d0d105a2b4b7167c938b2eb07` (Brought To You). Each
  `tool.record_verdict` span carries the call and the refusal text.

## Dev pair

- `MUSIC_DRY_RUN=1` checked before each rebuild.
- `docker compose --profile dev up -d --build tool_service-dev orchestrator-dev`
  ran twice:
  - after the fix;
  - after the final tools.py change (the URL check without a regex; same
    behaviour). The spot checks ran on the first build and were not
    repeated.
- Both containers' `ai_artists.py`, `ai_artist_review.py` and `tools.py`
  match the committed tree.

## Suite

`./scripts/run_tests.sh` on the final tree:

```
1 failed, 9599 passed, 3 skipped, 65 xfailed, 6 warnings in 242.60s (0:04:02)
```

The failure is
`tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict`:
`AssertionError: assert ['M58-e2e.md'] == []`.

- It fails the same way at e2f98fa with this round's changes stashed:
  `1 failed, 151 passed` on that file.
- The work export finds no verdict for the test report `M58-e2e.md`.
  That is work-state and report bookkeeping, which is not this round's
  to touch.

Two failures on intermediate trees were fixed:
- `test_tool_failure_flag` (14 cases): poison strings as sources;
- `test_mm_update_pin`: `re.compile` in tools.py.
