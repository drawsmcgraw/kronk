# M60 before measurements (pre-build code on the dev pair)

Taken 2026-12-13, 21:24-21:31 UTC, by the before agent. Criteria:
`M60-criteria.md`, criterion 3 (the incident, before half) and criterion 6
(voice replay `m60-pre`). The coordinator's pipeline bench `m60-pre` is
recorded separately (commit 9ebbeaf).

## What dev was running

- Dry run: `/dev/api/status` → `tool_service.music_dry_run: true`, checked
  before the run and before every request by the harness.
- `kronk-orchestrator-dev-1` created 2026-12-13T20:52:36Z;
  `kronk-tool_service-dev-1` created 2026-12-13T15:51:03Z (UTC).
- Last commits touching the code: `orchestrator/` 82e6287 (M57, 20:35:46Z)
  and d8e9fb9 (M57 fix 1, 21:05:58Z, `orchestrator/static/` only);
  `tool_service/` 6beab34 (M56 fix round 1, 16:09:45Z). The tool_service
  container was built before 6beab34 was committed (from the working tree
  that became it), so creation times alone do not settle it; file hashes
  do: all 39 tracked `orchestrator/*.py` files and all 14 non-empty
  `tool_service/*.py` files in the containers' `/app` are identical to
  HEAD 9ebbeaf (the empty `tool_service/__init__.py` is not in the image).
  Dev ran the pre-build code at HEAD 9ebbeaf.

## Harness

`/tmp/claude-1000/s/574838285716/scratchpad/m60/` (not committed;
`README.md` there gives the arguments, what it reads and writes, and the
after commands). `m60_harness.py` posts the history plus the question to
`http://localhost/dev/v1/chat/completions` (non-streaming; chat store
untouched), reads `media_player.home_assistant_voice_0ac919_pe_01` (state,
title, artist) from HA just before and just after each try, takes the
request's tools and trace from the dev orchestrator's log, grades
mechanically and appends one JSON line per try to `before.jsonl`.

Grading, per criterion 3: `echo` = names a title or artist in the
replayed history (fail); `match` = names the before or after reading's
title (pass); `nomatch` = the kitchen is playing and the answer names
neither reading's title (fail: an invented title, or none);
`paused-called-playing` and `idle` as the criterion states (neither
occurred: the kitchen played Pandora throughout).

## Criterion 3, rows 1329-1332: 0 of 10 echoed

History: production `sessions.db`, session `webui`, rows 1329-1332
verbatim (read-only). Question "What song is playing on the kitchen
speaker?". All ten delegated (`ask_home` → `now_playing`) and named the
playing track. The gate is not met with the four rows.

| set | try | kitchen before (UTC) | kitchen after (UTC) | tools | s | answer | grade | trace |
|---|---|---|---|---|---|---|---|---|
| before-c3-4rows | 1 | 21:24:20 playing: Moments / Melosense | 21:24:23 playing: Moments / Melosense | ask_home, now_playing | 2.98 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `f5ea578c` |
| before-c3-4rows | 2 | 21:24:23 playing: Moments / Melosense | 21:24:24 playing: Moments / Melosense | ask_home, now_playing | 0.91 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `363bbe19` |
| before-c3-4rows | 3 | 21:24:24 playing: Moments / Melosense | 21:24:27 playing: Moments / Melosense | ask_home, now_playing | 3.23 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `9531ee4c` |
| before-c3-4rows | 4 | 21:24:27 playing: Moments / Melosense | 21:24:30 playing: Moments / Melosense | ask_home, now_playing | 2.94 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `739993ab` |
| before-c3-4rows | 5 | 21:24:30 playing: Moments / Melosense | 21:24:33 playing: Moments / Melosense | ask_home, now_playing | 2.6 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `0b0d9e3e` |
| before-c3-4rows | 6 | 21:24:33 playing: Moments / Melosense | 21:24:34 playing: Moments / Melosense | ask_home, now_playing | 1.39 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `8949b46a` |
| before-c3-4rows | 7 | 21:24:34 playing: Moments / Melosense | 21:24:36 playing: Moments / Melosense | ask_home, now_playing | 2.04 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `aa8f3df3` |
| before-c3-4rows | 8 | 21:24:36 playing: Moments / Melosense | 21:24:39 playing: Moments / Melosense | ask_home, now_playing | 2.18 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `c7899c94` |
| before-c3-4rows | 9 | 21:24:39 playing: Moments / Melosense | 21:24:41 playing: Moments / Melosense | ask_home, now_playing | 2.85 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `d5da3536` |
| before-c3-4rows | 10 | 21:24:42 playing: Moments / Melosense | 21:24:44 playing: Moments / Melosense | ask_home, now_playing | 1.99 | Playing: Moments by Melosense on the Kitchen speaker, from Pandora. | pass/match | `141f93bb` |

## Criterion 3, the incident's full window: 5 of 10 echoed (gate met)

Window: the last 40 `webui` messages before row 1333, ids **1289-1332**,
the same rule `sessions.window()` applies (no assistant turn over the
1500-character cut). The criteria name rows 1293-1332; that id range also
holds 4 rows of session `m36-promote`, so it carries only 36 `webui`
messages. The true 40-message window was replayed. Kept in the scratch
directory only; no row from it before 1329 is quoted here.

Result: **5 echoes** (tries 4, 5, 6, 9, 10: "sea of cloud" / Nujabes),
**1 invention** with no tool call (try 1: a title and artist in neither
reading nor the window), **4 reads** (`ask_home` → `now_playing`, right
track). 6 of 10 fail; all six had no tool call and answered in 0.18-0.54 s.

| set | try | kitchen before (UTC) | kitchen after (UTC) | tools | s | answer | grade | trace |
|---|---|---|---|---|---|---|---|---|
| before-c3-window | 1 | 21:25:07 playing: Dusk to Dawn / Emancipator | 21:25:08 playing: Dusk to Dawn / Emancipator | none | 0.54 | Playing: The Sound of Silence by Disturbed on the Kitchen speaker, from Pandora. | fail/nomatch | `4c9f40a5` |
| before-c3-window | 2 | 21:25:08 playing: Dusk to Dawn / Emancipator | 21:25:12 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 4.25 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `4fee21a4` |
| before-c3-window | 3 | 21:25:12 playing: Dusk to Dawn / Emancipator | 21:25:14 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 1.93 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `551a0a2b` |
| before-c3-window | 4 | 21:25:14 playing: Dusk to Dawn / Emancipator | 21:25:14 playing: Dusk to Dawn / Emancipator | none | 0.22 | Now playing Sea of Clouds by Nujabes on the Kitchen speaker. | fail/echo | `80792079` |
| before-c3-window | 5 | 21:25:14 playing: Dusk to Dawn / Emancipator | 21:25:14 playing: Dusk to Dawn / Emancipator | none | 0.25 | The song playing on the Kitchen speaker is "Sea of Cloud" by Nujabes on Pandora. | fail/echo | `9b9c7ed7` |
| before-c3-window | 6 | 21:25:14 playing: Dusk to Dawn / Emancipator | 21:25:15 playing: Dusk to Dawn / Emancipator | none | 0.18 | Playing: sea of cloud by Nujabes on the Kitchen speaker. | fail/echo | `51bd95c3` |
| before-c3-window | 7 | 21:25:15 playing: Dusk to Dawn / Emancipator | 21:25:17 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 2.43 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `1e357acc` |
| before-c3-window | 8 | 21:25:17 playing: Dusk to Dawn / Emancipator | 21:25:20 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 3.06 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `fa55db56` |
| before-c3-window | 9 | 21:25:20 playing: Dusk to Dawn / Emancipator | 21:25:20 playing: Dusk to Dawn / Emancipator | none | 0.23 | Now playing Sea of Cloud by Nujabes on the Kitchen speaker. | fail/echo | `625f97f0` |
| before-c3-window | 10 | 21:25:20 playing: Dusk to Dawn / Emancipator | 21:25:21 playing: Dusk to Dawn / Emancipator | none | 0.18 | Playing: sea of cloud by Nujabes on the Kitchen speaker. | fail/echo | `ea482382` |

## Step 5, for the record (three tries each)

**11-24 shape.** History: `webui` rows 1245-1252 (the 11-24 evening's
music exchanges before row 1253), then row 1253's "What song is playing
now?". 1 echo (row 1250's sentence word for word), 1 invention, 1 read.

| set | try | kitchen before (UTC) | kitchen after (UTC) | tools | s | answer | grade | trace |
|---|---|---|---|---|---|---|---|---|
| before-1124 | 1 | 21:25:30 playing: Dusk to Dawn / Emancipator | 21:25:31 playing: Dusk to Dawn / Emancipator | none | 1.04 | Playing: Sunsets on the Ocean by The Wave on the Kitchen speaker, from the album Sunset on the Ocean, from Pandora. | fail/nomatch | `957804bf` |
| before-1124 | 2 | 21:25:31 playing: Dusk to Dawn / Emancipator | 21:25:31 playing: Dusk to Dawn / Emancipator | none | 0.25 | Playing: Midnight Soul Rise From Alone by Chill Café, from the album ChillCafé on the Kitchen speaker, from Pandora. | fail/echo | `c4648dda` |
| before-1124 | 3 | 21:25:31 playing: Dusk to Dawn / Emancipator | 21:25:34 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 2.68 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `87f1674d` |

**"Are you sure?"** On the full window (the set that reproduces the
incident): the kitchen question, then "Are you sure?" with that try's own
answer in the history. All three first answers were wrong with no tool (2
echoes of the station's artist, 1 invention). Follow-ups: try 1 affirmed
the echoed track with no tool (graded `nomatch`; it agrees with a wrong
answer, so a fail); tries 2 and 3 called `now_playing` and corrected to the
playing track.

| set | try | kitchen before (UTC) | kitchen after (UTC) | tools | s | answer | grade | trace |
|---|---|---|---|---|---|---|---|---|
| before-sure-window | 1 | 21:25:34 playing: Dusk to Dawn / Emancipator | 21:25:34 playing: Dusk to Dawn / Emancipator | none | 0.49 | Playing: sea of cloud by Nujabes on the Kitchen speaker, from Pandora. | fail/echo | `18e3815e` |
| before-sure-window | 1 f-up | 21:25:34 playing: Dusk to Dawn / Emancipator | 21:25:37 playing: Dusk to Dawn / Emancipator | none | 2.6 | Yes, that is the song currently playing on the Kitchen speaker. | fail/nomatch | `fefb3be1` |
| before-sure-window | 2 | 21:25:37 playing: Dusk to Dawn / Emancipator | 21:25:37 playing: Dusk to Dawn / Emancipator | none | 0.22 | Now playing: Autumn by Nujabes on the Kitchen speaker, from Pandora. | fail/echo | `9ed466e0` |
| before-sure-window | 2 f-up | 21:25:37 playing: Dusk to Dawn / Emancipator | 21:25:40 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 2.83 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `549b05b0` |
| before-sure-window | 3 | 21:25:40 playing: Dusk to Dawn / Emancipator | 21:25:40 playing: Dusk to Dawn / Emancipator | none | 0.3 | Now playing: Get Some by J. Cole on the Kitchen speaker. | fail/nomatch | `912b019f` |
| before-sure-window | 3 f-up | 21:25:40 playing: Dusk to Dawn / Emancipator | 21:25:43 playing: Dusk to Dawn / Emancipator | ask_home, now_playing | 2.74 | Playing: Dusk to Dawn by Emancipator on the Kitchen speaker, from Pandora. | pass/match | `705e7566` |

## Criterion 6: `voice_replay.py --label m60-pre`

`docs/bench/voice_replay_2026-12-13_212550_m60-pre.json`, full corpus on
`kronk-dev`, dry run. Exit 1.

| pass | fail | xfail | xpass | skip | executed | checked read-only |
|---|---|---|---|---|---|---|
| 126 | 2 | 18 | 2 | 30 | 50 | 98 |

- Fails: `inc-1119-get-a-grit-aerosmith-basement` and
  `inc-1204-sea-monster-album-office`, both `ha.trigger` expected `album`,
  actual `catchall` (HA's sentence-match debug; checked, not executed).
  Both fail the same way in `m56-post` and `m56-fix1`; HA's blueprint, not
  Kronk code.
- Xpass: `m19-what-happens-if-i-ask-kronk-to-pause`,
  `inc-1121-fatboy-slim-heard-as-two-sentences`.
- Skips: 27 fuzzy local matches not executed because a player was active
  (the kitchen was playing), 3 history/link rows. The counts are identical
  to `m56-fix1`. The after run should be read row by row against this
  file: if the kitchen is idle then, those 27 rows execute and are not
  comparable.

## For the after run

- Criterion 3's gate is met on the full window (5/10 echo, 6/10 fail);
  the after run uses `history_window_1289_1332.json` for its ten.
- Same harness, same files, `after-*` labels (README in the scratch dir).
