# M61-step2 build: code plays only an exact music match

Build agent, 2026-12-14. Built to `docs/sprint/M61-step2-criteria.md`
(scope 1 to 9). Design from M61's rulings 1.1 to 1.7 and 2.1 to 2.5
(`docs/sprint/M61-criteria.md`, `M61-review.md` 2.1 to 2.3 and 3); the
hand-back is M62's (`docs/sprint/M62-criteria.md`).

Commits:

- `1548945`: job 1, the 47 graded plays in the corpus with accept sets;
  the bench grades them.
- `0a5d865`: job 2, the before-bench and the before-replay.
- `f45b8b5`: jobs 3 and 4, code, tests and docs.
- This report.

## What changed, per scope item

1. **The exact rule** (`tool_service/music_resolve.py`):
   - `exact_match` and `exact_matches`, with `merged`, `radio_key` and
     `_readings`. After `fold` and a merge of one item across providers
     (same type, name and credited artists), exactly one item must match
     a reading of the model's query: the name, the artist when given (one
     of the credited; not checked for radio, playlist or artist items),
     and the type when given.
   - The merge keeps the copy on the provider the user named, else the
     library copy, else the best ranked.
   - Radio compares with one trailing "radio", "station" or "radio
     station" off both sides.
   - Playlists match on the name, and on the provider when one was named.
   - Readings: "X by Y" as name X with artist Y; the whole text with no
     artist ("Stand by Me"); M43 F7, where the artist equals the query and
     no type is given, reads as the artist; the digit variant.
   - `resolve_named` returns `exact_match` as the winner. Stage 2 (the
     artist's works) now runs whenever an artist was given and nothing in
     stage 1 was exact. Before, it ran when stage 1's top score was under
     0.75.
   - `said` (the name cut from the user's sentence) still adds searches
     and candidates. It is never passed to the exact check.
2. **No floor, no fuzzy play** (`tool_service/main.py`,
   `config_loader.py`, `config/music.yaml`):
   - Anything not exact answers `undecided`, with up to 8 merged
     candidates in rank order. There is no score floor (`_candidates`,
     `CANDIDATE_CAP = 8`, `MusicRequest.candidates` 0 to 8;
     `tools.MAX_CANDIDATES = 8`).
   - The retired keys leave the `Resolver` schema and `config/music.yaml`.
     Its comments were rewritten for ranking only.
   - The coverage cap stays in the ranking as module constants
     (`COVERAGE_MIN` 0.80, `COVERAGE_CAP` 0.74), so the order does not
     move.
   - `hint_min_score` stays.
   - The `music.resolve` span's `music.outcome` is now `exact`,
     `candidates`, `nothing` or `unreachable`. It was `winner`,
     `below_threshold` or `nothing`. The Grafana panel description and
     `TELEMETRY_GUIDE.md` follow.
3. **The hidden fuzzy plays** (`tool_service/main.py`):
   - `_pandora_station` returns its item only when `radio_key(item name)
     == radio_key(query)`. Otherwise the span outcome is `not_exact` and
     nothing plays.
   - The lookup now uses the model's query (`nq.text`), where it used the
     name cut from the sentence. The exact check runs on the model's query
     (scope 1).
   - The literal `play_media` by name is gone for names. A name with no
     candidates is the 502 not-found. Music Assistant answering no search
     is a 503 with `MA_SEARCH_FAILED_SENTENCE`: "Music Assistant could not
     be searched: it did not answer, so nothing was played."
   - Links and URIs still play literally.
4. **The music agent's rounds** (`orchestrator/tools.py`):
   - `MAX_UNDECIDED = 2`. The first list's text (`CANDIDATES_FIRST_TEXT`)
     offers a pick by number, pick 0, or one more `play_music` call with
     another query. The second list's (`CANDIDATES_LAST_TEXT`) says it is
     the last.
   - A third undecided search ends on the "I couldn't tell" sentence and
     emits `music_search_refused`.
   - A pick maps through the turn's latest list. Out-of-range and no-list
     picks are refused as before (`music_pick_refused`).
5. **Home** (`orchestrator/tools.py`, `orchestrator/agents.py`):
   - Home's `play_music` now asks `/music` for candidates too, only to
     name them. An `undecided` answer outside a music turn returns a
     failed `ToolResult` whose text is the not-found, and whose new
     `handback` field carries `HOME_PLAY_HANDBACK_NOTE` (the ask, and the
     five closest with type and providers). It emits `music_not_exact`.
   - `run_stream`: when a tool result carries `handback` and the run is
     delegated and offered the hand-back, the run ends at once with no
     model round. It yields M62's `escalated` event with the note, emits
     `handback_by_code`, and sets the span attribute
     `kronk.handback.by_code`.
   - The coordinator then gets `HANDBACK_RESULT_TEXT` like any hand-back.
   - Not offered (home pinned, the request's hand-back used, or the
     coordinator may not hand back), the not-found text is the terminal
     answer.
   - Home's description now offers "controlling music playback (stop,
     pause, resume, skip, volume)" in place of "playing music and
     controlling playback (…)". The routing hint drops "play music, songs,
     albums".
   - The M21 pins carry a stated `_pre_m61s2_tools` delta for `ask_home`'s
     description.
6. **Round budget**: `config/tuning.yaml` `agent_loop.max_rounds.music: 4`
   (comment updated); the `MaxRounds` code default is 4.
9. **Offline checks under the new rule**:
   - The snapshot was re-recorded:
     `tests/.venv/bin/python scripts/music_snapshot_record.py --path both`.
     12 reads asked, 323 reused, 402 in the snapshot, 116 s. These are the
     new branches' reads.
   - The live pin was regenerated with `KRONK_WRITE_MUSIC_PIN=1`, with no
     `missing_from_snapshot`.
   - `test_literal_fallback_unchanged` is replaced by three tests: the
     not-found, the 503, and the link's literal play.
   - S1 on `/settings`: `corpus_check.run_rows` answers a snapshot miss as
     `result: "not_judged"`, `ok: None`. `settings_corpus.check` counts
     `newly_fails` only for `ok True` → `ok False`.
   - The suite's own corpus run still fails a row on any snapshot miss
     (`test_corpus_resolver` asserts `not missing`).
   - `corpus_check.CANDIDATES = 8`.

Tests:

- `tests/test_m61s2_exact.py` (new, 23 tests): criterion 2, criterion 3
  (the `_pandora_station` exact and not-exact branches, no candidates and
  no `play_media`), criterion 5 (a delegated home play hands back by code
  and the coordinator calls `ask_music`; no hand-back offered, and pinned
  home, end on the not-found; an exact home play plays; the note's shape).
- `tests/test_m43_music_agent.py`, criterion 4: the second list and the
  third search, picks through the latest list, an out-of-range pick
  against the latest list, no floor (a candidate at score < 0.45 offered),
  the retired fields gone.
- `tests/test_m61_resolver_layer.py`, criterion 8: the not-judged row, and
  `settings_corpus.check` never newly failing a not-judged row.
- `tests/test_tool_service_config.py`: each retired key is refused by name
  ("resolver.<key>: unknown key").
- Rewritten to the new rule (they pinned the literal play or the
  thresholds): `test_error_surfacing.py` (its `music_env` fixture now
  serves an exact search, `exact_search`), `test_music_resolve.py`,
  `test_music_players.py`, `test_music_dry_run.py`,
  `test_music_stripped.py`, `test_shuffle.py`, `test_origin.py`,
  `test_m56_speaker_list.py`, `test_m21s2_corpus.py` and
  `test_m21_pins.py`.
- The music-policy block test in `test_m21s2_corpus.py` is now "a ranking
  edit at the bonus limits fails no row".

Docs (criterion 9):

- `docs/features/voice-music-control.md`: the new section "Exact plays
  only" covers the rule, 8 candidates with no floor, two searches, home's
  exact-or-hand-back, budget 4, and latency. The Candidates and floor
  paragraphs are updated, plus a blog hook.
- `docs/features/agents-as-tools-routing.md`: the hand-back by code.
- `docs/features/voice-regression-corpus.md`: `candidates` 8, the exact
  "played", S1, and the layer's counts at M61-step2.

Resolver layer at `f45b8b5`: 92 rows.

- 86 played.
- 2 candidate: "Hotel Costes 3", whose album MA names "Hôtel Costes 3 -
  Etage 3"; and "Toys in the Attic" with no artist, where nine albums
  carry the name and Aerosmith's is first.
- 2 not found as meant.
- 2 strict xfails: the two "Orbital" rows.

## The retired config keys

`resolver.play_min_score`, `resolver.coverage_min` and
`resolver.candidate_min_score` (`tool_service/config_loader.py` `Resolver`,
`config/music.yaml`). The loader is strict, so a live `music.yaml` that
still sets one is refused and tool_service runs on built-in defaults.

- Dev's live file: the coordinator removed them before the build
  (`kronk-config/dev` `912d7a0`). Checked after the rebuild: no config
  rejection in `tool_service-dev`'s log.
- Production's live `music.yaml` still sets `play_min_score: 0.75` and
  `coverage_min: 0.80`. Production's `tuning.yaml` still has
  `max_rounds.music: 3`. Both are the coordinator's edits at the deploy,
  as the criteria's plumbing says.

## The before-bench (job 2, commit `0a5d865`)

`python3 scripts/music_stages.py bench --tag m61-graded --label m61s2-pre`
on dev at `1548945`, dry run. 47 rows, 0 skipped, exit 0. Files:
`docs/bench/music_stages_2026-12-14_m61s2-pre.{json,md}`.

- Accept sets: accepted 34, wrong 4, not_found 9.
- Rows whose "Then" is R or N (36): accepted 32, wrong 2, not_found 2.
- Rows whose "Then" is W or X (11): not_found 7, accepted 2, wrong 2.
- Endings: played 37, undecided 4, no_play_call 2, not_found 4.
- Latency, rows with no candidate round: n 37, p50 2.03 s, p90 3.88 s.
- Latency, rows with one candidate round: n 10, p50 4.34 s, p90 5.05 s.

Per row against the table's "Then" column (R right, W wrong, X refused
though the item existed, N refused correctly):

- **R, 35 rows:** 31 accepted. Not accepted:
  - 06 and 07 played the wrong "Just Like Fire": Spatoon AI's album, the
    AI-credited one, N3.
  - 36 ended undecided, then not found.
  - 47 ended undecided, then not found.
- **N, row 43:** not found, accepted as meant.
- **W, 4 rows:**
  - 20 played the wrong "Sea Monster" (Brutal Caesar and Tha Soloist), as
    Then.
  - 26 accepted (Fatboy Slim's "Weapon Of Choice"), better than Then.
  - 18 and 38 not found: 18 made no `play_music` call, 38 was a 502.
- **X, 7 rows:**
  - 14 accepted (Parov Stelar Radio after one round), better than Then.
  - 40 played an artist by literal name (`no_state`), wrong, worse than
    Then.
  - 09, 39, 42, 45 and 46 not found, as Then.

Ten rows had one candidate round: 09, 13, 14, 15, 16, 32, 36, 41, 46
and 47.

## The before-replay (job 2)

`python3 scripts/voice_replay.py --tag music --label m61s2-pre`, dev at
`1548945`. File: `docs/bench/voice_replay_2026-12-14_132950_m61s2-pre.json`.

- 162 rows selected, 63 not selected.
- Results: pass 137, xfail 15, skip 7, fail 2, xpass 1. Exit 1.
- Players unchanged: 16 checked.
- The two fails are HA-side. The blueprint's trigger answered `catchall`
  where the row expects `album`:
  - `inc-1119-get-a-grit-aerosmith-basement`
  - `inc-1204-sea-monster-album-office`
- xpass: `inc-1121-fatboy-slim-heard-as-two-sentences`.
- Skips: the `needs-context` rows and the YouTube Music link row.

The after-bench and the after-replay are the test agent's (not run here).

## The two dev checks (job 5)

The dev pair was rebuilt at `f45b8b5`:
`docker compose --profile dev up -d --build tool_service-dev orchestrator-dev`.

- Production's container set was unchanged across the rebuild.
- `MUSIC_DRY_RUN=1` in `tool_service-dev`; `/dev/api/status` reports
  `tool_service.music_dry_run: true`.
- In the containers: `tools.MAX_CANDIDATES` 8, `MAX_UNDECIDED` 2,
  `main.CANDIDATE_CAP` 8.

Both checks went through `POST http://localhost/dev/api/chat`. Traces were
read in Tempo.

1. **"Play the album Toys in the Attic by Aerosmith."**
   - Trace `d044c764db8087c0f3953f0318f6e405`, rid `5e40f6fb`.
   - Route: `music` (shortcut).
   - The music agent made one `play_music` call (query, artist, type
     album).
   - `music.resolve`: 18 candidates, outcome `exact`.
   - Reply: "Dry run: would play the album Toys In The Attic by Aerosmith
     on the Office speaker. Nothing was sent to the speaker."
   - 1.67 s.
2. **"Play Nutrivis Radio."** (row 42; Then X, accept Nujabes Radio.)
   - Trace `ab0bc6042f47398302ff26a938fdfb55`, rid `2b9ceb85`.
   - Route: `music` (shortcut).
   - `music.pandora_station` outcome `no_item`.
   - `music.resolve`: 50 candidates, outcome `candidates`.
   - `music.undecided` offered 8: Nujabes Radio first at 0.697, then Trip
     Hop, Tosca, Workout Hits, Portishead, Ramones, Santana and Eels
     Radio.
   - The model's second call was `pick` 0 (`music_pick_none`, offered 8).
   - Reply: "I couldn't play that. I couldn't find a station called
     Nutrivis Radio in Music Assistant. The closest I found was Nujabes
     Radio."
   - 1.90 s. One try.
   - Graded against the accept set this is `not_found`, the same as the
     before-bench. Before, it was a 502 with no list. Now the item was
     offered first, and the model refused it.

## Suite

`./scripts/run_tests.sh` at `f45b8b5`:

    9690 passed, 3 skipped, 34 xfailed, 6 warnings in 233.98s (0:03:53)

34 xfailed was 35 at job 1. `inc-1021-woodstock-from-pandora` lost its
`xfail.resolver`: see below.

## Not settled

- **Woodstock.** "Woodstock from Pandora" now plays the library's
  "WOODSTOCK Radio" (`library://radio/262`), an exact name under the radio
  rule. Before, it played "Sounds of Woodstock Radio" (264) as a fuzzy
  match. The row's own note says MA created a "WOODSTOCK Radio" on
  2026-10-21; it may be the junk song-seed station from that incident. If
  it is, the fix is removing it from MA's library. That is Drew's call,
  since no MA settings were touched here.
- **The note names the music specialist.** `HOME_PLAY_HANDBACK_NOTE` says
  "choosing among close matches is the music specialist's". That is a
  fact about the agents, but M62 says no code maps a note to an agent. The
  coordinator picks with or without that clause. Coordinator's ruling.
- **Prompts unchanged.**
  - `config/prompts/music.md` still says to call once more with `pick`
    after a list. The second search is offered only in the tool result
    text (the structural place, tenet 5).
  - `config/prompts/home.md` still names "playing music". Home still
    plays what the coordinator sends it (exact only), so the line is not
    false. The criteria name only the menu text.
- **Live pin changes, same items.** Some rows now say "the radio X" where
  they said "the Pandora station X", or the reverse; they drop "made new"
  because the snapshot's library now holds the station. "Mambo No. 5"
  plays the exact-named track, not "(a Little Bit of...)". "Hotel Costes
  3" and "Toys in the Attic" (no artist) are 502 not-founds in the pin,
  which asks for no candidates; with the music agent they are candidate
  rounds (resolver layer above).
- **The graded rows keep `expect.name: null`.** The resolver layer and
  the live pin skip them; the bench grades them.
- **Criterion 5's live part** (up to three coordinator-routed tries, and
  row 45 through dev) was not run: the brief's job 5 named two checks.
  It is the test agent's.
- **Grafana.** `dashboards/music.json` was regenerated. Only a panel
  description changed.
