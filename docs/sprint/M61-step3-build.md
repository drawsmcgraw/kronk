# M61-step3 build: the music agent's facts, read live each request

Build agent, 2026-12-14. Criteria: `docs/sprint/M61-step3-criteria.md`.

## What was built

| Commit | What |
|---|---|
| 8a9a7b4 | Before-replay on dev at HEAD (`docs/bench/voice_replay_2026-12-14_191101_m61s3-pre.json`) |
| e4d1ea0 | `GET /music/facts` (tool_service): five blocks, per-block outcome, 800 ms bound; three read commands; `taste.top_artists` through `db_readonly` |
| 791b994 | The music agent reads its facts: three reads under one 1 s bound, placement, fail soft, span attributes; tests |
| 7e43f1a | One station or playlist name per line; provider names for recent plays (found in the live read, below) |
| (docs) | `docs/features/voice-music-control.md`, this report |

Files:

- `tool_service/main.py`: `GET /music/facts` (`music_facts`, `_facts_*`,
  `MUSIC_FACTS_TIMEOUT_S = 0.8`). `MA_READ_COMMANDS` gains
  `music/recently_played_items`, `providers`, `config/providers` by exact
  name. `ma_read` refuses `config/providers` with `include_values` truthy
  before anything is sent (a structural guard beside the criteria's
  "never passes include_values true").
- `tool_service/taste.py`: `top_artists(limit, path)` reads through
  `db_readonly`; `profile()`'s ranking moved into `_ranked_artists`, shared
  by both, output unchanged.
- `tool_service/corpus_check.py`: `READ_COMMANDS` gains the same three
  names (`tests/test_music_reads.py` pins it equal to `MA_READ_COMMANDS`;
  the resolver never sends them).
- `orchestrator/agents.py`: `read_music_facts`, `MusicFacts`,
  `music_reads` (speaker list, facts, playing line under
  `MUSIC_READS_TIMEOUT_S = 1.0`), the block renderers and headers,
  `facts_parts`, `facts_span_attrs`; `speaker_context` no longer appends
  the heard line; `time_message` takes `extra` lines; music gets
  `playing_line=True`.
- `tests/test_m61s3_facts.py` (35 tests, new); `tests/conftest.py`
  (autouse `_no_facts_read`, marker `facts_read`, as M60's playing read);
  `tests/test_m56_fix1.py` (the heard-room tests now pin the time
  message); `tests/test_m60_playing.py` (music leaves the never-reads
  list).

## Criteria

**1. The 47**: the test's (after-bench).

**2. Each fact in the prompt** (`tests/test_m61s3_facts.py`, offline):
`test_each_block_sits_where_scope_3_puts_it` (system text ends with
speaker block, stations, playlists, taste; time message is time + playing,
heard room, recent, services, exact strings);
`test_the_system_text_is_the_same_bytes_across_time_room_playing_and_recent_plays`
(9:05 AM Kitchen with one line and recent list against 2:40 PM Office with
another: system text byte-equal, time messages differ);
`test_the_same_library_in_another_order_gives_the_same_bytes`;
`test_one_block_failing_leaves_the_others_and_the_run` (each of the five:
the block gone, the other four present, exactly one warning
`music facts: <block> left out of the music agent's prompt: MAError: boom`,
`music.facts.<block>=failed`, count 0, the play still made);
`test_everything_failing_at_once_still_plays_an_exact_match` (facts read
refused, speaker list 503, playing read failed: the system text ends at
`kronk_facts`, five warnings, all attributes `failed`, "Dry run: would play
…"); `test_a_hung_read_is_cut_at_the_bound`;
`test_the_three_reads_run_together` (three 0.3 s reads in under 0.6 s);
`test_the_span_carries_each_outcome_count_and_the_time`;
`test_a_music_run_under_the_coordinator_reuses_its_playing_read`;
`test_no_other_agent_gets_the_facts` (home, coordinator: no
`/music/facts` read, no header in any message).

**3. The route** (MA mocked at `ma_command`, so `ma_read`'s guard runs):
`test_the_route_answers_the_five_blocks`;
`test_one_ma_read_failing_marks_only_its_block` (each of the five MA
reads); `test_the_bound_holds` (a hung playlists read, bound 50 ms:
`{"outcome": "failed", "cause": "no answer within 50 ms"}`, the others
built, under 1 s); `test_config_providers_is_never_asked_for_values`
(`include_values` is `False` on the call);
`test_ma_read_refuses_config_providers_with_values` (nothing sent);
`test_a_provider_configured_but_not_loaded_reads_down`;
`test_the_taste_read_opens_the_database_read_only` (`taste.db` replaced by
a function that raises: the block still builds);
`test_a_missing_taste_database_fails_the_block_and_creates_nothing`
(neither the db nor the yaml file is created).

**4. Live on dev** (dev pair rebuilt at 7e43f1a, `MUSIC_DRY_RUN=1`,
`/dev/api/status` `music_dry_run: true`). Two requests, each with a direct
`GET /music/facts` in `kronk-tool_service-dev-1` beside it:

| | `/voice/api/chat` "Play Nujabes Radio. in the Kitchen" | `/api/chat` stamp `area=Kitchen`, "Play Nujabes Radio" |
|---|---|---|
| trace | e97002c5e43a5176c7a0f48a3b5473da | 48354df8574f2d8fb26c8ca03aa1ff9a |
| reply | "Dry run: would play the Pandora station Nujabes Radio on the Kitchen speaker. Nothing was sent to the speaker." | same |
| `music.facts.stations` / count | built / 50 | built / 50 |
| `music.facts.playlists` / count | built / 21 | built / 21 |
| `music.facts.recent` / count | built / 10 | built / 10 |
| `music.facts.taste` / count | built / 16 | built / 16 |
| `music.facts.services` / count | built / 5 | built / 5 |
| `music.facts_ms` | 50 | 49 |
| speaker list, playing | built (9 players); `none` ("Nothing is playing on any speaker."), 25 ms | built (9); `none`, 35 ms |
| round 1: `llama.prompt_n` / `cache_n` | 2,271 / 0 (634 ms prompt eval) | 5 / 2,256 (total 2,261) |

Direct reads beside them (before the voice request, between, after): 50,
21, 10, 16, 5, all `built`, every time; the route's own `ms` 36, 23, 27.
Counts match. Taste 16 = one genre word + 15 artists (love, never empty).

Where the heard room sits: Tempo keeps 500 characters of `kronk.input`,
not enough to see. So a throwaway process in `kronk-orchestrator-dev-1`
ran `agents.run_stream(AGENTS["music"], …)` under
`Origin(None, "Kitchen", clause=" in the Kitchen")` against dev's live
reads with a stub model (GETs only: no LLM call, no `/music` POST; file
removed after). Result: messages `system, system, user`; "request was
heard" in the system text: False, in the time message: True. System text
order: speaker block at 1,651, stations 2,460, playlists 3,496, taste
4,187, length 4,588. The time message:

```
[The local time is 2:37 PM EST. Nothing is playing on any speaker.]
This request was heard in the Kitchen.
[What the household asked to play lately, newest first: type, source: name]
radio, library: Nujabes Radio
radio, library: Groove Armada Radio
album, library: The Division Bell
radio, library: Anime Pop Radio
playlist, YouTube Music: Neo soul chill h hop
album, YouTube Music: A Momentary Lapse of Reason
artist, library: Massive Attack
album, library: Protection
track, library: Chocolate Cake For Breakfast
radio, library: Wilco Radio
[Music services in Music Assistant]
Up: Ambient Sounds, Local files, Music Assistant, Pandora, YouTube Music
Down: none
```

The `/api/chat` request carries no heard line: see deviation 1.

**5. Latency** (tokens; the bench p50 is the test's). Music round-1 prompt
tokens before, step 2's after-bench (46 rows with a music round 1):
p50 1,542, cached p50 1,530, 33 of 46 hit the cache; its one uncached row
1,343 tokens, 397 ms prompt eval. After, live: 2,271 uncached, 634 ms
prompt eval. About +730 tokens and +0.24 s when the cache misses; the
review's estimate for scope A was about +900 to +1,100 with the two tool
definitions of scope B, which are not in this step. The `/api/chat` request
after it hit the cache for 2,256 of 2,261. `music.facts_ms` 49 and 50 on
the two requests; the route itself 21 to 39 ms over six direct reads.

**6. Voice.** Layer one of the corpus is in the suite (passes). The
before-replay (`--tag music --label m61s3-pre`, dev at HEAD c661dc0,
whose code is `item-M61-step2`'s): 137 pass, 15 xfail,
7 skip, 2 fail, 1 xpass; 29 executed, 126 checked read-only; players
unchanged (16 checked). The same counts and the same rows as step 2's
after-replay (`voice_replay_2026-12-14_141834_m61s2-post.json`). The two
fails are read-only HA trigger checks, not Kronk code:
`inc-1119-get-a-grit-aerosmith-basement` and
`inc-1204-sea-monster-album-office`, each `ha.trigger` expected `album`,
actual `catchall`. The xpass: `inc-1121-fatboy-slim-heard-as-two-sentences`.
Skips: six follow-ups that need history (`inc-1017-try-playing-it-ytm`,
`inc-1126-play-that-album-pulse`, `m61g-07`, `m61g-08`, `m61g-39`,
`m61g-40`) and the typed link `inc-1019-ytm-link`. The after-replay is the test's.

**7. Docs.** `docs/features/voice-music-control.md`: new section "The
house's music, as facts with every music run" (the five facts and their
sources, placement and why, the reads and both bounds, fail soft, the span
attributes, the measured tokens and latency); the M56 paragraph says where
the heard line moved; the M60 paragraph adds music to `playing_line`; one
blog hook.

**8. Suite.** `./scripts/run_tests.sh`: `1 failed, 9744 passed, 3 skipped,
34 xfailed, 6 warnings in 235.20s`. The one failure is pre-existing, from
the ROADMAP, and fails the same at c661dc0 with this build stashed:

```
FAILED tests/test_m32_step2_fix1.py::test_every_other_shipped_entry_links_what_its_lead_names
E         Left contains 1 more item:
E         {'Code plays only an exact music match': {'lead names': ['M61-step2'],
E                                                   'links': ['M61']}}
```

`ROADMAP.md:158`, the M61-step2 shipped line (89cc5f5), names M61-step2
in its lead and links only M61's files. The coordinator's file; not
touched here.

## Deviations and questions

1. **Criterion 4's heard room on `/api/chat` cannot be built as written.**
   A heard line exists only for the music blueprint's hand-off clause on
   the speech mount (`main._handoff_origin`); `/api/chat` leaves the text
   alone (`test_chat_is_untouched`), and a `[kronk-origin]` stamp's area is
   the origin, not a heard line (`origin.heard_line` needs `handoff`, M56
   fix round 1, A1). So the `/api/chat` request carried a stamp
   (`area=Kitchen`): the play went to the Kitchen speaker through the origin
   rung, and the time message has no heard line, as before this step. The
   heard room was checked on the voice request and in the in-container run.
2. **Station and playlist format.** The first live read showed two station
   names with commas ("90s, 2000s, Today's Hits Radio", "Honey, I'm Good
   Radio"). A comma list splits them, so each block is a provider line
   ("Pandora:") with one name per line under it (commit 7e43f1a). Taste
   lists join with "; ". Same token cost as a comma list.
3. **"Genre rules" read as the yaml's `genres`** (word to genres: "chill:
   deep house; downtempo"). The standing `rules` (day, hour, room → what to
   play) are not in the block: the criteria's check lists "one genre rule
   … no rules" as two things, and the standing rules serve the genre plan's
   "play some music", which is unchanged.
4. **Recent plays' provider.** MA answers `library` for a library item and
   the provider instance id otherwise (`ytmusic--kGmHoQDn`); the route maps
   an instance id to MA's default name for its domain ("YouTube Music") and
   keeps `library` as it is.
5. **An empty block adds nothing** to the prompt (the criteria say what a
   failed block does, not an empty one); its attribute reads `empty`.
6. **Open: the learned artists are not filtered.** The top 15 are
   `/music/taste/profile`'s order, as the criteria's check lists them; an
   artist on the never list or blocked by the AI-artist review (M58) would
   still be listed there. None is today. Filtering is a coordinator call.
7. **The two read commands' MA user.** `music/recently_played_items` is
   read as Kronk's token's user (`drew`, admin), with no `userid`, as the
   coordinator's gate read did.
