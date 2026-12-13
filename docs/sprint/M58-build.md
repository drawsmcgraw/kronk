# M58 build: the nightly AI-artist review and /ai-artists

Build agent, 2026-12-13. Criteria: `docs/sprint/M58-criteria.md`; review:
`docs/sprint/M58-review.md`. Feature doc: `docs/features/ai-artist-review.md`.

This step sends nothing to Music Assistant or any player. The only requests
that leave the house carry an artist name, to MusicBrainz and through
SearXNG. The dev night run (criterion 2) was not run; it is the test
agent's. The timer units were not installed. `../kronk-config/` was not
edited.

## What was built, file by file

**tool_service**

- `tool_service/ai_artists.py` (new): the store, the history read, the
  MusicBrainz client and the fact gatherer.
  - Store: `ai_artists.db` (env `AI_ARTISTS_DB`, default
    `/data/ai_artists.db`). Tables `verdicts` (key, name, verdict, reasons,
    sources, facts, signal, reviewed_at, review_after), `decisions` (key,
    name, decision, at), `queue` (key, name, first_seen, attempts,
    last_outcome) and `runs` (id, started/finished, status, history
    window, stats JSON). Keys are `music_resolve.fold` of the name.
  - `blocked_keys()` opens the file read-only. It never creates it, and on
    a missing file or any error it returns an empty set, so picks never
    fail because of the store.
  - `history_window`, `played_artists` (keeps `app_id == "music_assistant"`,
    drops "Various Artists" and the like), `read_history` (B4's call:
    `significant_changes_only=0`, `filter_entity_id`, `end_time`).
  - `enqueue` and `queue_list`: the skip rules (loved, blocked or
    dismissed, reviewed within the interval) and the retry order.
  - Writers: `write_verdict`, `note_attempt`, `queue_parts`, `run_start`,
    `run_update`.
  - Readers: `page_data`, and `decide` (block / dismiss / unblock).
  - `MusicBrainz`: one client and one `asyncio.Lock` limiter.
    - 1.1 s between requests; user agent `kronk-music-check/1.0`.
    - A 503 waits its Retry-After (cap 5 s), four tries in all.
    - 404 is "no entry". Requests and busy answers are counted.
    - The module-level `MB` instance is shared by the fact gatherer and
      the agent's lookup route.
  - `mb_search` (exact by fold on name or alias), `kept_release_group`
    (Album or EP, not Compilation or Live), `release_stats` (total, last
    90 days, most in any 60 days with its dates, first appearance,
    months since), `mb_artist_facts`.
  - `web_search`: one SearXNG query, `"<name>" AI generated music`. A
    result is marked `ai` when its text names the artist and matches
    `AI_WORDS`.
  - `split_parts`, `render_sheet` (dates in ISO and "Month YYYY",
    absences, the A3 match count, MBID and other candidates),
    `lookup_text` (the agent tool's answer).
  - `gather_facts` never raises; it names a failed source on the sheet.
- `tool_service/main.py`:
  - Routes `GET /ai_artists`, `POST /ai_artists/decide/{action}`,
    `POST /ai_artists/run/start`, `POST /ai_artists/run/{id}`,
    `POST /ai_artists/candidates`, `POST /ai_artists/parts`,
    `GET /ai_artists/facts`, `GET /ai_artists/musicbrainz`,
    `POST /ai_artists/verdict`, `POST /ai_artists/attempt`.
  - `_genre_plan_inner` puts `blocked` (the store's block list) on the
    taste document the pickers read.
- `tool_service/taste.py`: `is_blocked(name, blocked)` matches the fold
  key, or the fold with a trailing " Radio" removed.
  - `local_genre_picks` skips a blocked artist before the love bonus, the
    seeded station and the genre stations.
  - `provider_genre_picks` skips blocked names.
  - Named plays do not go through either function.
- `tool_service/Dockerfile`: copies `ai_artists.py`.

**orchestrator**

- `orchestrator/ai_artist_review.py` (new): the run.
  - `signals`: the four signals of scope 3.
  - `check_verdict`: the verdict check, a pure function.
  - `Pacer`: SearXNG spacing.
  - `run_agent`: runs `artist_check` with the sheet as its first message
    and returns the last valid `record_verdict` and the tool log.
  - `review_one`: one artist, one span.
  - `run_night`: candidates, the loop, the deadline, the cap and the
    failures-in-a-row stop, with stats saved after every artist.
  - `start` and `running`: the single background task.
  - `next_deadline` and `last_run_line`.
- `orchestrator/ai_artists_api.py` (new):
  - `GET /ai-artists` serves the page.
  - `GET /api/ai_artists` forwards and adds `running`.
  - `POST /api/ai_artists/{block|dismiss|unblock}` forwards to the store.
  - `POST /internal/ai_artists/run` answers 202, or 409 while a run is
    going.
  - `POST /internal/ai_artists/check` runs one artist, writes nothing,
    and was used for calibration.
  - Both `/internal/` routes refuse a proxied request with 403 and a
    sentence naming `scripts/ai_artist_review.sh`.
- `orchestrator/static/ai_artists.html` (new): For review (Block and
  Dismiss), Blocked (Unblock, and an "also on love: block wins" badge),
  Last run.
  - Data calls are relative (`api/ai_artists`).
  - Viewport meta, `overflow-wrap: anywhere`.
  - All text is escaped; a link is made only for http(s).
- `orchestrator/agents.py`:
  - `AGENTS["artist_check"]`: tools `musicbrainz_lookup`, `web_search`,
    `fetch_url`, `record_verdict`; terminal `record_verdict`;
    `tools_required`; `no_answer`.
  - `_AGENT_TOOL_EXCLUDE` gains it.
  - A `tool_log` ContextVar that `run_stream` appends each executed call
    to (tool, args, result, failed). This is how the verdict check sees
    the tool results.
  - `_terminal_speech` passes the "Verdict recorded:" line through.
- `orchestrator/tools.py`: `musicbrainz_lookup` (calls
  `/ai_artists/musicbrainz`) and `record_verdict`, which checks the
  verdict enum and the list shapes in code. A malformed call returns a
  failed result with `continue_turn=True`, so the model can correct it.
  Both are in `READ_ONLY_TOOLS`.
- `orchestrator/prompt_defaults.py` and `config/prompts/artist_check.md`:
  the prompt. The .md is written from `file_text("artist_check")`.
- `orchestrator/model_lock.py`: `BATCH`, the `batch` ContextVar, and a
  rank order voice < display < batch, applied after the existing
  display-overtake check.
- `orchestrator/config_loader.py`: `MaxRounds.artist_check = 4`,
  `PerToolTimeouts.musicbrainz_lookup = 45` and `record_verdict`, and an
  `AiArtistReview` model. Its defaults are `run_deadline` "06:30",
  `max_artists` 100, `review_days` 90, `unsure_review_days` 30,
  `searxng_spacing_s` 3.0, `burst_releases` 4, `new_artist_months` 24,
  `max_failures_in_a_row` 3.
- `orchestrator/main.py`: includes the router. `orchestrator/pages_api.py`:
  `/ai-artists` in `PAGES`.

**Other**

- `config/tuning.yaml`: `agent_loop.max_rounds.artist_check`,
  `tool_timeouts.per_tool.musicbrainz_lookup`, and the `ai_artist_review`
  section. It sits before `model_lock`: placed after it, the M21s2 deploy
  test's appended key landed inside the wrong section.
- `nginx/nginx.conf`: `location ^~ /internal/` and `^~ /dev/internal/`
  return 404.
- `scripts/ai_artist_review.sh` (new): `prod` or `dev [--cap N]`. It runs
  `docker exec` with a POST to the orchestrator's own localhost and exits
  0 on 202, 3 on 409, 1 otherwise.
- `systemd/kronk-ai-artist-review.service` and `.timer` (new): oneshot,
  `SuccessExitStatus=3`, `OnCalendar=*-*-* 04:20`, not Persistent. Not
  installed.
- `README.md`: the `artist_check` row in the agent table, the timer in the
  service map, and the model line.
- `docs/features/ai-artist-review.md` (new, with Blog hooks).
- `docs/features/model-locks.md`: the batch class.
- Tests:
  - `tests/test_m58_ai_artists.py` (new, 43 tests).
  - Existing tests updated for the new agent, tools and page:
    `test_m21_pins.py`, `test_m43_music_agent.py`, `test_m57_pages_hub.py`,
    and `test_tool_failure_flag.py`. The last one leaves out
    `record_verdict`, which makes no HTTP call.
  - `tests/conftest.py` points `AI_ARTISTS_DB` at a temp file.

### Criteria to tests

| Criterion | Where |
|---|---|
| 3 verdict check | `test_verdict_check_*`: a pass, an invented number, an invented URL, a number word; the discarded one logged, counted and retried (`test_a_discarded_verdict_*`) |
| 4 page | `test_page_*`: registered in `PAGES`, relative calls, viewport; block, dismiss and unblock through the routes; live on dev, below |
| 5 picks | `test_blocked_*`: local and provider picks, "<artist> Radio", loved and blocked; a named play still dry-run plays |
| 6 off chat | no `ask_artist_check`, no rule routes to it, the nginx lines, proxied 403 |
| 7 batch lock | voice, then display, then batch; the ContextVar stays in its task |
| 8 telemetry and failure | one trace, a span per artist; a MusicBrainz or SearXNG failure named on the last-run line; three in a row stop the run; a restart marks the run interrupted |
| 9 never sends | `ma_command` and `ha_call_service` patched to record: the night and every page action make zero calls |

## Plumbing the criteria did not decide

1. **A queue table.** Artists read but not decided (left at the cap or the
   deadline, a failed source, a discarded verdict, no verdict) sit in
   `queue` with an attempt count.
   - Each night takes fewest attempts first, then oldest, then by key.
   - There is no give-up limit (see Unsettled).
2. **The history window.** A later run reads from the last read's end,
   but always at least the last 24 hours, and never more than 10 days.
   So a missed night is caught up, and an early run still covers a day.
3. **A failed source** (MusicBrainz or SearXNG) leaves the artist queued
   and is named on the last-run line. Three in a row stop the run
   (`max_failures_in_a_row`): a dead source should not burn the night.
4. **`max_artists` default 100.** Facts run about 11 s an artist (below),
   so 100 artists take about 20 minutes, well inside 04:20 to 06:30.
   The first night reads about 338 artists. The queue clears over about
   four nights.
5. **Joined names (A1).** The whole string is looked up first. With no
   exact MusicBrainz artist, and a string that joins names on " & ", ",",
   " feat. ", " ft. ", " x " or "/", it is recorded as `split`, and its
   parts are queued and reviewed in the same run.
6. **SearXNG pacing.** Only the fact gatherer's query is paced (3 s). The
   agent's own `web_search` calls are not. In calibration the agent made
   none: 17 of 17 runs called only `record_verdict`.
7. **`/internal/ai_artists/check`**: one artist through facts, the signal
   test and the agent, with `force_agent` to bypass the gate. It writes
   nothing. Calibration ran on it; the test agent can use it too.
8. **The tool log** for the verdict check is a ContextVar that `run_stream`
   appends to. The loop's control flow is unchanged.
9. **`record_verdict` validation** returns a malformed call to the model
   rather than ending the run with nothing.
10. **Skip set** `NOT_ARTISTS`: "", "various artists", "unknown artist",
    "unknown", "va".
11. **The run's trace.** Started by the internal POST, the root
    `ai_artists.run` span sits under that request's server span, and the
    run is still one trace.
12. **`GET /api/ai_artists` creates the store file**, with empty tables,
    on first call. `blocked_keys` never does.

## MusicBrainz: the first request (A9)

2026-12-13T22:46:19Z, from the host with curl: user agent
`kronk-music-check/1.0`, artist search "Tycho".

- **HTTP 503**, body
  `{"error": "The MusicBrainz web server is currently busy. Please try again later."}`.
  Headers `retry-after: 1`, `x-ratelimit-zone: global`,
  `x-ratelimit-who: global`.
- The same request 5 s later: **HTTP 200**, `x-ratelimit-limit: 400`,
  `x-ratelimit-remaining: 97`.

**My reading: a global busy limiter, not a refusal of the generic client.**
The zone is `global`, not per-client, and the next request was served. So
I built on and did not stop. The coordinator should check this reading.

Over the build, at 1.1 s spacing, the two dev tool_service containers'
logs show 165 answers 200 and 131 answers 503. Every artist's facts
completed: the client waited out the 503s within four tries. A
four-in-a-row 503 is a named failure, "MusicBrainz busy (HTTP 503) 4 times
in a row", and the artist stays queued.

## Calibration (criterion 1)

**How it was run.**
- Dev pair, `POST /internal/ai_artists/check` with `force_agent: true`,
  one artist at a time. Nothing was written to any store.
- `force_agent` sends every artist to the agent, gate or no gate.
- The "Signal" column is what the gate would have said. It was computed
  with the build's thresholds at the time (burst 4, new 12 months).
- The final thresholds' effect is under the table.

**Who is in the set.**
- The humans are lo-fi and beat producers. All ten are exact matches in
  the house's 10-day HA history (338 artists, read 2026-12-13, read-only).
- Ta-ku and J Dilla were picked by fact sheet from a wider facts-only
  sweep of 18 lo-fi and hip-hop producers: they are the two whose sheets
  trip the burst signal. Both are in the house history.

| Artist | Label, source | Signal | Verdict | Reasons (abridged) |
|---|---|---|---|---|
| The Velvet Sundown | AI: [Rolling Stone](https://www.rollingstone.com/music/music-features/ai-band-the-velvet-sundown-confirm-ai-1235379354/) | web: 3 | **likely_ai** | MB tags "ai", "ai-generated"; Berklee and Rolling Stone call it AI; the band's bio says "synthetic music project" |
| Breaking Rust | AI: [Billboard](https://www.billboard.com/pro/ai-artists-breaking-rust-country-music-chart-reactions/) | web: 5 | **likely_ai** | MB tags; Wikipedia "AI-generated country music project" |
| Xania Monet | AI: [CBS News](https://www.cbsnews.com/news/meet-the-woman-behind-chart-topping-ai-artist-xania-monet-i-look-at-her-as-a-real-person/) | web: 4 | **likely_ai** | MB "AI character"; Wikipedia; Forbes; made with Suno |
| Aventhis | AI: [MBW](https://www.musicbusinessworldwide.com/that-ai-artist-with-over-1m-listeners-on-spotify-his-music-was-created-with-suno-says-expert-report/) | **no MB entry**, web: 3 | **likely_ai** | MBW: AI-generated tracks, 1M listeners; aipopdb: Suno and Riffusion |
| Cain Walker | AI: [Billboard](https://www.billboard.com/pro/ai-artists-breaking-rust-country-music-chart-reactions/) | web: 4 | **likely_ai** | MB tags; RouteNote "AI music project"; SlopTracker |
| The Devil Inside | AI: [MBW](https://www.musicbusinessworldwide.com/that-ai-artist-with-over-1m-listeners-on-spotify-his-music-was-created-with-suno-says-expert-report/) | web: 1 | **likely_ai** | MB tags; MBW "created with Suno"; no label, no Wikipedia |
| 19s Soulers | AI: [SlopTracker](https://sloptracker.org/artist/19s-soulers) | **no MB entry** (web: 0 then; 2 after the AI_WORDS change) | **likely_ai** | no MB entry; SlopTracker; aipopdb: Spotify "AI Persona", Suno v4.5 |
| Tomppabeats | human: MB Person (FI), house history | none | human | MB Person, Helsinki; labels; Bandcamp |
| Philanthrope | human: MB, house history | none (burst 3) | human | since 2014; 35 albums/EPs; labels |
| Psalm Trees | human: MB Person (ZA), house history | none | human | Person, ZA; since Dec 2017; producer |
| Jazzinuf | human: MB, house history | none | *discarded* | `source not seen: https://www.bandcamp.com/music` |
| idealism | human: MB Person (FI), house history | none | human | Person, FI; since 2016; 10 albums/EPs |
| potsu | human: MB, house history | none | *discarded* | `source not seen: https://www.youtube.com/channel/UCxBu7h_ACXyfvnpG_rQKI9w` |
| Birocratic | human: MB, house history | none | human | since 2012; labels; own site |
| Joey Pecoraro | human: MB, Wikipedia, house history | none | human | since 2014; 12 albums/EPs; Wikipedia |
| **Ta-ku** | human: MB Person, Wikipedia, house history | **burst: 4** (Jan 9 to Feb 4 2013) | human | Person; career since 2009; Wikipedia |
| **J Dilla** | human: MB, house history | **burst: 4** (2015-02-07) | human | 43 albums/EPs since 1997; Bandcamp, Discogs, AllMusic |

**Result against criterion 1.**
- 7 AI acts: 7 likely_ai.
- Two of them are absent from MusicBrainz: Aventhis and 19s Soulers.
- 10 humans: 8 human, 2 discarded, **none likely_ai**.
- The two burst-tripping humans, Ta-ku and J Dilla, were decided human
  by the agent. The gate did not decide them.
- The two discards are the verdict check working. Each verdict cited a
  URL that was in neither the fact sheet nor a tool result: the model
  wrote it from memory. In a nightly run those two artists have no signal
  and never reach the agent.

**Thresholds chosen.**
- **`burst_releases: 4`** (unchanged). In the facts-only sweep of 18
  producers, the other sixteen peaked at 1 or 2 albums or EPs in any 60
  days; Ta-ku and J Dilla reached 4. In the calibration set, Philanthrope
  reached 3. Lowering the threshold to 3 sends acts like Philanthrope to
  the agent for nothing.
- Three producers in the sweep (Sofugeo, masalachai3, Uyama Hiroto) have
  no MusicBrainz entry. "No MusicBrainz entry" will send such humans to
  the agent, which then decides them. This is expected.
- **`new_artist_months: 24`** (was 12).
  - Three reported AI acts on MusicBrainz debuted 14 to 18 months before
    calibration: Breaking Rust 2025-10, Xania Monet 2025-08, Velvet
    Sundown 2025-06. At 12 months none of them trips "new", and a night
    whose SearXNG snippets miss would record them `no_signal` for 90
    days.
  - At 24 all three trip it regardless of search.
  - No calibration human debuted within 24 months.
  - One house act from the facts-only sweep, tuki. (first release
    2025-01, 23 months), would now go to the agent. The cost is about
    4.4 s of model per such act.
- **`AI_WORDS`** gained "made (fully|partially|fully or partially) with
  generative AI" and "AI Persona". Before the change, 19s Soulers'
  SlopTracker page did not count. Afterwards it counts 2 hits.
- Re-checked after the change (facts only, paced): the ten humans still
  count 0 search hits each.
- Before calibration, `AI_WORDS` had already been narrowed. The first
  sheet (Tycho) counted fans' "AI music video for Awake by Tycho" as a
  report about Tycho. The pattern now needs a phrase that calls the act
  AI.

## Time per artist on dev

17 agent runs:

| | median | range |
|---|---|---|
| Facts (MusicBrainz and SearXNG) | 11.2 s | 2.4 to 13.9 s |
| Model | 4.4 s | 3.4 to 5.5 s |

- Every model run was one round, a single `record_verdict` call, with
  about 2 400 prompt tokens. The model_lock event showed class `batch`.
- In the re-check pass, MusicBrainz took a median 10.1 s and SearXNG
  0.54 s.
- MusicBrainz dominates: four to ten requests at 1.1 s, plus the 503
  waits.
- An artist with no MusicBrainz entry takes 2 to 6 s.

Criterion 2's estimate needs both figures changed for the test agent:

- It assumed about 8 s of facts and 25 s of model per artist. Measured:
  about 11 s of facts and about 4.5 s of model.
- A 60-artist dev night is therefore about 11 to 13 minutes of facts,
  plus about 5 s for each artist with a signal.

## Live checks on dev

The dev pair was rebuilt with
`docker compose --profile dev up -d --build tool_service-dev orchestrator-dev`,
with `MUSIC_DRY_RUN=1` checked before each rebuild.

- `GET /dev/ai-artists`: 200 `text/html`.
- `GET /dev/api/ai_artists`: `{"review":[],"blocked":[],"last_run":null,"queued":0,"dismissed":0,"running":false}`.
- `/dev/api/pages` lists `/ai-artists`.
- `POST /dev/api/ai_artists/block {"key":"nobody"}`: 404,
  `tool_service: no reviewed artist with key 'nobody'`.
- `POST /dev/internal/ai_artists/check` through nginx: **403** from the
  orchestrator, not 404.
  - nginx.conf mounts from the release directory, so the new `location`
    lines take effect only with the next deploy.
  - Criterion 6's 404 is for the test agent to check after the
    coordinator deploys.
- Both shims on dev: `/dev/api/chat` answered "Four.";
  `/dev/voice/api/chat` answered "The answer is four."
- Dev's startup warning names `config/prompts/artist_check.md` as missing
  from `kronk-config/dev`, and the built-in default is in effect. This
  is expected until the coordinator copies the prompt in.

## Suite

On the committed tree (92bb4d4), `./scripts/run_tests.sh`:

```
9594 passed, 3 skipped, 65 xfailed, 6 warnings in 241.51s (0:04:01)
```

Before the commit, the same tree gave
`1 failed, 9593 passed, 3 skipped, 65 xfailed`. The failure was
`tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`:
`{'GONE': ['items[M58].steps[M58-build.md]']}`. That test imports the work
state at HEAD and compares it with the working tree, so an untracked
report counts as GONE. It passes once the report is committed.

The first full run, before the last fixes, gave
`5 failed, 9593 passed, 3 skipped, 65 xfailed`.

- Four failures: `test_tool_failure_flag` had an HTTP-failure case for
  `record_verdict`, which makes no HTTP call.
- One failure: `test_m21s2_deploy` appended a key at the end of
  `tuning.yaml`, which then landed in my new section instead of
  `model_lock`. Fixed by placing `ai_artist_review` before `model_lock`.

## Unsettled

1. **MusicBrainz 503s.** About 44 % of requests came back "busy" (global
   zone), and every one was waited out. If the coordinator reads A9's
   "throttles" to cover this, it goes to Drew. I read it as the service's
   normal state, not a throttle of this client.
2. **MusicBrainz tags as a signal.** All five calibration AI acts on
   MusicBrainz are tagged "ai" or "ai-generated" there. So is Sienna Rose
   (a facts-only lookup). Three other reported acts on MusicBrainz have
   no tags at all: Eddie Dalton, River Cain and Damon Price. The tag is
   free, since it is already on the sheet, and strong where present. Criterion 3 names four signals, so I did not add a
   fifth. Coordinator's call.
3. **No give-up limit on retries.** An artist with a signal whose verdict
   is discarded every night is retried every night. It sorts behind
   fresher artists, but it costs a model call each time. A limit (say five
   attempts, then `unsure`) would be one line. Coordinator's call.
4. **Agent searches are not paced.** Calibration saw none. If the test
   night shows the agent searching, its calls should share the pacer.
5. **Namesakes (A3).** "The Second Voice", an AI act in beatintel's list,
   resolves on MusicBrainz to a Zambian rapper. The sheet shows the
   disambiguation and the match count, but a single exact namesake looks
   like the real act. This is a known limit of name matching, not
   handled further.
6. **Backups.** `ai_artists.db` is not in `scripts/backups.py`'s file
   list. Drew's block and dismiss decisions live only there. I left
   backups alone because they are outside this item. Coordinator's call
   whether to add it with this item or later.
7. **`data/dev/ai_artists.db` exists.** It was created at 18:09 by my
   `GET /dev/api/ai_artists`, and all four tables are empty. With no row
   in `runs`, the test agent's first dev run is still a first run and
   reads 10 days. I left the file alone (no hand edits to `./data`).
8. **Prompt file in the live config.** `config/prompts/artist_check.md`
   needs copying into `kronk-config/dev` before the test and
   `kronk-config/prod` at promotion, per the criteria. Until then the
   built-in default runs, with a startup warning.

## Follow-up: coordinator rulings on Unsettled 2, 3 and 6

Rulings 1, 4, 5, 7 and 8 asked for no change.

- **A fifth signal: MusicBrainz AI tags (2).**
  - `mb_artist_facts` sets `ai_tags`: the matched artist's tags whose
    case-folded name is exactly `ai` or `ai-generated` (`AI_TAGS` in
    `tool_service/ai_artists.py`), taken from all its tags.
  - A matching tag outside the sheet's top eight is appended to the tag
    list, so the sheet always shows what tripped the signal.
  - `signals()` adds `MusicBrainz tag: <tags>`.
  - Test: `test_a_musicbrainz_ai_tag_is_a_signal`. An "AI-Generated" tag
    ranked eleventh trips the signal and is on the sheet; "ai music" does
    not trip it.
- **Give-up limit (3).**
  - New key `ai_artist_review.max_attempts`, default 5, in code and in
    `config/tuning.yaml`.
  - `POST /ai_artists/attempt` now returns the artist's attempts.
  - When a discarded or never-recorded verdict brings the attempts to
    `max_attempts`, the run writes `unsure` with the reason "no checked
    verdict after 5 tries". The re-review interval is `unsure_review_days`.
  - The last-run line says "(N unsure after 5 tries with no checked
    verdict)". The run's stats gain `gave_up` and `max_attempts`.
  - The count is the queue's `attempts`, which also counts nights the
    artist's facts failed. The give-up only fires on a discard, so a
    failed source alone never writes a verdict.
  - Test: `test_after_max_attempts_a_discarded_artist_is_written_unsure`.
    It checks five nights of discards, the unsure verdict and its reason,
    the page listing, and no model call the next night.
- **Backups (6).**
  - `scripts/backups.py` `file_sources` copies `repo/data/ai_artists.db`
    as kind `sqlite`, through SQLite's online backup like `solar.db` and
    `music_taste.db`.
  - It is not on the required list. Until the first production run or
    page visit creates the file, each backup reports it as "missing: no
    such file", a reported gap that does not make the run INCOMPLETE.
  - `tests/test_m16_backups.py` checks the file is in the tar and in the
    MANIFEST as a `sqlite backup`.
  - `docs/features/backups.md` lists the file.
- `docs/features/ai-artist-review.md` describes the fifth signal and the
  give-up limit.

`./scripts/run_tests.sh` on the final tree:

```
9596 passed, 3 skipped, 65 xfailed, 6 warnings in 241.14s (0:04:01)
```
