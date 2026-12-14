# M61-step3 pass criteria: the music agent's facts, read live each request

Source: `docs/sprint/M61-criteria.md` (Drew, 2026-12-14; scope A, rulings
1.8 and 1.10/5, step plan 3) and decision #205 (Drew, 2026-12-14: "(a)
promote step 2 as is; re-measure the 47 at step 3 against a reachable
bar").

Handoff line: the music agent decides every play with the house's music in
front of it: the library's stations and playlists, what each speaker plays,
recent plays, the household's taste and which music services are up, each
read live per request.

**Tier 3**: the agent loop, the music path, voice. The design review is
M61's (`M61-review.md` section 5, ruled in `M61-criteria.md` 1.8 and
1.10/5); this step is section 7 item 3 of it and needs no second review.

## What was checked (coordinator, 2026-12-14)

- **Production and dev run `item-M61-step2`**; HEAD 89cc5f5, which differs
  from the tag by docs only. `MUSIC_DRY_RUN=1` on dev; live
  `max_rounds.music` is 4 on both instances.
- **What the music agent gets today** (`orchestrator/agents.py`
  `run_agent`): the built-in `music.md`, `kronk_facts`, the speaker block
  (M56, `speaker_context`) with the hand-off's heard-room line appended to
  it (`origin.heard_line`), the history, the time message. The M60 line
  (`playing_line`) is on the coordinator and home only. The speaker read
  and the playing read run one after the other.
- **Gate 1.8, recent plays: kept.** `music/recently_played_items` with
  Kronk's token (dev `MA_TOKEN`, a throwaway read-only script in
  `kronk-tool_service-dev-1`, nothing written): the token is MA user
  `drew` (admin). With `user_initiated_only: true`, `limit: 10` it returns
  the house's asks: Nujabes Radio, Groove Armada Radio, The Division Bell
  (album), Anime Pop Radio, Neo soul chill h hop (ytmusic playlist), A
  Momentary Lapse of Reason (album), Massive Attack (artist), Protection
  (album), Chocolate Cake For Breakfast (track), Wilco Radio. Without the
  flag it is ten Pandora station tracks, which say nothing. The answer is
  MA's `ItemMapping`: name, media type, provider; no artist.
- **Gate 1.8, services: kept.** The `providers` command answers with the
  token (`PROVIDERS_READ`): each loaded provider's type, domain, name and
  `available`. Music providers today: Music Assistant (builtin), Local
  files, Ambient Sounds, Pandora, YouTube Music, all available. A provider
  that failed to load is absent from that list, not marked unavailable
  (`mass.py get_providers_for_user`: initialized only); the configured
  set is `config/providers` (`CONFIG_PROVIDERS_READ`; values only with
  `include_values`).
- **Taste**: `data/music_taste.yaml` love and never empty, one genre rule
  (chill: deep house, downtempo), no rules. Learned top 15
  (`/music/taste/profile`): Pink Floyd, Parov Stelar, Orbital, Kruder &
  Dorfmeister, Moby, Tosca, Joey Pecoraro, Télépopmusik, Massive Attack,
  The Avalanches, Eels, Portishead, They Might Be Giants, Weezer, Wilco.
  `taste.profile()` opens the database with `db()`, which creates tables;
  `taste.db_readonly()` exists.
- **Read time on dev**: `/music/stations` 9 to 11 ms, `/music/playing` 7 to
  9 ms, `/music/players` 7 ms (three each).
- **Step 2's after-bench** (`docs/bench/music_stages_2026-12-14_m61s2-fix1.*`,
  commit 1d7e607, the tagged code) is this step's before-bench. Its
  after-replay was at the first test's code; no replay ran after fix
  round 1.

## Scope

1. **One read for the library facts.** A tool_service route,
   `GET /music/facts`, answers JSON with five blocks, each with its own
   outcome (`built`, `empty`, `failed`) and items:
   - `stations`: every MA library radio, name and provider (from
     provider_mappings, as `/music/stations` does), sorted by folded name.
   - `playlists`: every MA library playlist, name and provider, sorted.
   - `recent`: `music/recently_played_items` with `limit` 10 and
     `user_initiated_only` true, newest first: name, media type, provider.
   - `taste`: the yaml's love, never and genre rules, and the top 15
     learned artists, read through `taste.db_readonly()` (never `db()`;
     the facts read creates nothing).
   - `services`: each music provider MA has configured and enabled
     (`config/providers`, `provider_type` music, `include_values` false)
     with up or down from `providers` (`available`; configured but not
     loaded is down), by MA's provider name.

   `MA_READ_COMMANDS` gains `music/recently_played_items`, `providers`
   and `config/providers`, by exact name. A block whose read fails or
   runs past the route's bound (800 ms) is `failed` and the others still
   answer. Read live per request; no cache.
2. **The music agent's runs read it.** For a music run with a Turn (the
   gate the speaker block uses), the facts read, the speaker read and
   the playing read run together under one bound (1 s, as M56 and M60);
   the music agent gets `playing_line`, reusing a read the coordinator
   already made in the same request (M60's `PlayingScope`).
3. **Placement** (M61 ruling 1.10/5; review section 5):
   - System text, in this order after the speaker block: stations,
     playlists, taste. Same inputs, same bytes: no time, no room, no
     count that changes by the minute.
   - Time message, after the time: what plays (M60's line), the heard
     room (`origin.heard_line`, **moved** out of the speaker block),
     recent plays, the services line.
   - Each block opens with one line saying what it is (a fact: "Stations
     in the house's Music Assistant library"), never an instruction to
     the model (tenet 5). The music prompt is unchanged.
4. **Fails soft.** A failed block is left out of the prompt, logs one
   warning naming the block and the cause, and the run goes on. Span
   attributes on `agent.music`: `music.facts.<block>` (`built`, `empty`,
   `failed`) and `music.facts.<block>_count` for stations, playlists,
   recent, taste, services; `music.facts_ms`.
5. **No artist or album lists; nothing spelled for one mishearing**
   (Drew). Home, the coordinator and the other agents get none of these
   blocks.

Unchanged: the exact rule and the candidate round (step 2), home's
exact-or-hand-back, the genre plan, the refresh tool (step 4), the live
config.

## Out of scope

`refresh_music_library` (step 4). #129/#131's merge in
`litellm/hooks.py` (leftover #198). Leftovers #206 (the ".mp3" copy) and
#207 (the long same-name sentence). Home's prompt (#204).

## Pass criteria

1. **The 47, against a reachable bar** (decision #205). The bench on dev,
   dry run, one try per row, tag `m61-graded`, after the change; the
   before is step 2's after-bench (m61s2-fix1). The 11 that failed in
   production (W and X: rows 9, 14, 18, 20, 26, 38, 39, 40, 42, 45, 46):
   **at least 6 accepted**, and at least 3 of them among rows 14, 42, 45
   and 46 (the misheard stations the station list is for). The 36 others
   (R and N): **at most 5 not accepted** (step 2's figure). Across all 47:
   **at most 2 wrong plays reported as success** (step 2's figure). Why
   this bar: rows 9 (a genre call, ruling F4) and 18 (no play call)
   cannot be accepted by a pick, so 9 is the ceiling; rows 39 and 40 become
   reachable only through the facts (Nujabes Radio is on the station list
   and in the recent plays). A row that errors (gate, timeout, trace
   missing) is re-run once and stated. Wall-clock: about 5 minutes.
2. **Each fact in the prompt** (unit tests, tool_service mocked): each
   block reaches the system text or the time message where scope 3 puts
   it; two runs with different times, heard rooms, playing lines and
   recent plays have byte-equal system text; each block failing alone
   leaves the others and the run working, with its warning and
   `failed` attribute; all failing at once leaves a run that plays an
   exact match as today.
3. **The route** (unit tests, MA mocked): `/music/facts` answers the five
   blocks; one MA read failing marks only its block; the bound holds; the
   `config/providers` call never passes `include_values` true; a provider
   configured but not loaded reads down; the taste read opens the
   database read-only.
4. **Live on dev**: one music request through each shim
   (`/voice/api/chat`, `/api/chat`) with a heard room: the `agent.music`
   span carries all five `music.facts.*` as `built` with counts matching
   a direct read made beside it (today 50 stations, 21 playlists, 10 recent),
   and the heard room in the time message, not the system text.
5. **Latency** (M61 ruling 1.1): rows that end exact in both the
   before-bench and the after-bench, p50 within +0.4 s of the before
   (review section 5: about +0.3 s uncached for the added tokens); the
   music agent's round-1 prompt tokens before and after stated, with the
   cached share; `music.facts_ms` p50 stated.
6. **Voice**: layer one of the voice corpus in the suite; a live dev
   replay of the music rows (`scripts/voice_replay.py --tag music`)
   before (the build, at HEAD before its change) and after (the test):
   every row that passes before passes after, or the difference is named
   and graded. About 2 minutes a run. The spoken "Okay Nabu" test is
   Drew's at promotion.
7. **Docs**: `docs/features/voice-music-control.md` states the five facts,
   where each sits in the prompt and why (the cache), the read and its
   bound, the fail-soft rule and the span attributes; the measured added
   tokens and latency.
8. **Suite**: `./scripts/run_tests.sh` passes.

## Plumbing decided by the coordinator

- Names: `GET /music/facts`; blocks `stations`, `playlists`, `recent`,
  `taste`, `services`; attributes `music.facts.<block>`,
  `music.facts.<block>_count`, `music.facts_ms`.
- Whether the route's MA reads share one websocket or run concurrently is
  the build's choice; the 800 ms bound and per-block outcome are not.
- The build runs the before-replay at HEAD before changing code (M62's
  precedent). No before-bench: step 2's after-bench is at the same code.
  The after-bench and after-replay are the test agent's.
- No live config change.

## Testing never plays anything

Every music request on dev runs with `MUSIC_DRY_RUN=1`. No agent sends a
play, pause or volume command to a player, or any write to Music
Assistant. The three new read commands are reads (`LIBRARY_READ`,
`PROVIDERS_READ`, `CONFIG_PROVIDERS_READ`); `config/providers` is never
asked for values, and no provider config value is printed or logged.

## Rulings on the build (coordinator, 2026-12-14)

`M61-step3-build.md` (6ada163). Suite at 7e43f1a: `1 failed, 9744 passed`;
the failure was the coordinator's ROADMAP line for M61-step2 (its lead named
M61-step2, its links read M61), fixed by folding step 2 into M61's Shipped
entry as M58-step2 is folded into M58's.

- **1 (no heard line on `/api/chat`)**: accepted. A heard line exists only
  for a speech-mount hand-off (M56 fix round 1); criterion 4's `/api/chat`
  half checks the five facts, and the heard room is checked on the voice
  request.
- **2 (one name per line under a provider line)**: accepted; two live
  station names carry commas.
- **3 (genre words, not the standing rules)**: accepted.
- **4, 5, 7**: accepted.
- **6 (learned artists not filtered by never or the AI-artist block)**:
  none applies today (never is empty; the guard is off and nothing is
  blocked in the top 15). A leftover, not a round.

## Rulings on the test (coordinator, 2026-12-14)

`M61-step3-e2e.md` (524c87c): ITEM FAILS on criteria 1 and 5, no blocker,
no defect found. No fix round is ordered: neither miss has a fix inside
this step's scope.

- **F1 (criterion 1, misheard-station clause): 2 of 4, bar 3.** The rest of
  criterion 1 is met: W/X accepted 2 → 6 (bar 6), R/N not accepted 5 → 5,
  wrong played as success 2 → 2. Rows 39 and 40 moved because the model took
  "Nujabes" from the facts; 45 and 46 picked Nujabes Radio. Rows 14 and 42
  end as before: the right station is candidate #1 and on the station list,
  and the model picks 0, then the not-found names it as closest. More facts
  will not move that; a code pick or a floor would, and both are Drew's
  direction (decision #205's options b and c). The bar is the coordinator's
  own, set for #205, so the choice goes to Drew.
- **F2 (criterion 5): +0.42 s against +0.4 s**, measured once (n 19,
  median per-row delta +0.38 s; reads +40 ms, a cache miss +200 ms, the
  rest decode length). Within M61 ruling 1.1's +0.6 s for the item.
  Accepted as a stated limit.
- **F3, F4, F9**: sampling on single rows, within the bars. Noted.
- **F5** (the coordinator spoke a text tool call, replay row inc-1129, 1 of
  2 runs; 0 of 278 production voice runs): pre-existing, not this step. A
  leftover beside #201.
- **F6** (a recent YouTube Music search play cannot be named back): a
  leftover; recent plays carry name, type and provider by scope.
- **F7** (a name with a newline or ending in ":" would distort the layout;
  none of today's 71): noted, not recorded.
- **F8** (the doc's latency): the coordinator corrects the figure at
  promotion (doc only).
