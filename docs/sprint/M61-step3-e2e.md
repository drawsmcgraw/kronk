# M61-step3 end-to-end test

Test agent, 2026-12-14. Graded against `docs/sprint/M61-step3-criteria.md`
(with the coordinator's rulings on the build) on the build in
`docs/sprint/M61-step3-build.md`.

**Verdict: ITEM FAILS** (criteria 1 and 5)

| # | Criterion | Verdict |
|---|---|---|
| 1 | The 47, against a reachable bar | **FAIL** on one clause. W/X accepted **6 of 11** (bar ≥ 6: met), but only **2** among rows 14, 42, 45, 46 (bar ≥ 3: **missed**). R/N not accepted **5 of 36** (bar ≤ 5: met). Wrong played as success **2 of 47** (bar ≤ 2: met). |
| 2 | Each fact in the prompt (unit tests) | Pass (tests read; each fails when its job is undone) |
| 3 | The route (unit tests) | Pass (tests read; each fails when its job is undone) |
| 4 | Live on dev | Pass. Five `music.facts.*` `built` on both shims, counts 50 / 21 / 10 / 16 / 5 equal to a direct read; heard room in the time message, not the system text |
| 5 | Latency | **FAIL** by 0.02 s. Rows exact in both (n 19): p50 **1.35 s → 1.77 s, +0.42 s** (bar +0.4 s). Round-1 tokens p50 1,542 → 2,273; cached share 72.1 % → 70.4 %; `music.facts_ms` p50 48 |
| 6 | Voice replay | Pass with one graded difference: `inc-1129-search-ytm-lofi-chill-hop-radio` pass → fail (coordinator spoke its tool call as text; the music agent never ran; passes on one re-run). Not this step's code (F5) |
| 7 | Docs | Pass; the measured latency should take this bench's figure (F8) |
| 8 | Suite | Not run here (the coordinator's, before the tag) |

## Setup

- Dev pair runs HEAD `34116db`; the code is the build's `7e43f1a` (HEAD
  differs by docs only). `agents.py`, `tools.py`, `main.py` (orchestrator)
  and `tool_service/main.py` matched their container copies by sha256; no
  rebuild.
- `MUSIC_DRY_RUN=1` in `tool_service-dev`, `/dev/api/status`
  `music_dry_run: true`, checked before the first request and again before
  the break tests. Nothing was played. The replay found 16 players unchanged.
- llama.cpp `gemma-4-e4b` runs 4 slots (`/slots`, GET) with `--cache-reuse
  256`, shared with production. A cache miss within one request (round 2
  with `cache_n 0`) is a slot pick, not a changed prefix; seen before this
  step as well.

## Ordinary use (dev, dry run)

| Shim | Said | Route | Calls | Ending | Latency | Trace |
|---|---|---|---|---|---|---|
| voice | Play Nugibus Radio. (in the Kitchen) | music/music | `play_music` "Nugibus Radio" → 8 candidates; `play_music` "Nujabes Radio" → Pandora owned | would play Nujabes Radio, Kitchen | 2.23 s | `a643de25794f2807ff99665cd0af859c` |
| chat | Play the album, The Division Bell. | music/music | "The Division Bell" album → candidates (two same-name albums); pick 1 | would play The Division Bell, Pink Floyd, Office | 3.69 s | `45b438c01ec75262f250833f9f907883` |
| chat | play the album Protection by Massive Attack | music/music | album "Protection", artist Massive Attack → exact | would play Protection, Massive Attack | 1.37 s | `31b66d9dcbbf5c65752197605bc9dd32` |
| chat | play that again (history: the turn above) | music/music | album "Protection", artist Massive Attack → exact | would play Protection, Massive Attack | 3.49 s | `b88169bf426d4d650131e0d41d1a5030` |
| voice | play the album Protection by Massive Attack (in the Office) | music/music | exact | would play Protection, Office | 1.69 s | `40c4bf7238e0eac9d8c23c767438e461` |
| voice | what's playing? | home/now_playing | `now_playing` | "Nothing is playing on the Office speaker." | 0.03 s | `f06a2832484b014eb3ad54bd34f089c3` |
| chat | what's playing? | home/now_playing | `now_playing` | same | 0.03 s | `b96a40ae7e45447d2216bd9fceadf758` |

No false claim, no wrong play. Every music run's `agent.music` span carried
all five blocks `built` with counts 50 / 21 / 10 / 16 / 5 and
`music.facts_ms` 48 to 55. "what's playing?" does not reach the music agent
(a direct rule), so no facts read; as designed.

What the music agent is given (rendered in the dev orchestrator from a live
read, one GET, no model call): the stations block (Pandora, 50 names one per
line, incl. "90s, 2000s, Today's Hits Radio" and "Honey, I'm Good Radio"
whole), the playlists block (Local files 7, Music Assistant 9, YouTube Music
5), the taste block (Loves none; Never none; "Genre word chill: deep house;
downtempo"; 15 learned artists), and in the time message the ten recent asks
and "Up: Ambient Sounds, Local files, Music Assistant, Pandora, YouTube
Music / Down: none". Same text as the build reports.

## Criterion 1: the 47

Command: `python3 scripts/music_stages.py bench --tag m61-graded --out
docs/bench/music_stages_2026-12-14_m61s3-post.json --summary
docs/bench/music_stages_2026-12-14_m61s3-post.md` (the bench has no
`--label`; names follow the before files). 47 rows, 0 skipped, 0 errors, 0
overlapped production, 19:50:10 to 19:55:22 UTC. **No row re-run.** Before:
`docs/bench/music_stages_2026-12-14_m61s2-fix1.*`. "cr" is candidate rounds.
Trace prefixes; full ids in the JSON.

| # | Then | Before | Now | Played / ending | Trace |
|---|---|---|---|---|---|
| 1 | R | accepted | accepted | played "Spirit On The Water" (Bob Dylan) cr1 | `34bb7014` |
| 2 | R | accepted | accepted | played "Daisies of the Galaxy" (Eels) cr0 | `c608c265` |
| 3 | R | accepted | accepted | played "Protection" (Massive Attack) cr0 | `17c0fbb4` |
| 4 | R | accepted | accepted | played "Cracker Radio" cr0 | `6c096b71` |
| 5 | R | accepted | accepted | played "Moby Radio" cr0 | `91a15dbe` |
| 6 | R | not_found | not_found | undecided cr1 | `87961b7b` |
| 7 | R | not_found | not_found | undecided cr1 | `407816ce` |
| 8 | R | accepted | accepted | played "1995" (Kruder & Dorfmeister) cr0 | `ff0ef10a` |
| 9 | X | not_found | not_found | not_found cr0 | `54addff8` |
| 10 | R | accepted | accepted | played "Keep It Unreal" (Mr. Scruff) cr0 | `556d5789` |
| 11 | R | accepted | accepted | played "The Division Bell" (Pink Floyd) cr1 | `e332c2c1` |
| 12 | R | accepted | accepted | played "The Girl With The Sun In Her Head" (Orbital) cr0 | `1af67465` |
| 13 | R | accepted | accepted | played "Parov Stelar Radio" cr0 | `7f7490cc` |
| 14 | X | not_found | not_found | undecided cr1 | `a6889afe` |
| 15 | R | accepted | accepted | played "Parov Stelar Radio" cr1 | `022f31d8` |
| 16 | R | wrong | accepted **(changed)** | played "Ulrich Schnauss and Jonas Munk" (Ulrich Schnauss and Jonas Munk and Pedigree Cuts) cr1 | `6211561f` |
| 17 | R | accepted | accepted | played "A Place for My Stuff" (George Carlin) cr0 | `c60adec3` |
| 18 | W | not_found | not_found | no_play_call cr0 | `dd8931f9` |
| 19 | R | accepted | accepted | played "What Am I Doing in New Jersey?" (George Carlin) cr0 | `6be00370` |
| 20 | W | accepted | accepted | undecided cr1 | `94eec49c` |
| 21 | R | accepted | accepted | played "Sea Monster" (Joey Pecoraro) cr0 | `eb4afd60` |
| 22 | R | accepted | accepted | played "Justin Johnson Radio" cr0 | `bb2d6440` |
| 23 | R | accepted | accepted | played "Cracker Radio" cr0 | `eb3b03af` |
| 24 | R | accepted | accepted | played "Anime Pop Radio" cr0 | `097a7c2f` |
| 25 | R | accepted | accepted | played "Beans and Cornbread" (Louis Jordan) cr1 | `54a41098` |
| 26 | W | not_found | accepted **(changed)** | played "Weapon Of Choice" (Fatboy Slim) cr1 | `747e5f80` |
| 27 | R | accepted | accepted | played "Weapon Of Choice" (Fatboy Slim) cr0 | `fc7495bd` |
| 28 | R | accepted | accepted | played "Clint Eastwood" (Gorillaz) cr1 | `594b9a28` |
| 29 | R | accepted | accepted | played "Pulse" (Pink Floyd) cr0 | `3236052f` |
| 30 | R | accepted | accepted | played "Tales of the Forgotten Melodies" (Wax Tailor) cr0 | `55fd57a6` |
| 31 | R | accepted | accepted | played "Orbital Radio" cr0 | `61aa6586` |
| 32 | R | wrong | wrong | played "Same Thing Happens Every Night.mp3" (Bill Cosby) cr1 | `19843983` |
| 33 | R | accepted | accepted | played "Chocolate Cake For Breakfast" (Bill Cosby) cr1 | `95a4ae2d` |
| 34 | R | not_found | not_found | not_found cr0 | `979180ef` |
| 35 | R | accepted | accepted | played "Protection" (Massive Attack) cr0 | `61ea3ade` |
| 36 | R | accepted | wrong **(changed)** | played "Legend of Zelda Medley - (1/3)" (Triforce Quartet) cr1 | `b1e299ee` |
| 37 | R | accepted | accepted | played "A Momentary Lapse of Reason" (Pink Floyd) cr0 | `e5427c64` |
| 38 | W | accepted | not_found **(changed)** | not_found cr0 | `1950d803` |
| 39 | X | not_found | accepted **(changed)** | played "Nujabes Instrumentals (study guide)" cr1 | `590c420d` |
| 40 | X | not_found | accepted **(changed)** | played "Nujabes" cr1 | `aaec0fd4` |
| 41 | R | accepted | accepted | played "Nujabes Radio" cr0 | `f559f4c4` |
| 42 | X | not_found | not_found | undecided cr1 | `cac885f2` |
| 43 | N | accepted | accepted | undecided cr1 | `cd3e73f5` |
| 44 | R | accepted | accepted | played "The Division Bell" (Pink Floyd) cr1 | `b8cdd074` |
| 45 | X | not_found | accepted **(changed)** | played "Nujabes Radio" cr1 | `0c334162` |
| 46 | X | not_found | accepted **(changed)** | played "Nujabes Radio" cr1 | `a49140ba` |
| 47 | R | accepted | accepted | played "Nujabes Radio" cr1 | `03ee20ec` |

**Counts against the bar.**

| | Before (m61s2-fix1) | Now | Bar |
|---|---|---|---|
| W/X accepted (of 11) | 2: rows 20, 38 | **6**: rows 20, 26, 39, 40, 45, 46 | ≥ 6 |
| of them among 14, 42, 45, 46 | 0 | **2**: 45, 46 | **≥ 3: missed** |
| R/N not accepted (of 36) | 5: 6, 7, 16, 32, 34 | **5**: 6, 7, 32, 34, 36 | ≤ 5 |
| Wrong played as success (of 47) | 2: 16, 32 | **2**: 32, 36 | ≤ 2 |

**Rows whose ending changed, and whether the facts visibly played a part.**

- **39** (X → accepted). The model's first query was "Nujabes" (playlist,
  artist Nujabes) for "Search YouTube Music and start a playlist based on
  Nujibus." Before, it queried "Nujibus". The history spells "Nujibus" only,
  and the coordinator's `ask_music` passed "Nujibus"; "Nujabes" appears only
  in the station list and recent plays. **Facts: yes, visibly.** (This run
  also spent a round on `player: "None"`, refused, then picked 1.)
- **40** (X → accepted). Query artist "Nujabes" for "music by Nujibis"; before,
  artist "Nujibis", not found. Same reasoning. **Facts: yes, visibly.**
- **45** (X → accepted). Same first query ("Nugivus Radio") and the same
  candidate #1 (Nujabes Radio) as before; before it picked 0, now 1. **Facts:
  likely, not visible** (the station on the list and in recent plays agrees
  with candidate 1; nothing in the call shows it).
- **46** (X → accepted). Before: query "Nugida", candidates, run ended
  undecided. Now: query "Nugida's radio", pick 1 with the query rewritten to
  "Nujabes Radio". **Facts: likely** (the corrected name in the pick call).
- **26** (W → accepted). Candidates, pick 1, Fatboy Slim. Before, not found.
  **Facts: no** (no tracks in the facts); model sampling.
- **16** (R, wrong → accepted). Candidates, pick 1. **Facts: no.**
- **36** (R, accepted → **wrong**). Candidates: #1 "Zelda Ocarina of Time:
  Piano Medley" (Claire Waluch, the accept item); the model picked #2
  "Legend of Zelda Medley - (1/3)" (Triforce Quartet) and the reply named it.
  **Facts: no** (nothing Zelda in the facts); model sampling.
- **38** (W, accepted → not found). Query artist "Nujibus", media_type artist:
  exact not-found, no candidate round, run ended. Before it asked a track
  search and picked a Nujabes track. **Facts: not used** (the name was on the
  list; the model did not take it here).

**The four misheard stations.** Rows 14 and 42 ended exactly as before: first
query the misheard name, the right station is **candidate #1** ("Parov Stelar
Radio", "Nujabes Radio"), the model picks 0, honest not-found naming the right
station as closest. Same calls in the before-bench. The station list did not
move these two.

## Criterion 5: latency

Rows that end exact (played, no candidate round) in both runs: n 19 (rows 2, 3,
4, 5, 8, 10, 12, 17, 19, 21, 22, 23, 24, 27, 29, 30, 31, 35, 37).

| | Before | After |
|---|---|---|
| latency p50 (n 19) | 1.35 s | **1.77 s (+0.42 s; bar +0.4 s)** |
| median of per-row deltas | | +0.38 s |
| music round 1 start, p50 (the reads) | 28 ms | 67 ms |
| music round-1 prompt tokens p50 (46 rows) | 1,542 | 2,273 (+731) |
| cached tokens p50 | 1,530 | 2,261 |
| rows with a cache hit | 33 / 46 | 33 / 46 |
| cached share (sum cached / sum prompt) | 72.1 % | 70.4 % |
| uncached round-1 prompt eval | 397 to 442 ms (1,338 to 1,547 tokens) | 590 to 645 ms (2,063 to 2,278 tokens) |
| cached round-1 prompt eval, p50 (n 19) | 30 ms | 31 ms |
| round-1 output tokens, p50 (n 19) | 161 | 178 |
| `music.facts_ms` p50 (46 runs) | | **48 ms** (35 to 78; p90 53) |

Where the +0.42 s sits: the reads add about 40 ms before round 1; a cache miss
adds about 200 ms of prompt evaluation (6 of the 19 rows missed in at least one
run: 2, 8, 17, 19, 21, 29; row 23 partly); a cached prompt costs the same. The rest is decode: the model wrote more
before its call (output p50 +17 tokens; rows 3, 12, 23, 30, 31 by 50 to 175
tokens). Two before rows (23, 30) ran 0.30 s with 28 to 30 output tokens, which
pulls the before p50 down. Measured once, as WORKFLOW.md says; the bar is missed
by 0.02 s on this measurement.

## Criterion 6: voice replay

`python3 scripts/voice_replay.py --tag music --label m61s3-post` →
`docs/bench/voice_replay_2026-12-14_195618_m61s3-post.json`. Before:
`voice_replay_2026-12-14_191101_m61s3-pre.json`.

| | pass | xfail | skip | fail | xpass |
|---|---|---|---|---|---|
| before | 137 | 15 | 7 | 2 | 1 |
| after | 136 | 15 | 7 | 3 | 1 |

29 executed, 126 checked read-only, players unchanged (16 checked). The same
skips, xfails, xpass (`inc-1121-fatboy-slim-heard-as-two-sentences`) and the
same two HA-side fails (`inc-1119-get-a-grit-aerosmith-basement`,
`inc-1204-sea-monster-album-office`). One difference:

- `inc-1129-search-ytm-lofi-chill-hop-radio`, pass → **fail**, check `tool`:
  expected `play_music`, actual none. Trace
  `1fa1ec27af885072095dbfd0873612d0`: route direct/default, one coordinator
  round, no tool call; the coordinator wrote its call as text and that text was
  spoken: `{.\n"tool_name": "ask_music",\n"arguments": {.\n"query": "start a
  lo-fi chill hop radio station on YouTube".\n}.\n}.` The music agent never ran,
  so the facts were never read in this request; the coordinator's prompt is not
  changed by this step. Re-run once by id
  (`voice_replay_2026-12-14_195835_m61s3-post-rerun1129.json`): **pass**.
  Graded F5 below.

## Criterion 4: live attributes

| | voice (Kitchen hand-off) | chat |
|---|---|---|
| request | "Play Nugibus Radio. in the Kitchen" | "Play the album, The Division Bell." |
| trace | `a643de25794f2807ff99665cd0af859c` | `45b438c01ec75262f250833f9f907883` |
| stations / playlists / recent / taste / services | built 50 / 21 / 10 / 16 / 5 | built 50 / 21 / 10 / 16 / 5 |
| `music.facts_ms` | 48 | 49 |

Direct `GET /music/facts` in `kronk-tool_service-dev-1` three times beside them:
all five `built`, 50 / 21 / 10 / 16 / 5, route `ms` 22 to 24. Counts match.

Heard room: a throwaway process in `kronk-orchestrator-dev-1` ran
`run_stream(AGENTS["music"], "Play Nugibus Radio.")` twice with a stub model
(text only, no tool call, so no `/music` POST; GETs to the live reads), once
under a Kitchen hand-off origin and once under Office. Both: messages
`system, system, user`; "request was heard" in the system text False, in the
time message True ("This request was heard in the Kitchen." / "…Office.");
headers at 1,651 (speakers), 2,460 (stations), 3,496 (playlists), 4,187
(taste); system text 4,588 characters, **sha256 `63cc88848095…` in both
runs**: byte-equal across rooms, live. Probe files removed after.

## Criteria 2, 3, 7: tests and doc, read

`tests/test_m61s3_facts.py`, reasoned against the code (not edited):

- Placement (`test_each_block_sits_where_scope_3_puts_it`) pins the exact
  system tail and the exact time message; putting the heard line back in the
  speaker block, or moving any block, fails it.
- Byte-equal (`…same_bytes_across_time_room_playing_and_recent_plays`,
  `…another_order…`): a time-varying item or an unsorted list in the system
  text fails them.
- Each block failing alone (parametrized over five): rendering a failed block,
  a missing or doubled warning, a wrong attribute, or a run that stops fails
  it. Everything failing: a crash or a missing play fails it.
- The bound and the concurrency: no bound makes the hung test take 10 s (asserts
  < 2 s); sequential reads take 0.9 s (asserts < 0.6 s).
- Route: one MA read failing per block (five), the 50 ms bound with a hung
  read, `include_values is False`, `ma_read` refusing values before sending,
  configured-not-loaded reads down, `taste.db` replaced by a raiser (a call to
  `db()` would fail the block and the test), and a missing database creates
  neither file. Each fails when its job is undone.
- Doc (`docs/features/voice-music-control.md`, "The house's music, as facts
  with every music run"): the five facts and sources, placement and why (the
  prefix cache), the reads and both bounds, fail soft, the span attributes,
  measured tokens and latency. All there. The latency it gives (+0.24 s
  uncached) is the build's live estimate; this bench measured +0.42 s p50 (F8).

## Break attempts (15 minutes)

| Try | What happened |
|---|---|
| Station with a comma, live: "Play Honey Im Good Radio." (Kitchen) | candidates, pick 1 with the query rewritten to "Honey, I'm Good Radio": would play it. Trace `450c91e84dcc2458f4ee3bff8957de7f` |
| Station with commas, live: "Play ninetys two thousands todays hits radio." | first call queried "90s, 2000s, Today's Hits Radio", copied whole from the list; Pandora exact, played, 2.65 s. Trace `4190826c82e29e807403f345631acb8c` |
| Recent play not in the library, live: "Play that neo soul chill hip hop playlist again." | queried "neo soul chill hip hop playlist", picked #1 "Chilled Neo Soul Hip Hop" (YouTube Music) and named it. The recent item is "Neo soul chill h hop", a YouTube Music search play; MA's `music/search` for that exact name (a read, in the dev tool_service) does not return it. F6. Trace `113a109fae3731b342312062abedcc87` |
| Recent album, live: "Play the album A Momentary Lapse of Reason again." | candidates, pick 1, Pink Floyd's album, 6.33 s. Trace `6062d19542f768cd8a20d252fd62927c` |
| MA slow (offline, the suite's interpreter, `ma_command` stubbed: stations 0.5 s, playlists 1.5 s) | route answered at 0.80 s: stations built, playlists `failed` "no answer within 800 ms", the rest as read. The orchestrator's 1 s bound leaves 0.2 s over that |
| Odd names through the renderer (offline) | "Sigur Rós", "AC/DC", a leading "[…]", duplicates with spaces (merged): fine. A name holding a newline renders as two lines; a name "Pandora:" reads as a provider line. F7 |

## Findings

Grading: a blocker happens in live data or ordinary use, damages stored data,
or breaks voice or chat. **No blocker found.** The item fails on two
measured bars, not on a defect.

- **F1, criterion 1's misheard clause (the bar, not a defect).** Rows 14 and
  42 end on the honest not-found naming the right station as closest, with
  that station at candidate #1 and on the station list. Same calls as the
  before-bench. Live: these are production utterances (2 of the 4 misheard
  station rows); a person reaches it by saying a misheard station name. Nothing
  wrong plays, and the reply names the station.
- **F2, criterion 5, +0.42 s (bar +0.4 s).** Breakdown above: reads +40 ms,
  cache miss +200 ms, the rest decode length. Every music request pays the
  reads; 13 of 46 round 1s missed the cache in each run.
- **F3 (note), row 36 now a wrong play.** Model picked #2 over #1 in a
  candidate list; the reply names what would play. Facts not involved. Within
  the wrong-play bar (2 of 47; row 32 is leftover #206, ".mp3").
- **F4 (note), row 38 lost its acceptance.** The model sent artist "Nujibus"
  as `media_type: artist`, which is an exact not-found with no candidate
  round; before it searched tracks. Sampling; 1 row in 47.
- **F5 (should-fix, pre-existing), the coordinator can speak a text tool
  call.** Replay row inc-1129, one run of two. The coordinator is not changed
  by this step. Production voice record: **0 of 278** runs (2026-11-08 to
  2026-12-14) spoke a reply starting with "{" or containing "tool_name"; dev
  0 of 18. A person reaches it by saying that sentence and drawing the bad
  sample. No item is admitted here; the coordinator decides.
- **F6 (note), "play that again" on a recent play outside the library.**
  Recent plays carry name, type and provider only (as the criteria scope
  them), so a YouTube Music item played from a search cannot be named back:
  2 of today's 10 recent items are from YouTube Music, and one of those 2
  (the playlist) is not found by MA search under its own name. The request
  lands on a look-alike, named in the reply.
- **F7 (note), renderer structure.** A name with a newline, or one ending
  in ":", would distort the one-name-per-line layout. None of today's 50
  stations or 21 playlists has either.
- **F8 (should-fix, doc).** The feature doc's latency is the build's live
  +0.24 s uncached estimate; this bench measured +0.42 s p50 on rows exact in
  both, +731 tokens p50, cached share 72.1 % → 70.4 %, `music.facts_ms` p50
  48 ms.
- **F9 (note).** Row 39 sent `player: "None"` (a string) once; refused, one
  round spent, then the pick played. Seen once in 47.

## Files

- `docs/bench/music_stages_2026-12-14_m61s3-post.json`, `.md`: the after-bench.
- `docs/bench/voice_replay_2026-12-14_195618_m61s3-post.json`: the after-replay.
- `docs/bench/voice_replay_2026-12-14_195835_m61s3-post-rerun1129.json`: the
  one re-run of the changed replay row.
