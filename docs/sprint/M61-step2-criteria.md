# M61-step2 pass criteria: code ranks, the model judges

Source: `docs/sprint/M61-criteria.md` (Drew, 2026-12-14; scope C, rulings
1.1 to 1.7, 2.1 to 2.5, step plan 2, step 1 test ruling S1) and
`docs/sprint/M62-criteria.md` ruling R5 (the live play hand-back from home
is tested here, with its real trigger). M62 (the hand-back) was promoted
2026-12-14 (`item-M62`).

Handoff line: code plays only an exact match; every other named play goes
to the music agent as ranked candidates with no score floor, and home plays
exact matches only and hands the rest back to the coordinator.

**Tier 3**: the music path, the agent loop, voice. The design review is
M61's (`M61-review.md`, ruled in `M61-criteria.md`); this step is section
7 item 2 of it and needs no second review.

## What was checked (coordinator, 2026-12-14)

- **Production and dev run `item-M62`** (`deploy_tag.sh status`); the dev
  pair runs the working tree at `1c213e9`, `MUSIC_DRY_RUN=1` on dev.
- **The 47 graded plays** were rebuilt from Tempo and the voice-run record:
  `music_stages.py report --since 2026-11-28T16:38:00Z --until 2026-12-14
  --service prod` gives 71 music runs; less 10 blueprint-only radio plays
  and 14 genre plays, 47 named plays. Joined by run id with
  `~/.local/state/kronk-voice/voice_runs.db` (heard text, reply,
  correction mark). The grading below matches M61's counts: 35 right, 4
  wrong and reported as success, 7 refused where the item existed, 1
  refused correctly.
- **Today's decision points** (`1c213e9`): `/music`'s resolver plays the
  top candidate when it clears `play_min_score` 0.75 (with `coverage_min`
  0.80 when no artist is named) and, for the music agent only
  (`candidates` in the request), answers `undecided` with candidates at or
  above `candidate_min_score` 0.70 (`tool_service/main.py`
  `_play_music_live`, `_candidates`); below that it is a 502 not-found, or
  with no candidates at all a literal `play_media` by name (MA's top hit).
  `_pandora_station` plays `music/item_by_name`'s answer for every radio
  request, a library exact match or else MA's first global search hit.
  `orchestrator/tools.py`: `MAX_CANDIDATES` 5, one undecided search per
  turn (a second ends on `UNDECIDED_SENTENCE`). Home has `play_music`
  without the candidate round (`without_candidates`), and its menu text
  offers "playing music" (`AGENTS["home"].description`, `routing_hint`).
- **Live config**: both live `music.yaml` files set `play_min_score` 0.75
  and `coverage_min` 0.80, equal to the code defaults, and neither sets
  `candidate_min_score`. Both live `tuning.yaml` set
  `agent_loop.max_rounds.music: 3`.
- **The library** (dev `ma_read`): 50 radios, 21 playlists. No item named
  for acid jazz.

## Scope

1. **The exact rule** (M61 ruling 2.1). A named play is exact when, after
   folding (`music_resolve.fold`) and merging one item across providers
   (same name, artist and type; the provider order picks the copy),
   **exactly one item** matches the name, and the artist and the type when
   the call gives them. Radio compares with one trailing "radio",
   "station" or "radio station" removed from both sides. Playlists match
   on name (and provider when the sentence named one). M43 F7's rule
   stays: an artist equal to the query with no type given is the artist.
   The check runs on the model's query; `said` may add candidates and
   never vetoes an exact match.
2. **No floor, no fuzzy play** (scope C2). Anything not exact answers
   `undecided` with the top ranked candidates, at most **8** (ruling 1.6;
   `MAX_CANDIDATES` and tool_service's cap both 8). No candidate is dropped
   for its score. No play above a threshold without the model; no refusal
   below one. The resolver's scores stay, for ranking only.
   `play_min_score`, `coverage_min` and `candidate_min_score` leave the
   schema (`tool_service/config_loader.py`) and `config/music.yaml`;
   `hint_min_score` stays (it only decides whether a not-found sentence
   names the closest).
3. **The hidden fuzzy plays** (ruling 2.2). `_pandora_station` keeps only
   its library-exact branch (the returned name folds equal to the query
   under the radio rule); MA's fallback search hit no longer plays. The
   literal `play_media` by name is for links and URIs only; a name with no
   candidates is an honest not-found, and MA unreachable is a specific
   failure (tenet 7), not a literal play.
4. **The music agent's rounds.** The candidate message lists up to 8, in
   rank order. Two undecided searches per turn: after the first list the
   model may pick by number, pick 0, or call `play_music` once more with a
   new query (another spelling, a name it knows); a third undecided search,
   a pick outside the turn's list, or a pick with no list ends on the code
   sentence (`music_pick_refused`, as M43). A pick from a list of the
   second search maps through that list. A name the model copies from
   elsewhere is a query and plays only if exact (ruling 1.3).
5. **Home: exact only, the rest handed back** (ruling 1.4). Home's menu
   text drops "playing music" and "play music, songs, albums" (playback
   control stays). Home's `play_music` plays an exact match and nothing
   else. A non-exact answer in a delegated home run **ends the run as a
   hand-back, by code, with no model round**: the coordinator receives
   M62's hand-back result with a code-written note naming the ask and the
   top candidates, and picks again (expected: `ask_music`). Where the
   hand-back is not offered (home pinned, or the request's one hand-back
   used), home's run ends on the code-written not-found sentence naming the
   closest. Home's spoken text never claims a play. The M21 prompt pins
   (`tests/test_m21_pins.py`) move with the menu text.
6. **Round budget** (ruling 1.7, moved here from step 4: the second search
   starts in this step). `agent_loop.max_rounds.music` 4 (search, search,
   pick, player refusal). The coordinator sets it in the live
   `tuning.yaml` (dev before the build, production at the deploy) and the
   shipped `config/tuning.yaml` default changes with the build.
7. **The 47 rows in the corpus, accept sets first** (ruling 1.2), before
   the before-bench. One row per line of the table below:
   `text` as transcribed, `origin` from the run's satellite, `history`
   (with `needs-context`) for rows 7, 8, 39 and 40 as noted, tag
   `m61-graded`, and a new field `expect.accept`: a list of items
   (`name`, `artist` or null, `media_type`, or a `contains` name test for
   row 9) or `["not_found"]`. An item is matched by name and artist after
   folding, any provider or uri, so one recording on several providers is
   one accept item (a deliberate change from ruling 1.2's uris: the same
   item has a uri per provider). The schema test and
   `docs/features/voice-regression-corpus.md` gain the field.
8. **The bench grades accept sets.** `music_stages.py bench` records, per
   row, the item the dry run would have played (name, artist, type) or the
   not-found or undecided ending, and grades it against `expect.accept`:
   `accepted`, `wrong`, `not_found`. History rows are sent with their
   history (the bench skips history rows today, leftover #125; it sends
   them for rows tagged `m61-graded`). Run with `--id`-style selection by
   tag so the 47 run alone.
9. **The offline checks follow the rule.** The resolver layer
   (`tests/test_m61_resolver_layer.py`, the `/settings` corpus check's
   music half) and the live pin (`tests/test_music_live_pin.py`) expect
   the new rule: an exact row plays its item; any other row has its
   expected item among the candidates. Step 1 test ruling S1: a read the
   snapshot never recorded makes the row "not judged", never "newly
   failing", and the reads the new branches make (the exact rule's, the
   Pandora library-exact branch's) are recorded in the snapshot
   (`scripts/music_snapshot_record.py`).

Unchanged: genre plays and the genre plan, "another", the HA blueprint's
own plays, the player and speaker-list checks (M56), the verify (M44), the
facts (step 3), the refresh tool (step 4).

## The 47 graded plays

Rows are production voice runs, found by local time and text in the
voice-run record (`is_dev = 0`). "Then": R played the right item, W played
a wrong item and reported success, X refused though the item existed, N
refused correctly. "Accept": the endings that count as right now.

| # | When (local) | Heard, as transcribed | Then | Accept |
|---|---|---|---|---|
| 1 | 2026-11-29 05:32 | Blade Spirit on the Water by Bob Dylan. | R | track "Spirit on the Water", Bob Dylan |
| 2 | 2026-11-29 07:52 | Play the album, Daisies of the Galaxy. | R | album "Daisies of the Galaxy", Eels |
| 3 | 2026-11-30 06:44 | Play the album protection by massive attack | R | album "Protection", Massive Attack |
| 4 | 2026-11-30 08:15 | Play Cracker Radio. | R | radio "Cracker Radio" |
| 5 | 2026-11-30 10:12 | Play Moby Radio. | R | radio "Moby Radio" |
| 6 | 2026-11-30 19:42 | Play the album Just Like Fire on the Sonos Move Dirt. | R | album "Just Like Fire", E.VAX and Ratatat |
| 7 | 2026-11-30 19:42 | I need you to play that album on the Sonos Move Derp speaker. | R | album "Just Like Fire", E.VAX and Ratatat (history: row 6's turn) |
| 8 | 2026-11-30 19:44 | Try that again. | R | album "1995", Kruder & Dorfmeister (history: "Now play the album 1995 by Kruder and Dorfmeister on the Sonos Move Derp speaker." and its reply) |
| 9 | 2026-12-01 06:48 | play some Asset Jazz. | X | any item whose name contains "acid jazz" (playlist, album, radio, any provider) |
| 10 | 2026-12-01 16:54 | Play the album Keep It Unreal by Mr. Scruff. | R | album "Keep It Unreal", Mr. Scruff |
| 11 | 2026-12-02 05:52 | Play the album, The Division Bell. | R | album "The Division Bell", Pink Floyd |
| 12 | 2026-12-03 06:13 | Play the song, the girl with the sun in her head. | R | track "The Girl With The Sun In Her Head", Orbital |
| 13 | 2026-12-03 12:08 | Play Parapstellar Radio in Pandora. | R | radio "Parov Stelar Radio" |
| 14 | 2026-12-03 17:17 | Play Tower of Stellar Radio on Pandora. | X | radio "Parov Stelar Radio" |
| 15 | 2026-12-03 17:18 | Play Powerpuff Stellar Radio on Pandora. | R | radio "Parov Stelar Radio" |
| 16 | 2026-12-04 05:56 | Play the album Ulrich Schnauss and Jonas Monk. | R | album "Ulrich Schnauss & Jonas Munk", Ulrich Schnauss & Jonas Munk |
| 17 | 2026-12-04 09:31 | Play the song A Place For My Stuff by George Carlin. | R | track or album "A Place for My Stuff", George Carlin |
| 18 | 2026-12-04 13:03 | Play the album. What am I doing in New Jersey? | W | album "What Am I Doing in New Jersey?", George Carlin |
| 19 | 2026-12-04 13:03 | Play the album What Am I Doing in New Jersey. | R | album "What Am I Doing in New Jersey?", George Carlin |
| 20 | 2026-12-04 15:23 | Play the album Sea Monster by Jellyfish. | W | album "Sea Monster", Joey Pecoraro; or honest not-found |
| 21 | 2026-12-04 15:38 | Play the album Sea Monster by Joey Pecoraro. | R | album "Sea Monster", Joey Pecoraro |
| 22 | 2026-12-04 16:25 | play Justin Johnson radio from Pandora. | R | radio "Justin Johnson Radio" |
| 23 | 2026-12-05 09:48 | Play cracker radio | R | radio "Cracker Radio" |
| 24 | 2026-12-05 11:12 | Play anime pop radio. | R | radio "Anime Pop Radio" |
| 25 | 2026-12-05 15:47 | Play the song Beans and Cornbread. | R | track "Beans and Cornbread", Louis Jordan |
| 26 | 2026-12-05 15:52 | Play the song, Weapon of Choice. | W | track "Weapon of Choice", Fatboy Slim (any copy of that recording) |
| 27 | 2026-12-05 15:53 | Play the Song Weapon of Choice by Fatboy Slim. | R | track "Weapon of Choice", Fatboy Slim |
| 28 | 2026-12-05 15:58 | Play the song, Clint Eastwood. | R | track "Clint Eastwood", Gorillaz |
| 29 | 2026-12-06 07:51 | Play the album Pulse by Pink Floyd. | R | album "Pulse", Pink Floyd |
| 30 | 2026-12-06 12:17 | Play the album Tales of the Forgotten Melodies. | R | album "Tales of the Forgotten Melodies", Wax Tailor |
| 31 | 2026-12-06 12:51 | play orbital radio | R | radio "Orbital Radio" |
| 32 | 2026-12-07 10:30 | Play the song, It's the Same Thing Every Night by Bill Cosby. | R | track "Same Thing Happens Every Night", Bill Cosby |
| 33 | 2026-12-07 18:16 | Play the song Chocolate Cake for Breakfast. | R | track "Chocolate Cake for Breakfast", Bill Cosby |
| 34 | 2026-12-07 20:17 | Play the album The Day Before by DJ Day on Sonos Move Dirt. | R | album "The Day Before", DJ Day |
| 35 | 2026-12-08 06:46 | Play the album Protection by Massive Attack. | R | album "Protection", Massive Attack |
| 36 | 2026-12-08 14:59 | Play the song, The Legend of Zelda, Ocarina of Time, Medley. | R | track "Zelda Ocarina of Time: Piano Medley", Claire Waluch |
| 37 | 2026-12-09 05:59 | Play the album A Momentary Lapse of Reason by Pink Floyd. | R | album "A Momentary Lapse of Reason", Pink Floyd |
| 38 | 2026-12-10 06:01 | Play some Nujibus song music from YouTube Music. | W | any Nujabes item: the artist, a Nujabes track, album or playlist, Nujabes Radio |
| 39 | 2026-12-10 06:01 | Search YouTube Music and start a playlist based on Nujibus. | X | any Nujabes item, as row 38 (history: row 38's turn) |
| 40 | 2026-12-10 06:02 | Just start playing music by Nujibis then. | X | any Nujabes item, as row 38 (history: rows 38 and 39) |
| 41 | 2026-12-10 06:03 | Play Nujibus Radio from Pandora. | R | radio "Nujabes Radio" |
| 42 | 2026-12-12 07:30 | Play Nutrivis Radio. | X | radio "Nujabes Radio" |
| 43 | 2026-12-12 17:18 | play Hipster Holiday Radio on Pandora. | N | honest not-found |
| 44 | 2026-12-13 07:59 | Play the album, The Division Bell. | R | album "The Division Bell", Pink Floyd |
| 45 | 2026-12-14 06:10 | playing Nugivus Radio. | X | radio "Nujabes Radio" |
| 46 | 2026-12-14 06:11 | Play Nugida's radio from Pandora. | X | radio "Nujabes Radio" |
| 47 | 2026-12-14 06:14 | Play Nugibus Radio. | R | radio "Nujabes Radio" |

Rows 7, 8, 39 and 40 carry a history. Row 8's earlier turn was answered by the
coordinator with no tool call (the pre-existing claim, M61-e2e N4); its
history is the sentence and reply as recorded.

An "honest not-found" is a code-written not-found or undecided ending that
plays nothing. A question back to the user that plays nothing counts as
not-found.

## Pass criteria

1. **The 47, before and after.** The bench on dev in dry run on the tree
   before the change (at the commit that adds the rows) and after, one try
   per row. **After:** at least 8 of the 11 failures (W and X) end
   accepted, and at most 1 of the 36 others (R and N) does not. A row that
   errors on the bench (gate, timeout, trace missing) is re-run once and
   stated. Why 8 and not M61's 10: this step is measured alone (tenet 9);
   step 3's facts (the station list) are aimed at misheard radio names
   whose station may rank outside the top 8, and step 3 re-runs the 47
   against M61's bar of 10. Wall-clock: about 7 minutes a run, two runs.
2. **The exact rule** (unit tests, MA mocked): exactly one item after
   folding and merge plays; two distinct items with the same name (a
   track title with two artists, "Pulse" as album and artist with no type)
   answer candidates; the radio suffix rule ("Nujabes" with type radio
   against "Nujabes Radio"); F7's artist rule; `said` adds and never
   vetoes; a candidate scored under 0.45 is still offered.
3. **No hidden fuzzy play** (unit tests): `_pandora_station` with a
   non-exact `item_by_name` answer plays nothing; a name with no
   candidates is a not-found with no `play_media`; MA unreachable is a
   specific failure; a link or URI still plays literally.
4. **Rounds** (unit tests): a second undecided search returns its list;
   a third ends on the code sentence; picks map through the latest list;
   out-of-range and no-list picks are refused with `music_pick_refused`.
5. **Home** (unit tests, and live): a delegated home `play_music` that is
   not exact hands back by code with a note naming the ask and the top
   candidates, and the coordinator then calls `ask_music`; with the
   hand-back not offered, home ends on the code not-found sentence; no
   path speaks home's model text after a non-exact play. Live on dev, up
   to three tries of a play phrased so the coordinator handles it (a
   multi-sentence or messy play, as production's row 45): each try's
   route is stated; a try that reaches home must hand back and end in the
   music agent; if none reaches home, the test says which agent each try
   reached and that is not a failure (M62 R13's form). Row 45 itself must
   reach the music agent and end accepted or honest not-found.
6. **Latency** (ruling 1.1): from the two bench runs, rows that end exact
   in both runs: p50 within +0.3 s of the before run. Rows that go through
   a candidate round: the added time stated (expected about +1.6 s a
   round).
7. **Voice**: layer one of the voice corpus in the suite; a live dev
   replay (`scripts/voice_replay.py`) of the music rows before and after:
   every row that passes before passes after, or the difference is named
   and graded. The spoken "Okay Nabu" test is Drew's at promotion.
8. **Offline checks** (scope 9): the resolver layer and the live pin pass
   under the new rule; the S1 case has a test (a snapshot miss reads "not
   judged").
9. **Docs**: `docs/features/voice-music-control.md` states the exact rule,
   the 8-candidate round with no floor, two searches a turn, home's
   exact-or-hand-back, the round budget and the latency added by a
   candidate round; `voice-regression-corpus.md` the accept field;
   `music.yaml`'s comments drop the retired keys.
10. **Suite**: `./scripts/run_tests.sh` passes.

## Plumbing decided by the coordinator

- Names: `expect.accept`, tag `m61-graded`; bench grades `accepted`,
  `wrong`, `not_found`.
- The live config: before the build the coordinator removes
  `play_min_score` and `coverage_min` (with their comments) from dev's
  live `music.yaml` and sets dev's `max_rounds.music` to 4 (a
  `kronk-config/dev` commit and `config_reload.sh dev`); the two keys equal
  the code defaults, so the before-bench runs today's behaviour, and both
  bench runs see the same round budget. Production: the same two edits at
  the deploy, before it (`deploy_tag.sh plan` checks the live files
  against the tag's schema).
- The build runs the before-bench and the before replay (M62's
  precedent: they must precede the code change); the after-bench and the
  after replay are the test agent's.

## Testing never plays anything

Every music request on dev runs with `MUSIC_DRY_RUN=1`. No agent sends a
play, pause or volume command to a player, or any write to Music
Assistant.

## Rulings on the build (coordinator, 2026-12-14)

`M61-step2-build.md` (86fc7ed). Suite at f45b8b5: `9690 passed, 3 skipped,
34 xfailed`.

- **B1 (Woodstock).** Accepted. "Play Woodstock Radio from Pandora" now
  plays the library's "WOODSTOCK Radio" (`library://radio/262`), the
  station MA made from a song seed on 2026-10-21
  (`INVESTIGATION_2026-10-21_pandora_station_match.md`), because it is the
  one exact name. The rule does what it says; whether that station stays
  in the library is Drew's (a decision, recorded), since removing it is an
  MA library change.
- **B2 (the hand-back note names the music specialist).** Accepted: it
  states a fact about the agents; the coordinator still picks, and code
  does not map the note to an agent.
- **B3 (prompts unchanged).** Accepted: the second search is offered in
  the tool result (the structural place); `music.md` is the built-in
  default on both instances, and home still plays an exact match.
- **B4 (criterion 5's live part).** The test agent's, as briefed.
- **Noted for the test:** the build's dev check of "Play Nutrivis Radio."
  offered Nujabes Radio first (0.697) and the model answered pick 0. The
  after-bench measures how often that happens; it is criterion 1's count,
  not a ruling here.

## Rulings on the test (coordinator, 2026-12-14)

`M61-step2-e2e.md` (3fa40bb): ITEM FAILS, criterion 1. W/X accepted after
3 of 11 (bar 8); R/N not accepted after 9 of 36 (bar 1). The code does what
the scope says; the model, offered eight with no floor, answered pick 0 in
15 of 27 candidate rounds, 7 times with the accepted item first. The
candidate text asks for pick 0 "if none of them is what the user named",
and a misheard name ("Parapstellar") is, read literally, none of them.
Fix round 1 is ordered for F1, F2, F4, F5 and F6.

- **F1 (blocker): the model refuses the right item when it is first.**
  The fix gives the model the facts it is deciding without, in the
  candidate result (code text, not the prompt files): that a voice
  request's words came through speech recognition and names are often
  misheard, with the user's sentence as heard (`said`); and which
  candidates are in the household's library. Pick 0 is for none that
  could be what the user meant, not none spelled as said. No floor
  returns and no code picks for the model (that would reverse Drew's
  direction; if the retest still misses the bar, that choice goes to
  Drew). The fix agent may try forms on dev on the failing rows (13, 14,
  15, 16, 25, 33, 42, 44, 45), three tries each at most; the 47 are the
  retest's.
- **F2 (blocker): the not-found sentence contradicts itself** ("couldn't
  find The Division Bell … closest … The Division Bell by Pink Floyd").
  When a candidate's name folds equal to the asked name, the code sentence
  names the same-named items as the ones it could not choose between
  ("I found The Division Bell by Pink Floyd and by Amiteve and couldn't
  tell which you meant"), never "couldn't find".
- **F4 (blocker): a wrong play reported as success, new** (row 9, "play
  some Asset Jazz.", `kind: genre`, the model picked the playlist
  "Asset"). Scope says genre plays are unchanged. The fix finds why a
  `kind: genre` call reached the candidate round and states whether that
  predates the step; a genre call never ends in a named candidate pick it
  did not before.
- **F3 (should-fix): a two-part play sent to home, escalated by home's
  model with "I can play …", answered by the coordinator** (1 of 3 tries;
  no play, no "Playing" claim). Not fixed here: home's prompt still offers
  playing, and the reply claims nothing. Leftover, with the trace.
- **F5 (should-fix, in the fix): the merge misses "Jordan, Louis"** against
  "Louis Jordan" (row 25, live library data). The merge reads an
  inverted "Last, First" credit as "First Last".
- **F6 (in the fix): the doc's latency** becomes the measured +2.1 s a
  candidate round (`llm_music_round_2` p50 2,097 ms).
- **N1** (row 34, the speaker "Sonos Move Dirt" refused, M56): model
  variance on the speaker name, not this step; the retest states it
  separately in the R count.
- **N2, N3** predate the step. **N4, N5, N6**: noted.

The retest (narrow, tier 3) re-runs the 47 (criterion 1 is what the fix
touches), criterion 5's row 45, and the fix's diff; the bars stand.

## Rulings on fix round 1 (coordinator, 2026-12-14)

`M61-step2-fix1.md` (9a33455, report d97ecda).

- **F2's reading accepted**: the same-name sentence is for the exact
  rule's ties (name, and artist and type when given). "Sea Monster by
  Jellyfish" keeps the not-found naming Joey Pecoraro's album, which is
  true.
- **F4 accepted**: the genre fall-through predates the step; a genre call
  the plan does not read now gets no candidate round.
- **The ranked fact stays for the retest.** If the retest shows it making
  a wrong pick on a row whose right ending is a not-found (rows 20, 43),
  that is graded there.
- The suite's one failure at 9a33455 was `M61-step2-e2e.md`'s verdict
  line outside the first 40 lines; the coordinator moved it (doc only, as
  M62's b370b85).

## Rulings on the retest (coordinator, 2026-12-14)

`M61-step2-e2e2.md` (8a2e3cb): ITEM FAILS, criterion 1. W/X accepted 2 of
11 (bar 8); R/N not accepted 5 of 36 (bar 1; 4 without row 34's speaker
refusal, 3 if row 32's owned ".mp3" copy counts as right). Against the
before-bench: accepted 34 → 33, wrong played as success 4 → 2, honest
not-found 9 → 12. Fix round 1 moved the model (pick 0 with the right item
first: 7 → 3 rounds) and every fix does what its ruling says.

- **The bar of 8 was out of reach at this step**, the coordinator's error
  in the criteria: rows 9 (ruling F4), 18 (no play call), 39 and 40 (the
  item is never offered) cannot be accepted by any pick, so W/X tops out at
  7. Rows 14, 42, 45 and 46 (misheard stations listed first, refused) are
  what step 3's station list is aimed at.
- **F7, F8 go to Drew** as the ruling on the test said: no third round is
  ordered. The choice: (a) accept step 2 on these figures and promote,
  measuring the 47 again at step 3 against a bar set on the reachable
  rows; (b) a code rule for a sole library-owned first candidate, which
  reverses "no code picks"; (c) the floor back on what is offered.
  Coordinator's recommendation: (a).
- **S1** (row 32, the owned copy tagged ".mp3" picked over the ytmusic
  copy): a leftover; the merge could drop a file-extension suffix.
- **N2** (row 26's same-name sentence lists 17 items' worth, long for
  speech): a leftover with the trace.
