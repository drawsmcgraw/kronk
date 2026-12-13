# M60 fix 1: the replay grades a "what's playing" row by its answer, not its path

Fix agent, 2026-12-13 (UTC), on top of `6b68f03`. Test ruling 2 in
`docs/sprint/M60-criteria.md` (finding 2 of `docs/sprint/M60-e2e.md`):
corpus row `m19-hey-ask-kronk-whats-playing` failed in m60-post with a true
answer the coordinator took from the playing line instead of `now_playing`.
Since the patch run rolls back on a row that passed in its baseline and
fails twice after (`scripts/upgrades.py` `replay_regressions`), a row that
flips on the path is a false rollback. Nothing in `orchestrator/` or
`tool_service/` changed.

## Change

`scripts/voice_replay.py`, within the existing row schema (no new field):

- `answers_from_line(row, kev)`: the row expects `tool: now_playing`, has no
  `expect.direct` (it reaches the coordinator; the `now_playing` rule runs
  the tool itself and never sees the line), and the run called neither
  `now_playing` nor any tool other than `ask_home`.
- For such a run, `line_answer_check` stands in for the `tool` check
  (`compare_kronk`'s new `line_check` argument), as check `answer from the
  line`:
  - the fact the model had: `kronk.playing` and `kronk.playing_line` from
    the coordinator's span, read from Tempo on loopback
    (`playing_from_trace`, up to 20 s for the trace to land);
  - the titles: HA's player snapshots just before and just after the row
    (the replay already takes the one before), each `media_title` of a
    player playing, paused or buffering whose title the line also held;
  - pass: the answer names one of those titles, whole or the part before a
    parenthesis or " - ", near-verbatim (0.9 similarity over a run of the
    answer's words, so "Sadness" for "Sadeness" passes, per test ruling 1);
    a player paused in both snapshots must be called paused. With
    `kronk.playing: none`, the answer must say nothing is playing;
  - fail: a title no player had, an answer naming nothing, a failed read,
    no line in the trace.
- A run that called `now_playing` is checked as before. The record carries
  `playing` (outcome and line) for every graded run.

Rows it applies to (pinned by `test_corpus_rows_graded_by_their_answer`):
`m19-hey-ask-kronk-whats-playing`, `m19-ask-kronk-what-song-is-this` (still
`xfail.live`), `eval-what-song-is-playing-in-the-kitchen`,
`eval-what-s-playing-on-the-kitchen`, `eval-what-s-playing-on-the-kitchen-2`.
The five direct `now_playing` rule rows (`inc-0915-who-is-this`,
`eval-what-song-is-this`, `-2`, `-3`, `eval-what-s-playing`) are unchanged.

`docs/features/voice-regression-corpus.md`: "Answers from the playing line
(M60 fix 1)" under Layer two, with the rows and the stated limits.

`tests/test_voice_replay.py`: 16 tests (row eligibility, the corpus row
list, true / respelled / short / echoed / invented / refusal answers, a TV
title not in the line, a title no player had, a track that moved on, paused,
nothing playing, failed read and missing line, the check standing in for the
tool check, `replay_row` end to end, the Tempo read and its failure). All 16
fail or error on the pre-fix script (14 failed, 2 errors).

## Suite

`./scripts/run_tests.sh`: `1 failed, 9516 passed, 3 skipped, 65 xfailed`.
The failure is not this change; it fails the same at `6b68f03` with this
change stashed:

```
FAILED tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict
E       AssertionError: assert ['M60-e2e.md'] == []
```

`docs/sprint/M60-e2e.md` has no verdict line in a form the work export reads
(`scripts/work_export.py` VERDICT_FORMS, first 40 lines). The coordinator's
file; left as is.

## Replay

`python3 scripts/voice_replay.py --label m60-fix1` on `kronk-dev`, dry run on
(`/dev/api/status`: `{'status': 'ok', 'music_dry_run': True}` before each
start). The first run stopped after 114 of 178 rows (exit 3) on
`media_player.upper_shield` (off → paused, "Scrubs") and `upper_shield_2`
(idle → paused). HA's history shows the upper Shield changing nine times
between 22:12:00 and 22:13:16 (idle, off, paused, playing): someone in the
house working the TV. No row sent anything to a Shield: the row before the
stop was `play_music` that found no station (no dry-run line), and every
dry-run line in dev tool_service's log names the Office speaker. Two
restarts for the rows not reached stopped the same way after 3 rows each
(the TV again). After both Shields held still for 3 minutes (22:16:18), the
remaining 61 rows ran to the end (exit 1: the two older fails). Every one
of the 178 rows has exactly one result across the four files, the patch
run's own way of finishing a replay a player stopped (K5):

- `docs/bench/voice_replay_2026-12-13_221047_m60-fix1.json` (114 rows, stopped)
- `docs/bench/voice_replay_2026-12-13_221258_m60-fix1-rest.json` (3 rows, stopped)
- `docs/bench/voice_replay_2026-12-13_221309_m60-fix1-rest2.json` (3 rows, stopped)
- `docs/bench/voice_replay_2026-12-13_221623_m60-fix1-rest3.json` (58 rows, complete)

| run | pass | fail | xfail | xpass | skip |
|---|---|---|---|---|---|
| m60-post | 125 | 3 | 18 | 2 | 30 |
| m60-fix1 (four files) | 137 | 3 | 23 | 1 | 14 |

Not comparable row for row with m60-post on the fuzzy local rows: the
kitchen played through m60-post; here no Music Assistant speaker played in
the first file (16 rows skipped there ran) and the Shield played in the last
(10 fuzzy rows skipped).

The changed rows against m60-post:

| row | m60-post | m60-fix1 | how |
|---|---|---|---|
| `m19-hey-ask-kronk-whats-playing` | fail (no tool, true answer from the line, trace `cb539a64`) | pass | `ask_home` → `now_playing`, "Nothing is playing on the Office speaker." (trace `e8e7d8ba`); the tool path, so the new check did not run |
| `m19-ask-kronk-what-song-is-this` | xfail | xfail | no tool; new check ran: Tempo gave `none` / "Nothing is playing on any speaker."; the answer ("I do not have the capability to identify songs based on audio input. …") says neither, so it fails, as it should (trace `34cff1b2`) |
| `eval-what-s-playing-on-the-kitchen` | skip | pass | `ask_home` → `now_playing` |
| `eval-what-s-playing-on-the-kitchen-2` | skip | pass | `ask_home` → `now_playing` |
| `eval-what-song-is-playing-in-the-kitchen` | skip | **fail** | `ask_music` → `play_music` ("I couldn't find a track called current song"), trace `4e702bf5`. Not the line path; the tool check, as before. See below. |

The line path's pass side did not come up live (no row answered a title
from the line this run). Regraded offline with the new code, m60-post's
failing run of `m19-hey-ask-kronk-whats-playing` (its speech, its trace's
line from Tempo, m60-post's player snapshots) comes out `pass`: `tier`,
`rule`, `answer from the line` all true, title "Sadeness (Part I / Extended
Trance Mix)".

Other status changes against m60-post are the skip set above, plus
`m19-what-happens-if-i-ask-kronk-to-pause` xpass → xfail (model variance on
a marked row). The two older fails (`inc-1119-get-a-grit-aerosmith-basement`,
`inc-1204-sea-monster-album-office`: `ha.trigger` expected `album`, actual
`catchall`) fail as before.

## Observations

1. **`eval-what-song-is-playing-in-the-kitchen` sends "what song is playing"
   to `play_music`, older than M60.** The coordinator delegated to
   `ask_music`, which searched for a track called "current song" and found
   nothing (no dry-run line, nothing played). Its history in
   `docs/bench/`: pass on `ask_home` → `now_playing` in every run through
   m45-post (2026-11-29), fail the same way in m46-post and m53-check, pass
   in m56-post, skipped in m60-pre and m60-post (the kitchen played). So
   it fails 3 of its last 4 executed runs, the first two before M60. In a
   patch run it is a flapper or a false rollback by itself; not this fix's
   scope.
2. **Limits of the new check**, stated in the feature doc: it does not ask
   which room the title played in (the tool path's check did not either),
   and a true no-tool answer that names no title, such as "nothing is
   playing in the office" while the kitchen plays, fails.
