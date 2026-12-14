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
