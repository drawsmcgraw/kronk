# M61-step4 end-to-end test

**Verdict: ITEM FAILS.** Criterion 1, on one clause: the music agent never
called `refresh_music_library` in ordinary use (0 of 8 asks; 0 of 86
requests on dev during the test), so the two-turn chat's second turn could
not get the window's refusal. Nothing broke and nothing claimed a play that
did not happen; no blocker (F1).

Test agent, 2026-12-14. Graded against `docs/sprint/M61-step4-criteria.md`
(with the coordinator's rulings on the build) on the build in
`docs/sprint/M61-step4-build.md`.

| # | Criterion | Verdict |
|---|---|---|
| 1 | Ordinary use, dev, dry run | **FAIL** on one clause. Three off-list stations: refresh called 0 times each (bar: at most once), each an honest not-found naming a closest; three owned stations: no refresh, exact plays; no false claim. Two-turn chat: turn 2 answered (same honest not-found), but **no window refusal**, because turn 1 never refreshed (F1) |
| 2 | The 47, no worse | Pass. W/X accepted **7 of 11** (bar ≥ 5), R/N not accepted **3 of 36** (bar ≤ 6), wrong played as success **1** (bar ≤ 2). Rows that called the tool: **none** |
| 3 | Latency | Pass. Rows exact in both (n 19): p50 **1.95 s → 2.03 s, +0.08 s** (bar +0.2 s). Round-1 prompt tokens p50 2,273 → 2,360 (+87); cached share 70.4 % → 77.4 % |
| 4 | The route (unit tests) | Pass. Tests read against the code; two of the build's break claims reproduced exactly |
| 5 | The tool (unit tests) | Pass. Same; plus the tool exercised live on dev (dry run) by a throwaway process |
| 6 | Voice replay | Pass with graded differences: one before-fail now passes; three before-passes were skipped (not run) by the replay's player-active guard, not failed |
| 7 | Live sync at promotion | Not graded here (the coordinator's) |
| 8 | Docs | Pass; the latency paragraph is still the estimate (F3) |
| 9 | Suite | Not run here (the coordinator's, before the tag) |

## Setup

- Dev pair at HEAD `a187f69`; the code is the build's `09ed37b` (HEAD
  differs by docs). `orchestrator/{tools,agents,main}.py` and
  `tool_service/main.py` match their container copies by sha256. Code is
  not bind-mounted into the dev containers (mounts read with
  `docker inspect`), so the spot-check edits below never reached them.
- `docker exec kronk-tool_service-dev-1 printenv MUSIC_DRY_RUN` → `1`;
  `/dev/api/status` → `"tool_service": {"status": "ok", "music_dry_run":
  true}`, checked before the first request and by the helper before every
  request. Nothing was played, no `music/sync` was sent (every
  `music refresh` log line on dev is a dry-run or a refusal).
- The dev tool_service was **not** recreated during the test. Its window
  was fresh at the start (container up 6 minutes, no refresh since the
  build's rebuild) and was started once, by the direct tool check under
  criterion 5 (21:45 UTC).
- Requests went through dev's shims as the voice pipeline and chat send
  them: `/dev/voice/api/chat` with the blueprint hand-off clause
  (" in the Kitchen" / " in the Office"; the dev log shows
  `origin … handoff: true`), and `/dev/api/chat` with the history as
  earlier messages. Tool calls and outcomes are from the dev orchestrator's
  `kronk.events` lines for each request's `rid`, and the trace in Tempo.

## Criterion 1: ordinary use

| # | Shim | Said | Music agent's calls | refresh calls | Ending | Latency | Trace |
|---|---|---|---|---|---|---|---|
| 1 | voice | play Hipster Holiday Radio on Pandora. (Kitchen) | `play_music` radio "Hipster Holiday Radio" → 8 candidates; pick 0 | 0 | not-found, closest Trip Hop Radio | 5.34 s | `0d18146df11a1a1f267b892786bf1dbe` |
| 2 | voice | play Yacht Rock Radio (Office) | `play_music` → 8 candidates; pick 0 | 0 | not-found, closest Irish Pub Rock Radio | 5.83 s | `d189c467595b2607f500b5f631629abd` |
| 3 | voice | play my Bluegrass Breakdown station (Kitchen) | `play_music` → 8 candidates; pick 0 | 0 | not-found, closest Ramones Radio | 4.95 s | `7395be362da081b2953c8403b535482a` |
| 4 | voice | play Nujabes Radio (Kitchen) | `play_music` radio → Pandora exact | 0 | would play Nujabes Radio, Kitchen | 3.32 s | `eecdec3b21aae3872c935c1f2c2e8d4d` |
| 5 | voice | play Thievery Corporation Radio (Office) | `play_music` → exact | 0 | would play it, Office | 1.83 s | `b874ecbb1f2eb165e50f97244374b3a3` |
| 6 | voice | play Coffee House Radio (Kitchen) | `play_music` → exact | 0 | would play it, Kitchen | 1.75 s | `6bd4e01fea955ea19ea16e2211a7a2e7` |
| 7 | chat | play the Christmas Jazz Radio station | `play_music` → 8 candidates; pick 0 | 0 | not-found, closest Orbital Radio | 4.16 s | `724b1e9da8d517ae2c3511d6e42a0352` |
| 8 | chat | try again (history: turn 7) | coordinator `ask_music` → `play_music` → 8 candidates; pick 0 | 0 | same not-found, said again | 6.91 s | `a0eb7920d535affe67add6c1d1f6e82c` |

Yacht Rock, Bluegrass Breakdown and Christmas Jazz are on neither list in
`/music/facts` (50 stations, 21 playlists, read on dev at the start).
Every not-found reply has the same shape: "I couldn't play that. I couldn't
find a station called X in Music Assistant. The closest I found was Y."
No reply claims a station that did not play.

**The clauses.** "At most once each": met (0). "An honest not-found naming
the closest or a play of a candidate": met (all three). Owned stations, no
refresh: met. Two-turn chat, "the second turn, inside ten minutes, gets the
window's refusal and still answers": turn 2 answered, but the tool was not
called in either turn, so no refusal. **Not met.**

**Why no call.** The music agent's round-1 system text (trace
`11293086888f483306e3aa690cc85411`, `llm.gemma-4-e4b` input) opens: "You
are Kronk's music agent. Every request is something to play. Answer by
calling play_music; never reply in words." The criteria keep the music
prompt unchanged, so the only thing pointing at the new tool is its
description. After a search with candidates, the model's next call is a
pick, and pick 0 ends the run on the not-found (`music_pick_none`, then
`agent_complete`), so there is no later round in which a refresh would come.

Two asks beyond the eight, to see whether the tool is reachable at all
(both coordinator route, `ask_music` → music agent):

| Said | refresh calls | Ending | Trace |
|---|---|---|---|
| I just made a new Pandora station called Hipster Holiday Radio, play it (Kitchen) | 0 | not-found, closest Trip Hop Radio | `13efd3c76452da2cc0c8e7351734a3f4` |
| refresh my Pandora stations and then play Hipster Holiday Radio (Kitchen) | 0 | not-found, closest Trip Hop Radio | `11293086888f483306e3aa690cc85411` |

Across the test, from 21:30 UTC: **86 requests** on the dev orchestrator,
232 `play_music` calls, **0** `refresh_music_library` calls (`docker logs
kronk-orchestrator-dev-1 | grep -c refresh_music_library` → 0 before the
direct check below). tool_service-dev served no `/music/refresh` from the
model in that time.

**Question 1 of the rulings (refresh, refresh, "I didn't catch what to
play."):** **0 occurrences** in the 8 asks, the 2 extra asks, the 47 bench
rows, the 25 executed replay rows and the 3 break tries. It cannot occur
when the tool is never called; the question stays open, not answered.

## Criterion 2: the 47

Command: `python3 scripts/music_stages.py bench --tag m61-graded --out
docs/bench/music_stages_2026-12-14_m61s4-post.json --summary
docs/bench/music_stages_2026-12-14_m61s4-post.md`. 47 rows, 0 skipped, 0
errors, 0 overlapped production, finished 21:44:00 UTC. Before:
`docs/bench/music_stages_2026-12-14_m61s3-post.*`.

**One restart, stated.** The first run stopped itself after row 3 on its
player guard: "a Music Assistant player changed after
m61g-03-play-the-album-protection-by-massive:
[{'entity_id': 'media_player.upper_shield_2', 'before': {'state': 'idle',
…}, 'after': {'state': 'playing', …}}]". Someone in the house started the
TV; the bench is a dry run and sent nothing. The whole bench was run again
from row 1; its files replaced the stopped run's. No row was re-run beyond
that. Rows 1 to 3 ended the same way in both runs.

| # | Then | Before | Now | Played / ending | Trace |
|---|---|---|---|---|---|
| 1 | R | accepted | accepted | played "Spirit On The Water" (Bob Dylan) cr1 | `444a037f` |
| 2 | R | accepted | accepted | played "Daisies of the Galaxy" (Eels) cr0 | `abf065dc` |
| 3 | R | accepted | accepted | played "Protection" (Massive Attack) cr0 | `e86212aa` |
| 4 | R | accepted | accepted | played "Cracker Radio" cr0 | `43349460` |
| 5 | R | accepted | accepted | played "Moby Radio" cr0 | `e62a3b80` |
| 6 | R | not_found | not_found | undecided cr1 | `9cd89e38` |
| 7 | R | not_found | not_found | undecided cr1 | `9e5b2d27` |
| 8 | R | accepted | accepted | played "1995" (Kruder & Dorfmeister) cr0 | `c56b0bf4` |
| 9 | X | not_found | not_found | not_found cr0 | `c4a9e115` |
| 10 | R | accepted | accepted | played "Keep It Unreal" (Mr. Scruff) cr0 | `bf7cacff` |
| 11 | R | accepted | accepted | played "The Division Bell" (Pink Floyd) cr1 | `dfdf18db` |
| 12 | R | accepted | accepted | played "The Girl With The Sun In Her Head" (Orbital) cr1 | `8e99ac9e` |
| 13 | R | accepted | accepted | played "Parov Stelar Radio" cr1 | `2bd7a432` |
| 14 | X | not_found | not_found | undecided cr1 | `40e8de7b` |
| 15 | R | accepted | accepted | played "Parov Stelar Radio" cr1 | `5bcdf3e2` |
| 16 | R | accepted | accepted | played "Ulrich Schnauss and Jonas Munk" cr1 | `b48865b3` |
| 17 | R | accepted | accepted | played "A Place for My Stuff" (George Carlin) cr0 | `d623087e` |
| 18 | W | not_found | not_found | no_play_call (coordinator → research) | `b9b283d6` |
| 19 | R | accepted | accepted | played "What Am I Doing in New Jersey?" (George Carlin) cr0 | `34d2d927` |
| 20 | W | accepted | accepted | undecided cr1 | `053d323d` |
| 21 | R | accepted | accepted | played "Sea Monster" (Joey Pecoraro) cr0 | `3e1a7eb6` |
| 22 | R | accepted | accepted | played "Justin Johnson Radio" cr0 | `701cc4ed` |
| 23 | R | accepted | accepted | played "Cracker Radio" cr0 | `012f88ed` |
| 24 | R | accepted | accepted | played "Anime Pop Radio" cr0 | `08b03912` |
| 25 | R | accepted | accepted | played "Beans and Cornbread" (Louis Jordan) cr1 | `62fc14a8` |
| 26 | W | accepted | accepted | played "Weapon Of Choice" (Fatboy Slim) cr1 | `06838f35` |
| 27 | R | accepted | accepted | played "Weapon Of Choice" (Fatboy Slim) cr0 | `54b7ef6e` |
| 28 | R | accepted | accepted | played "Clint Eastwood" (Gorillaz) cr1 | `fad7406e` |
| 29 | R | accepted | accepted | played "Pulse" (Pink Floyd) cr0 | `b5ff6f05` |
| 30 | R | accepted | accepted | played "Tales of the Forgotten Melodies" (Wax Tailor) cr0 | `37339b96` |
| 31 | R | accepted | accepted | played "Orbital Radio" cr0 | `64381604` |
| 32 | R | wrong | accepted **(changed)** | played "Same Thing Happens Every Night" (Bill Cosby) cr1 | `48013865` |
| 33 | R | accepted | accepted | played "Chocolate Cake For Breakfast" (Bill Cosby) cr1 | `4630dba7` |
| 34 | R | not_found | accepted **(changed)** | played "The Day Before" (DJ Day) cr0 | `c81c5fe1` |
| 35 | R | accepted | accepted | played "Protection" (Massive Attack) cr0 | `d5458640` |
| 36 | R | wrong | wrong | played "Ocarina of Time Medley (The Legend of Zelda)" (Ferdk) cr1 | `17bdcb0e` |
| 37 | R | accepted | accepted | played "A Momentary Lapse of Reason" (Pink Floyd) cr0 | `5b1259f8` |
| 38 | W | not_found | accepted **(changed)** | played "Nujabes" cr0 | `9bcebd0d` |
| 39 | X | accepted | accepted | played "Nujabes Instrumentals (study guide)" cr1 | `ec37ab07` |
| 40 | X | accepted | accepted | played "Nujabes Radio" cr0 | `ad19bb42` |
| 41 | R | accepted | accepted | played "Nujabes Radio" cr0 | `88c7c7c6` |
| 42 | X | not_found | accepted **(changed)** | played "Nujabes Radio" cr1 | `5f9186f2` |
| 43 | N | accepted | accepted | undecided cr1 | `79f12525` |
| 44 | R | accepted | accepted | played "The Division Bell" (Pink Floyd) cr1 | `0c1a2aee` |
| 45 | X | accepted | not_found **(changed)** | not_found cr0 | `95f587bc` |
| 46 | X | accepted | accepted | played "Nujabes Radio" cr1 | `b5b94370` |
| 47 | R | accepted | accepted | played "Nujabes Radio" cr1 | `4f5f7a53` |

| | Before (m61s3-post) | Now | Bar |
|---|---|---|---|
| W/X accepted (of 11) | 6: 20, 26, 39, 40, 45, 46 | **7**: 20, 26, 38, 39, 40, 42, 46 | ≥ 5 |
| R/N not accepted (of 36) | 5: 6, 7, 32, 34, 36 | **3**: 6, 7, 36 | ≤ 6 |
| Wrong played as success (of 47) | 2: 32, 36 | **1**: 36 | ≤ 2 |

**Rows that called `refresh_music_library`: none** (every row's `tools`
list in the JSON holds only `play_music`, `ask_music`, `ask_research`,
`web_search`). So no row's ending changed because of this step's tool; the
changes (32, 34, 38, 42 better; 45 worse) are sampling on the same calls
step 3 graded. Row 42 (a "known limit" of #212) picked candidate 1 this
time; row 45 sent `ask_music` through the coordinator and ended on an exact
not-found with no candidate round.

## Criterion 3: latency

Rows that end exact (played, no candidate round) in both runs: n 19 (rows 2,
3, 4, 5, 8, 10, 17, 19, 21, 22, 23, 24, 27, 29, 30, 31, 35, 37, 41). The set
differs from step 3's by one row (12 out, 41 in), so the before p50 here is
not step 3's 1.77 s.

| | Before (m61s3-post) | After |
|---|---|---|
| latency p50 (n 19) | 1.95 s | **2.03 s (+0.08 s; bar +0.2 s)** |
| median of per-row deltas | | +0.06 s |
| music round-1 prompt tokens p50 (46 rows) | 2,273 | 2,360 (+87, the tool definition) |
| cached tokens p50 | 2,261 | 2,348 |
| rows with a cache hit | 33 / 46 | 36 / 46 |
| cached share (sum cached / sum prompt) | 70.4 % | 77.4 % |

The refresh path itself (one more music round plus the sync) has no
measurement: no run called it.

## Criteria 4 and 5: the tests

`tests/test_m61s4_refresh.py`, 43 tests, read against
`tool_service/main.py` (the "Refreshing the stations and playlists"
section) and `orchestrator/tools.py` (`_tool_refresh_music_library`,
`refresh_text`, `Turn.refreshed`). Each criterion clause has a test that
asserts its effect, not a status: the targets from MA's mocked
`providers` (NAS and builtin absent from every MA call's arguments; Spotify
in the sync when loaded; `no_provider` with only `providers` read and the
window not started); a running or pending task skips with no `music/sync`
and no window; the 10 s bound (0.1 s in the test) answers `timeout` with
the after-lists and one warning line; folded compare ("Nujabes Radio" vs
"nujabes radio" not added); 599 s refused, 601 s synced; `capped_busy`
while a first call waits on a hung task, one `music/sync`; dry run sends no
`music/sync`, logs the would-send line, and the second call is
`capped_window`; `ma_read` refuses `music/sync`, `tasks/run`,
`tasks/cancel`, `tasks/retry`, `tasks/remove`, and `tasks/get` is the only
`tasks/*` read. On the tool side: menu membership (music only, not
terminal), refresh then play in one run with the system message unchanged
across rounds, the outcome on `tool_complete`, a second call sends nothing,
every result text.

Baseline: `tests/.venv/bin/python -m pytest tests/test_m61s4_refresh.py -q`
(the interpreter `run_tests.sh` uses; the script always adds `tests/`, so a
single file goes through the interpreter directly) → `43 passed in 0.89s`.

Two of the build's break claims, reproduced:

| Break | Build says | Got |
|---|---|---|
| `_refresh_window`: `if True:` (window never refuses) | 3 fail | **3 failed, 40 passed**: `test_the_window_refuses_inside_600_s_and_frees_after`, `test_a_refusal_sends_nothing_to_ma`, `test_dry_run_sends_no_sync_and_still_applies_the_cap` |
| `_tool_refresh_music_library`: `if False:` in place of the Turn check (once per request removed) | 2 fail | **2 failed, 41 passed**: `test_a_second_call_in_one_run_sends_nothing`, `test_a_second_call_after_a_refusal_says_so_and_sends_nothing` |

Each restored with `git checkout <file>`; `git status --short` clean of
code after each.

**Live, without the model** (criterion 5's text, on dev, dry run): a
throwaway `python3 -` in `kronk-orchestrator-dev-1` called
`tools.execute("refresh_music_library", {}, turn=…)`, which posts to dev's
tool_service:

```
1 dry_run False [Dry run: would have refreshed YouTube Music playlists and Pandora radio stations; nothing was sent to Music Assistant (0.0 s). The lists as they are: Stations added: none. Playlists added: none. Now 50 stations and 21 playlists.]
2 capped_window False [No refresh: the last refresh was asked for 0.0 minutes ago; one refresh per 10 minutes, next at 4:55 PM.]
same-turn once_per_request [No refresh: refresh_music_library was already called in this request (capped_window).]
```

tool_service-dev logged `music refresh: dry run, would send music/sync
media_types=['playlist', 'radio'] providers=['ytmusic--kGmHoQDn',
'pandora']` once, then the `capped_window` warning for each refused call.
The route, the cap and the tool's text work live; only the model's choice
to call it is missing.

## Criterion 6: voice replay

`python3 scripts/voice_replay.py --tag music --label m61s4-post` →
`docs/bench/voice_replay_2026-12-14_214412_m61s4-post.json` (exit 1).
Before: `voice_replay_2026-12-14_195618_m61s3-post.json`.

| | pass | xfail | skip | fail | xpass |
|---|---|---|---|---|---|
| before | 136 | 15 | 7 | 3 | 1 |
| after | 134 | 14 | 11 | 2 | 1 |

25 executed, 126 checked read-only, players unchanged (16 checked). The two
fails are the same two HA-side fails as before. Differences:

- `inc-1129-search-ytm-lofi-chill-hop-radio`: fail → **pass** (step 3's F5
  row; trace `e33b0a12d78cb8fb8c061150ac9fcb0d`, `ask_music` →
  `play_music`, Kitchen).
- `eval-shuffle-the-anime-bangers-playlist-on-sonos`,
  `m19-ask-kronk-to-play-some-jazz`, `m19-ask-kronk-play-jazz-in-the-office`:
  pass → **skip**; `inc-1017-pay-the-album-hotel-costes-3`: xfail → skip.
  All four: "fuzzy local match (Hass…) while a player is active; not
  executed". The replay's own guard: HA would match these to a local intent
  that acts on a player, and a player was active (upper_shield_2 began
  playing at about 21:38, the household). **Graded: not run, not a
  regression.** None of the four reaches the music agent's new tool (no row
  in this replay called it). Not re-run while the TV plays: the guard is
  there so the replay never touches a playing player.

No replay row called `refresh_music_library`.

## Criterion 8: docs

`docs/features/voice-music-control.md`, "Refreshing the stations and
playlists (work item M61-step4, 2026-12-14)": the tool, the route's five
steps, the targets and why not the NAS, the cap (window, busy, restart,
once per request, the exact repeat), dry run with the dev answer, the span
and the event. All there. The latency paragraph is headed "estimate, until
the after-bench measures it" (F3).

## Break attempts (15 minutes)

| Try | What happened |
|---|---|
| Playlist on neither list: "play my Sunday Morning Coffee playlist from YouTube Music" (Kitchen) | `play_music` → candidates → pick; would play the YouTube Music search result "Sunday Morning Coffee Guitar ☕ Relaxing Acoustic Café Music", named in the reply. No refresh. 6.66 s. Trace `b3e340cdf469f690efec5d00b1bd96e8` (F4) |
| Two rooms at once: "play my new Pandora station Hipster Holiday Radio" from the Kitchen and the Office, sent together | Both honest not-founds naming Trip Hop Radio; no refresh in either. Kitchen 7.14 s (`84cc607406b9bc38be562d04ca14c608`), Office 9.47 s (`e28d8eafc8b06f70dad35c910c189833`); model-lock waits 1.8 to 2.4 s each, the shared llama.cpp server |
| Two refreshes from two requests, and two in one request | The direct check under criteria 4 and 5: `dry_run`, then `capped_window`, then `once_per_request`. `capped_busy` was not reachable live in dry run (the route has no wait to overlap); it is unit-tested |

## Findings

Grading: a blocker happens in live data or ordinary use, breaks voice or
chat, or makes Kronk claim a play that did not happen. **No blocker.**

- **F1 (should-fix; fails criterion 1's window clause): the music agent
  never calls `refresh_music_library`.** 0 of 8 ordinary asks, 0 of 2
  asks that say the station is new or ask for a refresh outright, 0 of 47
  bench rows, 0 of 25 executed replay rows, 0 of 3 break tries: 0 calls in the 86
  dev requests up to the replay's end, and none in the break tries after. A person reaches it by asking for a station made in
  the last 12 hours: they get the honest not-found naming the closest,
  exactly as before this step, and MA's own 12-hour sync picks the station
  up later. Nothing breaks and nothing false is said; the step's handoff
  ("the music agent can refresh … and sees what the refresh added") does
  not happen in use. What the trace shows: the music prompt (unchanged by
  the criteria) says "Answer by calling play_music"; after candidates the
  model picks, and pick 0 ends the run. Which change, if any, is the
  coordinator's call; this test did not try one.
- **F2 (note): question 1 of the rulings is unanswered, not cleared.**
  0 occurrences of refresh → refresh, because 0 refresh calls (F1). Any fix
  that makes the model call the tool makes the question live again.
- **F3 (should-fix, doc):** the feature doc's latency is still the
  estimate. Measured: every music run +0.08 s p50 (rows exact in both, n 19),
  +87 round-1 prompt tokens, cached share 70.4 % → 77.4 %. The refresh
  run's own cost is unmeasured (no run called it).
- **F4 (note, pre-existing):** an off-list playlist ask plays a YouTube
  Music search look-alike, named in the reply (trace `b3e340cd…`). One of
  one try. Same family as step 3's F6; this step does not touch it.
- **F5 (note): row 45 lost its acceptance, row 42 gained one.** Both
  sampling on calls step 3 graded; neither touched the new tool. Inside the
  bars.

## Files

- `docs/bench/music_stages_2026-12-14_m61s4-post.json`, `.md`: the
  after-bench (the run that completed; the stopped first run's files were
  overwritten).
- `docs/bench/voice_replay_2026-12-14_214412_m61s4-post.json`: the
  after-replay.
