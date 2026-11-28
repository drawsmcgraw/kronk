# M43 fix round 1: none of these, the artist searched whole, home plays again

Fix agent, 2026-11-28. Orders: `docs/sprint/M43-criteria.md`, "Rulings on
test round 1". Findings: `docs/sprint/M43-e2e.md`.

Commits, in order:

| Commit | What |
|---|---|
| `f588073` | `M43-e2e.md`: a `Verdict: FAILS` line (outside the rulings; below) |
| `d49c29e` | tool_service config loader: a tab inside `[ ]`/`{ }` refused, as PyYAML does (outside the rulings; below) |
| `2f587cf` | F1, F2, F3, F4 |
| this file | Fix report |

## F1: a candidate round always picked

**What changed**
- `orchestrator/tools.py`: `pick: 0` means none of them. The `pick`
  description says "or 0 when none of them is what the user named (0 is
  the right answer then)"; the tool description ends "…call it again with
  pick, or pick 0 for none of them."; the candidate result says "…or pick
  0 if none of them is what the user named." A pick of 0 after a list ends
  on the search's not-found sentence, as a `Could not play music:` result
  (the same text and speech as today's 502), event `music_pick_none`. A
  pick of 0 with no list in the turn is refused as before ("I couldn't
  tell which one you meant."). `Turn.not_found` holds the sentence.
- `config/prompts/music.md` and `prompt_defaults.PROMPTS["music"]`: the
  candidate line ends ", or pick 0 when none of them is what the user
  named." The ruling names the tool text; the prompt said "pick set to the
  number of the one the user meant" with no way out, so it got the same
  clause. Dev and production run the code default (no live `music.md`).
- `tool_service/main.py`: an undecided answer carries `not_found`, the
  502's sentence for the same request. `_candidates` offers only
  candidates at or above `max(hint_min_score, candidate_min_score)`; with
  none, today's 502.
- `tool_service/config_loader.py` `Resolver.candidate_min_score`, field
  default 0.70; `config/music.yaml` ships the same value with its comment.
  Production's live `music.yaml` has no such line and takes the field
  default.

**The ten candidate rounds' scores.** From `kronk-tool_service-dev-1`'s log
(`music undecided: … candidates offered`) and the orchestrator's
`tool_call` events for the second round, 18:10 to 18:33 UTC. The bench file
(`music_stages_2026-11-28_m43-post.json`) holds no scores. The log shows
eleven rounds: the e2e report's ten plus #9, the after-replay's run of the
same orbital sentence (18:23:30, player none).

| # | UTC | Source, row | Query sent | Candidates offered (score) | Round 2 | Per the e2e report |
|---|---|---|---|---|---|---|
| 1 | 18:10:53 | bench, `inc-1108-mushroom-jazz-basement` | `Mushroom Jazz radio` | Groove Armada Radio 0.62; Nujabes Radio 0.59; Moby Radio 0.58; Soulfood Radio 0.57; Parov Stelar Radio 0.57 | pick 2, Nujabes Radio (0.59) | wrong |
| 2 | 18:11:16 | bench, `plan-orbital-station-youtube` | `Orbital Radio Station` | Orbital Radio 0.74; Portishead Radio 0.57; Pitbull Radio 0.56; Moby Radio 0.55; Workout Hits Radio 0.54 | pick 1, Orbital Radio (0.74) | right |
| 3 | 18:12:58 | bench, `inc-1017-pay-the-album-hotel-costes-3` | `Hotel Costes 3`, artist `Atlas`, track | Vanity 0.62; Coraçao 0.60; Electron 0.58; Les Chrysanthèmes 0.51 | pick 3, Electron (0.58) | wrong |
| 4 | 18:14:06 | bench, `eval-play-top-pink-floyd-songs-on-the` | `top songs`, artist `Pink Floyd`, track | Stop 0.50 | pick 1, Stop (0.50) | wrong |
| 5 | 18:14:16 | bench, `eval-play-k-pop-radio-on-sonos-move` | `K-pop radio` | Anime Pop Radio 0.74; City Pop Radio 0.74; Trip Hop Radio 0.74; Moby Radio 0.70; Pink Floyd Radio 0.70 | no pick; searched again (18:14:20, same list), "I couldn't tell …" | no pick (honest) |
| 6 | 18:18:01 | bench, `eval-play-deep-chill-house-radio-from-pandora` | `deep chill house radio` | Deep House Radio 0.74; Coffee House Radio 0.73; Eels Radio 0.67; Lo-Fi Chill Radio 0.65; Hotel Costes Radio 0.63 | pick 1, Deep House Radio (0.74) | fair |
| 7 | 18:18:12 | bench, `eval-clay-thief-recreperation-radio-on-pandora` | `Clay Thief Recreperation Radio` | Thievery Corporation Radio 0.74; Joey Pecoraro Radio 0.56; 90s Alternative Radio 0.55; Bottom Of The River Radio 0.54; Andy Grammer Radio 0.53 | pick 1, Thievery Corporation Radio (0.74) | right |
| 8 | 18:19:06 | bench, `eval-start-a-zzqx-florbent-radio-station-on` | `zzqx florbent radio station` | Orbital Radio 0.53 | pick 1, Orbital Radio (0.53) | wrong |
| 9 | 18:23:30 | after-replay, the orbital sentence | `orbital radio station` | as #2 | pick 1, Orbital Radio (0.74) | (not in the report; right) |
| 10 | 18:31:54 | by hand, "Late evening from Radio on Pandora" | `Late evening from Radio on Pandora` | Weezer Radio 0.66; Pink Floyd Radio 0.64; Kyle Kinane Radio 0.63; Anime Pop Radio 0.62; French Dinner Radio 0.62 | pick 1, Weezer Radio (0.66) | wrong |
| 11 | 18:32:11 | by hand, the same | the same | the same | no pick: `{"query": …}` only, no player, 503 | no pick |

**They separate.** Every right or fair pick scored 0.74 (#2, #6, #7, #9),
and so did the top candidate of each of those rounds. Every wrong pick
scored 0.50 to 0.66 (#1 0.59, #3 0.58, #4 0.50, #8 0.53, #10 0.66), and the
top candidate of each wrong round was at most 0.66. **The floor is 0.70**,
halfway across the gap between the highest wrong (0.66) and the lowest
right (0.74). With it, rounds 1, 3, 4, 8 and 10 answer today's 502 ("I
couldn't find … The closest I found was …"); 2, 6, 7 and 9 still offer
their right candidate. Round 5 (K-pop: three candidates tied at 0.74, none
of them K-pop) stays a candidate round; the floor does not separate it,
and pick 0 is what answers it. The counts are small: nine picks.

**Tests** (`tests/test_m43_music_agent.py`):
`test_pick_zero_ends_on_the_not_found_sentence`,
`test_pick_zero_with_no_list_in_the_turn_is_refused`,
`test_the_candidate_floor_offers_the_right_rounds_only` (rounds 1, 2, 7, 8
and 10 as logged, scored by the real resolver against those station names:
0.618, 0.74, 0.74, 0.53, 0.611, so the wrong ones offer nothing and the
right ones offer the right station),
`test_the_candidate_floor_is_a_resolver_field_above_the_hint_floor`,
`test_undecided_carries_the_502_sentence`,
`test_below_the_candidate_floor_is_todays_502`; the menu test checks the
two texts. The refused-pick test no longer lists 0.

## F2: a separate artist dropped the combined search

**What changed**
- `tool_service/music_resolve.py` `normalize(query, artist,
  combine_artist=False)`: with `combine_artist`, a separate artist is
  appended as " by <artist>" (unless the query already ends with it) and
  the text is then split as when the user said it. The result is the
  `Query` of the combined form: text "Destiny Waving by Ulrich Schnauss",
  name "Destiny Waving", artist "Ulrich Schnauss", so both variants are
  searched and the combined text is scored. M11's decision path already
  did the same (`music_decide.py`, `normalize(f"{name} by {artist}")`).
- `tool_service/main.py`: `POST /music` passes `combine_artist=True`;
  `/music/voice` passes False and keeps its behaviour byte for byte. The
  shadow wrapper moved into `_play_music(req, combine_artist)`, unchanged.

`/music/voice` was left alone. The blueprint splits "X by Y" itself and
sends the artist apart, so the same change is probably right there too,
but nothing here shows it: no blueprint hand-off row was measured.

**Tests**: `test_a_separate_artist_searches_title_by_artist_on_music`
(inc-1019's shape: the bare search finds "DESTINY WAVE" at 0.86, the
combined one finds "Destiny Waiving"),
`test_the_voice_route_reads_the_artist_as_before` (bare title searched
alone, "DESTINY WAVE" plays, as before),
`test_normalize_combines_as_if_the_artist_was_said` (5 cases), and
`test_the_live_pin_holds_with_the_artist_passed_apart`: each of the 22
pinned live-music rows that name an artist, sent as the music agent sends
it (query the title, `artist` apart), gives the same status, answer and
Music Assistant reads as the combined query the pin holds. With the old
`normalize` call, 24 of these tests fail (all 22 rows, plus the inc-1019
test and the floor test); with the fix, all pass.

## F3: plays the coordinator gave to `ask_home` failed

**What changed**
- `orchestrator/agents.py`: home's `tool_names`, `terminal_tools`,
  `description` and `routing_hint` are their pre-M43 values again
  (`play_music` tenth, terminal). `AgentConfig.tool_defs()` gives an agent
  without `no_answer` the `play_music` definition without `pick` and
  without the candidate sentence (`tools.without_candidates`). `run_stream`
  makes a `Turn` only for an agent with `no_answer`, so home's
  `play_music` gets none and behaves as before M43: no `candidates` field,
  a pick argument ignored, a miss is the 502 and terminal.
- `config/prompts/home.md` and `prompt_defaults.PROMPTS["home"]`: byte for
  byte the pre-M43 text (`git diff c01c63a^` shows nothing for either).
- Routing unchanged: `music`, `music_url`, `music_another` still route to
  `music`.
- Docs: `voice-music-control.md` ("One music path") and `README.md`'s
  agent table say home keeps `play_music` for delegated plays, with no
  candidate round.

**Test deltas, shrunk**
- `tests/test_m21_pins.py`: home's prompt, tool names and terminal tools
  are compared unchanged again. Left: `ask_music` out of the coordinator's
  menu and tool names, and home's `play_music` definition swapped back for
  the pinned one (it gained `artist` and a new `query` description in M43;
  home's copy has no `pick`). `_pre_m43`, `_M43_HOME_*` and
  `_M43_ASK_HOME_BEFORE` are gone. Keys whose expected value M43 still
  changes, rendered with the delta off against the fixtures (the build
  listed 496 variants, home's base text, 4 menus, 3 values):
  - `prompts.json` variants, 11, all tool hashes:
    `pipeline|direct|call=0|tools`, `pipeline|direct_voice_origin|call=0|tools`,
    `pipeline|direct_webui_local|call=0|tools`, `pipeline|home_ok|call=0|tools`,
    `pipeline|home_ok_voice_origin|call=0|tools`,
    `pipeline|home_escalated|call=0|tools`, `|call=1|tools`,
    `pipeline|home_failed_debug|call=0|tools`, `|call=1|tools`,
    `pipeline|home_failed_friendly_voice|call=0|tools`, `|call=1|tools`;
  - base text: none;
  - `menus.json`: `home|esc=0`, `home|esc=1`, `coordinator|esc=0`,
    `coordinator|esc=1`;
  - `values.json`: `agent.coordinator.tool_names`.
- `tests/test_spoken_reply.py`, `tests/test_voice_stream.py`: their stand-in
  models told agents apart by "offered `play_music`" = music; home has it
  again, so home is recognised first (by `get_weather` / `control_music`).
- `tests/test_music_shadow.py`: its stand-in for `_play_music_live` takes the
  new argument.
- Routing pins and corpus route expectations: unchanged (routing did not
  move).

**Tests**: `test_music_agent_shape` and
`test_music_prompt_is_the_shipped_file_and_short` now assert home holds
`play_music` and its play line; `test_home_menu_has_play_music_without_pick`,
`test_home_play_music_asks_for_no_candidates_and_its_miss_is_terminal`,
`test_a_play_delegated_to_home_plays`.

## F4 (pick-round part): the pick dropped the player

**What changed**: `orchestrator/tools.py`. The undecided call's `player` and
`shuffle` are kept on the `Turn`; a pick that carries no `player` (or no
`shuffle`) takes them. A pick that names its own player keeps it.

**Tests**: `test_a_pick_without_a_player_inherits_the_searchs`,
`test_a_pick_with_its_own_player_keeps_it`.

## Dev tries (job 5)

Dev pair rebuilt from the tree with `2f587cf`'s content
(`docker compose --profile dev up -d --build tool_service-dev
orchestrator-dev`); the images' `agents.py`, `tools.py`,
`prompt_defaults.py`, `main.py`, `music_resolve.py` and `config_loader.py`
compare byte-equal to the tree. `/dev/api/status`:
`tool_service.music_dry_run True`. Dev's live config loads with
`config/prompts/music.md: file is missing; the built-in default prompt is in
effect`, and its `music.yaml` has no floor line (field default 0.70, as
production will run). Production containers untouched (up 2 hours).

One try each, 19:02 to 19:03 UTC, on `/dev/voice/api/chat`, each sent only
when `music_stages.gate` was open (dry run on, no satellite busy, no MA
queue playing, no production pipeline span in five minutes; it never had
to wait). Music Assistant players compared before and after: no change.
Script in the session scratchpad; not committed.

1. "Play the album Destiny Waving by Ulrich Schnauss. in the Kitchen":
   `Dry run: would play the album Destiny Waiving by Ulrich Schnauss and Mark Peters on the Kitchen speaker. Nothing was sent to the speaker.`
   Route `music/music`, one round. `play_music` input `{"artist": "Ulrich Schnauss", "media_type": "album", "player": "Kitchen", "query": "Destiny Waving"}`.
   `music.resolve` stage 2, best 0.981, winner. `music.dry_run`
   `ytmusic--kGmHoQDn://album/MPREb_FZkLnRytAxt`, "Destiny Waiving" by
   "Ulrich Schnauss and Mark Peters", album, kitchen puck. Right (before
   M43 the same album; the e2e run: "DESTINY WAVE").
2. "Play top songs by Weird Al Yankovic. in the Kitchen":
   `Dry run: would play the artist Weird Al Yankovic on the Kitchen speaker. Nothing was sent to the speaker.`
   Input `{"artist": "Weird Al Yankovic", "player": "the Kitchen", "query": "top songs"}`;
   tool_service: `music resolve 'top songs by Weird Al Yankovic' [None] stage 1, 68 candidates -> artist 'Weird Al Yankovic' by None ytmusic--kGmHoQDn://artist/UCa4LILjjT1YCeo5Xg9rQTMQ (0.87)`.
   Right (the e2e run: artist "Top Songs Of 2023").
3. "Play the song Lunch Lady Lane by Adam Sandler. in the Kitchen":
   `Dry run: would play the track Lunchlady Land by Adam Sandler on the Kitchen speaker. Nothing was sent to the speaker.`
   Input `{"artist": "Adam Sandler", "player": "the Kitchen", "query": "Lunch Lady Lane"}`;
   `music resolve 'Lunch Lady Lane by Adam Sandler' [None] stage 1, 51 candidates -> track 'Lunchlady Land' by 'Adam Sandler' ytmusic--kGmHoQDn://track/HsqyxsogrvA (0.92)`.
   Right (the e2e run: album "Lunch Lady Land" by Klass of 97).
4. "Play Mushroom Jazz radio. in the Basement Theater":
   `I couldn't play that. I couldn't find a station called Mushroom Jazz in Music Assistant.`
   Input `{"media_type": "radio", "player": "the Basement Theater", "query": "Mushroom Jazz"}`
   (the model dropped "radio" from the query this time); `music resolve 'Mushroom Jazz' [radio] stage 1, 50 candidates -> radio 'Groove Armada Radio' by None library://radio/302 (0.41) BELOW THRESHOLD`.
   Under `hint_min_score`, so no closest name and no candidate round.
   Honest, as before M43 (the e2e run: Nujabes Radio by pick).
5. "Start a zzqx florbent radio station on YouTube Music. in the Kitchen":
   `I couldn't play that. I couldn't find a station called zzqx florbent radio station in Music Assistant. The closest I found was Orbital Radio.`
   Best 0.53: above the hint floor, below the candidate floor, today's 502.
   Honest (the e2e run: Orbital Radio by pick).
6. "Start an orbital radio station on YouTube Music. in the Kitchen":
   `Dry run: would play the radio Orbital Radio on the Kitchen speaker. Nothing was sent to the speaker.`
   Two rounds. Round 1 `{"media_type": "radio", "player": "Kitchen", "query": "orbital radio station"}`;
   `music undecided: 1 candidates offered: radio 'Orbital Radio' (0.74)`
   (the four under 0.70 no longer offered); round 2 `{"pick": 1, "media_type": "radio", "player": "Kitchen", "query": "orbital radio station"}`;
   `music.dry_run` `library://radio/294`, station Orbital Radio, kitchen puck. Right.

Latency 1.68, 3.38, 1.53, 1.58, 2.48, 2.59 s. `music_stages.bench_verdict`
was handed the sent text (with " in the …"), not a corpus row's text; it
read `none` for #1, `artist_only` for #2 and #3, `radio` for #6. Not a
bench grade. Pick 0 was not reached live: no try came to a candidate round
where none was right.

## Outside the rulings (two commits, each revertable alone)

The suite could not pass on the rulings' changes alone, and the tree has to
stay clean on `main`. Two pre-existing faults blocked it:

1. **`test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict`**
   failed on the committed tree since `f7b8c94`:
   `AssertionError: assert ['M43-e2e.md'] == []`. The report's
   `## Overall verdict: FAIL` is not a form `scripts/work_export.py` reads
   (`Verdict: PASSES|FAILS|NOT DETERMINED`). `f588073` adds
   `Verdict: FAILS` on line 3, as M41 and M42 have it. Nothing else in the
   report changed. (`test_m34_work_db.py` failed with it while uncommitted,
   as the build report describes.)
2. **`test_config_fix2.py::test_both_loaders_agree_on_generated_texts`**
   failed once `music.yaml` grew by the floor's lines: the seeded edits
   moved and landed on `type_words: {…, song: track,\tartist: …}`, which
   the orchestrator's PyYAML refuses (`not valid YAML: found character '\t'
   that cannot start any token`) and tool_service's ruamel accepted. The
   fault is in the code at HEAD: `a: {b: 1,\tc: 2}` splits the two loaders
   there, and the generated texts find it on 9 of seeds 1 to 40 on the
   unchanged files. Seed 21 missed it by luck. `d49c29e` makes
   tool_service refuse a tab between tokens inside `[ ]` or `{ }` after a
   successful parse (comments and quoted scalars excepted), at the tab's
   line, plus four `ONE_LANGUAGE` rows. Neither live `music.yaml` has a
   tab (`grep -c` 0 for prod and dev), so no live file changes meaning.

## Suite

`./scripts/run_tests.sh` on `2f587cf`, tree clean, last line:

```
8890 passed, 3 skipped, 62 xfailed, 6 warnings in 232.39s (0:03:52)
```

## Not settled

- **A second loader difference, not fixed**: `a: [pandora:]` reads
  `[{'pandora': None}]` in the orchestrator and `['pandora:']` in
  tool_service. Seed 16 of the generated texts finds it (seed 21, the
  suite's, does not). Adjacent; for the coordinator.
- **`/music/voice` and F2**: left as it was (above). The same change is
  probably right there; showing it needs blueprint hand-off rows.
- **The floor stands on nine picks.** Round 5's kind (several candidates
  tied at 0.74, none right) stays a candidate round; pick 0 is its answer,
  and it was not exercised live.
- **The music prompt changed with the tool text** (F1, above).
- **Narration**: `agents._tool_narration` shows "putting on that one..." for
  any pick, 0 included (web UI status line only, never spoken). Adjacent.
- **F4's other parts** (the coordinator's rewrite drops the room, the room
  in the query) are left over, per the ruling.
- Case #4 above: the model dropped "radio" from the query this time, so the
  search ran on "Mushroom Jazz" (best 0.41) and the answer names no closest
  station. The 502 is honest; the missing hint is the model's reading, not
  the fix.

No question for Drew.
