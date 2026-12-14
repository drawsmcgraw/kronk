# M61 pass criteria: the music agent decides every play with the house's music in front of it

Source: Drew, 2026-12-14, after "Nujabes Radio" failed by voice
(`docs/incidents/INVESTIGATION_2026-12-14_nujabes_radio.md`):

- "Don't add individual artists to the prompt. That's engineering around
  corner cases."
- "I thought we were already giving the music agent the station list. So
  far, we've added rooms/speakers and 'currently playing' to the music
  agents context. We should add the list of stations (and the ability to
  refresh the metadata in music assistant) but what else is useful
  information we should pass along? We keep doing this piecemeal. We need
  to treat it like the fuller use case that it is."
- "Since we're moving judgement to the model, do we need the scoring
  system in code? Do we have data that supports our keeping it?"
- On the proposal (six facts, two tools): "Makes sense"; "We're adding
  more context and at least one tool, not just the station list, right?"

Handoff line: the music agent decides every play with the house's music in
front of it (stations, playlists, what plays where, recent plays, taste,
which services are up), can search the library and refresh Music
Assistant's lists, and code scoring only ranks and plays exact matches.

**Tier 3**: the music path, routing, the agent loop and voice. Design
review required.

## What was checked (coordinator, 2026-12-14)

- **What the music agent gets today** (`orchestrator/agents.py`,
  `run_agent`): the system prompt (live `music.md` missing on production,
  so the built-in default), `kronk_facts`, the speaker list (M56,
  `speaker_context`), the hand-off's heard room, the conversation history,
  the time message. **Not** the M60 "what is playing" line:
  `playing_line=True` is set on the coordinator and home only. One tool,
  `play_music`.
- **The library** (read through dev's `ma_read`, 2026-12-14): 50 radios
  (all Pandora; names 908 characters), 21 playlists (561 characters;
  filesystem 7, builtin 9, ytmusic 5), 1,563 artists (22,568 characters),
  1,372 albums (30,022 characters). Stations and playlists fit in the
  prompt; artists and albums do not.
- **Taste** (`data/music_taste.yaml`, `data/music_taste.db`): the yaml's
  love and never lists are empty, one genre rule; the database holds
  1,541 learned artists, 50 stations, 43 feedback rows, 26 picks.
- **MA commands** (2.11.0b11, `controllers/music/controller.py`):
  `music/sync` (`media_types`, `providers`; starts background tasks; scope
  LIBRARY_MANAGE) and `music/recently_played_items` (`limit`,
  `media_types`, `queue_id`, …; LIBRARY_READ). `music/refresh_item`
  exists for one item.
- **The scoring, against real use.** Production music runs since the M42
  deploy (2026-11-28 16:38 UTC to 2026-12-14; `music_stages.py report`, 71
  runs) joined with the voice-run record. Leaving out the blueprint-only
  radio plays (10) and genre plays (handled by the genre plan, not the
  scoring), 47 named plays, graded by the coordinator from heard text
  against the spoken reply and the household's correction marks:

  | Outcome | n |
  |---|---|
  | right item played | 35 (8 of them misheard and still right) |
  | wrong item, reported as success | 4 |
  | refused, the item existed | 7 |
  | refused correctly | 1 |

  The 4: "Play the album. What am I doing in New Jersey?" → *The Album*
  (The Avalanches); "Sea Monster by Jellyfish" → *SEA MONSTER* (Jarriot
  Sudas); "Nujibus song music from YouTube Music" → *Music Detected* (Deep
  Forest); bare "Weapon of Choice" (likely the wrong recording, #155). The
  7: Nutrivis, Nugivus, Nugida's (Nujabes Radio), two "Nujibis" asks,
  "Tower of Stellar" (Parov Stelar Radio), "Asset Jazz". The one case
  where the model saw candidates ("Nugibus Radio", 2026-12-14 06:14), it
  picked Nujabes Radio. Code thresholds caused all 11 failures, in both
  directions: a title accepted with the artist or type word ignored, and
  near misses dropped (below `candidate_min_score` 0.70) before the model
  saw them.
- **Routing.** "playing Nugivus Radio." missed the music rule
  (`(?:play|start)\b` in `orchestrator/routing.py`), went `direct/default`,
  and the coordinator sent it to `ask_home`; home keeps `play_music`
  without the candidate round (M43 fix round 1, F3).
- **The M11 decision path** (`tool_service/music_decide.py`,
  `music_shadow.py`, `ReadOnlyMusic`) runs in shadow on every `/music`
  request (`MUSIC_SHADOW=1`), plays nothing, and logged 114 rows since
  2026-11-17. ROADMAP: "The M11 parser stays in shadow until it retires."

## Scope

### A. Facts with every music-agent run

Each read live per request (no cache across requests), bounded in time,
failing soft: a failed read leaves its block out, logs a warning and sets
a span attribute, and the run goes on. Fixed facts go in the system text
after the speaker list, sorted, so llama.cpp keeps the prefix cached;
facts that change by the minute go in the time message (M60's placement).

1. **Owned stations**: every MA library radio, name and provider.
2. **Library playlists**: every MA library playlist, name and provider.
3. **What each speaker plays**: the M60 line (`GET /music/playing`), and
   which room asked (already in the hand-off line). The music agent gets
   `playing_line`.
4. **Recent plays**: the last 10 from `music/recently_played_items`
   (name, artist, type).
5. **Household taste**: the yaml's love and never lists and genre rules,
   and the top 15 learned artists from `music_taste.db`.
6. **Which services are up**: MA's own provider availability, one line.

No artist or album lists. Nothing spelled for one mishearing (Drew).

### B. Two tools for the music agent

1. **`search_music`** (read only): a query and optional type; returns up
   to 8 ranked candidates (name, artist, type, provider, uri) from the
   library and the providers. Nothing plays.
2. **`refresh_music_library`**: `music/sync` for radios and playlists, all
   providers; waits (bounded) for the sync, then the station and
   playlist facts are read again for the rest of the run. For a named
   station or playlist that is on no list. At most once per request and
   a few times an hour (the build proposes the number); refused past
   that, with the reason. The only tool that writes to MA, and it writes
   only MA's library from its own providers.

`play_music` stays the only tool that plays.

### C. Code ranks; the model judges

1. **Exact match plays at once**: name equal after folding, and the
   artist and type equal when the user gave them. Everything else
   answers the music agent with the top ranked candidates, **no score
   floor** (at most 8), and the model picks one, picks from the facts,
   searches, or picks none. Code checks a pick is one it was offered or
   one on the facts' lists, and fails loud otherwise (tenet 5).
2. **Fuzzy auto-play and the threshold refusals go**: no play above a
   threshold without the model, no refusal below one. The resolver's
   scores stay for ranking.
3. **Every play reaches the music agent**: home loses `play_music`; a play
   the coordinator gets goes to `ask_music`. The design review weighs this
   against M43 fix round 1, F3.
4. **The M11 decision path retires**: `music_decide`, `music_shadow`,
   `ReadOnlyMusic`, `MUSIC_SHADOW`, their tests and the corpus's M11
   parser layer, and whatever else only they use. The ROADMAP line says so.

### Latency (tenet 12)

Exact asks: unchanged or faster (no shadow). A fuzzy or misheard ask: one
more music-agent round, about +1.6 s p50 (`llm_music_round_2` p50 1,652
ms) on today's 5.9 s p50 end of speech to playing. Context: about +700
tokens, the fixed part cached. A refresh: its wait, measured by the build
and stated in the feature doc.

## Out of scope

- The Whisper vocabulary prompt (Drew: no individual names).
- The HA blueprint's own plays (exact radio names it plays itself).
- The genre plan's picks.
- Any MA code change.

## Pass criteria

1. **The real asks, replayed.** The 47 graded named plays above, as
   corpus rows (text as transcribed, the item meant), through the dev
   music agent in dry run: at least 10 of the 11 failures now resolve to
   the item meant or, for one that does not exist, an honest not-found;
   no more than 1 of the 35 that were right now goes wrong. A rate, so the
   whole set; the bench is minutes, not tens of minutes.
2. **Each fact** is in the run's prompt (span attributes: built or
   failed, count) and a failed read leaves the run working.
3. **The tools**: `search_music` returns candidates and plays nothing;
   `refresh_music_library` syncs, re-reads, and its cap holds (tests with
   MA mocked). The live sync is the coordinator's, once, at promotion: one
   refresh on production through the tool's path, its time and its
   effect on the station list recorded.
4. **Code checks the pick**: a pick not offered and on no list is refused
   with a specific error (tenet 7).
5. **Routing**: a play the coordinator gets reaches the music agent
   ("playing Nugivus Radio." among the rows).
6. **The M11 path is gone** and nothing else breaks (the suite).
7. **Latency**: `music_stages.py bench` before and after on dev; exact
   asks no slower; the fuzzy ask's added round stated.
8. **Voice**: the voice corpus's layer one in the suite; a live dev replay
   (`scripts/voice_replay.py`) before and after; a spoken "Okay Nabu"
   test is Drew's at promotion.
9. **Docs**: `docs/features/voice-music-control.md` (or its music-agent
   doc) gains the facts, the tools, the exact-match rule and the latency;
   the investigation doc is closed with the fix.
10. **Suite**: `./scripts/run_tests.sh` passes.

## Testing never plays anything

Every music request on dev runs with `MUSIC_DRY_RUN=1`. No agent sends a
play, pause or volume command to a player, and no agent sends
`music/sync` or any other write to Music Assistant (the guard rails'
"read commands only" stands): under `MUSIC_DRY_RUN=1`
`refresh_music_library` logs what it would have synced and syncs nothing.

## Rulings on the design review (coordinator, 2026-12-14)

`docs/sprint/M61-review.md` (e3ae0b9). Checked: the live `music.yaml`
files both carry `decision:` (line 82, prod and dev); HA's config holds
`rest_command.kronk_music` (`/config/rest_command.yaml`) and nothing in
`/config` or `.storage` calls it, so `/music/voice` has no caller.

- **1.1 Latency: accepted.** Criterion 7 reads: exact asks no more than
  +0.6 s p50 over the before-bench; a non-exact ask's added round stated.
  Shadow removal is not counted as a saving.
- **1.2 Accept sets: accepted.** Each of the 47 rows carries its accept
  set (one uri, a set, or "honest not-found") in the corpus row before
  the first run; one try per row; the rate is over the 47.
- **1.3 / 2.3 A pick from the facts is an exact query.** No second pick
  mechanism; a numbered pick outside the turn's list keeps M43's refusal.
- **1.4 / 3 Home keeps `play_music`, exact only.** F3's reason holds
  (1 of 8 coordinator plays went to `ask_home` since 12-01). Home's menu
  text (`description`, `routing_hint`) drops "playing music"; home's
  `play_music` plays an exact match and nothing else; a non-exact play
  in home is **handed back** to the coordinator through M62's hand-back
  (Drew, 2026-12-14: "Handing the ask back is the right route"), which
  then sends it to `ask_music`. Scope C3 is replaced by this. M62 is
  promoted before step 2.
- **1.5 / 4 The M11 retirement**: as the review lists it. The `/settings`
  corpus check's music half is **replaced** by a resolver layer (each
  corpus play row through `/music`'s resolver offline on the snapshot:
  the exact rule plays the expected item, or the expected item is among
  the candidates), the corpus's offline music check from then on.
  `parse_sentence` stays. The coordinator removes `decision:` (and any
  retired `resolver` key) from both live `music.yaml` files at the
  deploy, dev first.
- **1.6 One cap: 8** candidates.
- **1.7 Round budget**: music `max_rounds` 4 (refresh, play, pick,
  refusal); the coordinator sets it in live `tuning.yaml` at step 4's
  deploy.
- **1.8 / 8.4 Recent plays and services are gated on one dev read**
  (step 3): `music/recently_played_items` added to `MA_READ_COMMANDS` and
  read once with Kronk's token (`user_initiated_only`, the HA user's
  id); kept if it shows the house's plays, else Kronk's own play record,
  else dropped with the reason. The services line kept if `MA_TOKEN`'s
  scopes read provider availability; else dropped with the reason.
  Commands added to `MA_READ_COMMANDS` by exact name only.
- **1.10 / 5 Placement**: as section 5; the heard-room line moves to the
  time message. #129/#131 stay separate (leftover with the review's
  figure).
- **2.1 The exact rule**: as section 2.1 (exactly one item after folding
  and provider merge; radio compares with one trailing "radio",
  "station" or "radio station" removed; M43 F7's artist rule kept; the
  model's query decides, `said` adds candidates and never vetoes).
- **2.2 Hidden fuzzy plays are in scope**: `_pandora_station` keeps only
  its library-exact branch; the literal play is for links and URIs only.
- **2.4** A station the account lacks: refresh once, then the not-found
  sentence naming the closest.
- **2.5 `/music/voice` retires** with M11 (no caller). HA's dead
  `rest_command.kronk_music` entry stays until an HA-side cleanup
  (leftover; a reload, never a restart, and its own step).
- **6 Refresh**: providers named (`pandora` for radio; `ytmusic` and
  `spotify` for playlists; never `filesystem_local`, which rescans the
  whole NAS); once per request, once per 10 minutes, skipped while a sync
  runs; 10 s wait bound.
- **8.1 `search_music` is dropped.** With no score floor `play_music` is
  the search: exact plays, anything else returns ranked candidates. The
  refresh is the new tool. Told to Drew.

## Step plan (one build each, in order)

1. **M61** (this item): retire the M11 path, the resolver layer for the
   `/settings` corpus check, `/music/voice`. No change to what `/music`
   plays.
2. **M61-step2**, after M62: code ranks, the model judges (C1, C2, the
   rulings above); the 47 rows into the corpus; bench before and after.
3. **M61-step3**: the facts (scope A), with the two gated reads.
4. **M61-step4**: `refresh_music_library`; the live sync at promotion.

Each step's criteria file is written from this file before its build.

## Rulings on the step 1 test (coordinator, 2026-12-14)

`M61-e2e.md`: PASSES, no blockers. No fix round.

- **S1** (a threshold-only `music.yaml` save meets reads the snapshot
  never recorded, and the row reads "newly failing" where it is "not
  judged"): carried into M61-step2's criteria, which moves those
  thresholds. A snapshot miss reports as "not judged", never as newly
  failing, and step 2 records the reads its new branches make.
- **N1** (`voice_tracer/convert.py:673` falls back to the retired
  `music.decide` span for a failed Kronk-path play's media type): a
  leftover; the `music.resolve` span carries it.
- **N2**: production's block is lines 79 to 135 of
  `kronk-config/prod/music.yaml`; removed before the deploy.
- **N3** (YouTube Music's search moved: Sea Monster, Just Like Fire by an
  AI-credited album at 1.01): step 2's exact rule and the 47-row bench.
- **N4** (pre-existing coordinator claim with no tool call): already an
  xfail row; nothing for M61.
