# M61-step4 build: refresh_music_library, capped

Build agent, 2026-12-14. Criteria: `docs/sprint/M61-step4-criteria.md`.

## What was built

Files:

- `tool_service/main.py`, new section "Refreshing the stations and
  playlists": `MUSIC_REFRESH_TARGETS` (pandora → radio, ytmusic and
  spotify → playlist), `MUSIC_REFRESH_WINDOW_S = 600`,
  `MUSIC_REFRESH_WAIT_S = 10.0`, `MUSIC_REFRESH_POLL_S = 0.25`,
  `MUSIC_REFRESH_READ_TIMEOUT_S = 2.0`; `_RefreshCap` (the cap's memory),
  `_refresh_window`, `_refresh_targets`, `_sync_task_id`, `_sync_args`,
  `_send_music_sync` (the only sender of `music/sync`), `_task_status`,
  `_refresh_lists`, `_list_change`, `_music_refresh`, and the route
  `POST /music/refresh` (`music_refresh`, span `music.refresh`, one
  warning line on a refusal or failure). `MA_READ_COMMANDS` gains
  `tasks/get` by exact name.
- `tool_service/corpus_check.py`: `READ_COMMANDS` gains `tasks/get`
  (`tests/test_music_reads.py` pins it equal to `MA_READ_COMMANDS`).
- `orchestrator/tools.py`: the `refresh_music_library` definition (no
  arguments); `_tool_refresh_music_library` and `refresh_text`; in
  `_HANDLERS` and `TAKES_TURN`; `Turn.refreshed` (the first call's
  outcome); `ToolResult.outcome` (the tool's own outcome word, set only by
  this tool).
- `orchestrator/agents.py`: `AGENTS["music"].tool_names` is
  `["play_music", "refresh_music_library"]`, terminal tools unchanged; the
  loop puts `ToolResult.outcome` on the `tool_complete` event (`outcome`)
  and the tool span (`kronk.tool.outcome`) when set; a narration line.
- `orchestrator/config_loader.py`: `PerToolTimeouts.refresh_music_library`
  20 s (code default; `test_config_loader` requires one field per tool).
- `tests/test_m61s4_refresh.py` (43 tests, new). Pins moved for the new
  menu entry: `tests/test_m43_music_agent.py` (music agent shape and
  pinned menu), `tests/test_m45_bench_direct.py` (round-1 menu),
  `tests/test_m62_handback.py` (`_who` and the no-escalate menu),
  `tests/test_m21_pins.py` (an M61-step4 delta, `_pre_m61s4_values`, takes
  the new tool's timeout back out, as M58's were; docstring states it).
- `docs/features/voice-music-control.md`: new section "Refreshing the
  stations and playlists", one blog hook.

The music prompt, `config/` and the live config directories are unchanged.

## Criteria

**1. Ordinary use; 2. the 47; 3. latency; 6. the replay**: the test
agent's. Dev is rebuilt at this build with `MUSIC_DRY_RUN=1`.

**4. The route** (`tests/test_m61s4_refresh.py`, MA mocked at
`ma_command`, so `ma_read`'s guard runs):

| Clause | Tests |
|---|---|
| targets from the table and `providers` | `test_the_targets_come_from_the_table_and_providers` (sync args `media_types ["playlist", "radio"]`, `providers ["ytmusic--kGmHoQDn", "pandora"]`), `test_the_table_is_pandora_radio_and_ytmusic_and_spotify_playlists`, `test_an_unavailable_provider_is_not_a_target` |
| a loaded `filesystem_local` never sent | `test_a_loaded_nas_is_never_sent` (no MA call's arguments name it or `builtin`) |
| Spotify sent when loaded | `test_spotify_is_sent_when_loaded` |
| none loaded is `no_provider` | `test_none_loaded_answers_no_provider_and_syncs_nothing` (only `providers` read; window not started) |
| a running sync skips, nothing sent | `test_a_running_sync_skips_with_nothing_sent[running/pending]`, `test_the_running_check_asks_for_each_targets_task` |
| the wait and the 10 s bound | `test_the_wait_polls_until_every_task_is_done`, `test_the_bound_answers_timeout_with_the_lists` (lists read after; warning line), `test_the_bound_is_ten_seconds_polled_every_quarter_second` |
| added and removed names | `test_added_and_removed_names_compare_folded` ("Nujabes Radio" → "nujabes radio" is not added) |
| the window | `test_the_window_refuses_inside_600_s_and_frees_after` (599 s refused, 601 s synced), `test_a_refusal_sends_nothing_to_ma` |
| `capped_busy` | `test_a_concurrent_call_answers_capped_busy` (the second call while the first waits on a task; one `music/sync`), `test_busy_is_checked_before_the_first_read` |
| dry run | `test_dry_run_sends_no_sync_and_still_applies_the_cap` (no `music/sync`, the log line, `dry_run` with the lists, the second call `capped_window`) |
| `ma_read` still refuses | `test_ma_read_still_refuses_sync_and_task_writes` (`music/sync`, `tasks/run`, `tasks/cancel`, `tasks/retry`, `tasks/remove`; `tasks/get` the only `tasks/*` read) |
| the write kept narrow (scope 2) | `test_music_sync_is_sent_from_one_function_only` (one `"music/sync"` literal in the module, inside `_send_music_sync`), `test_the_sync_function_refuses_arguments_outside_the_table` |
| failed, with cause (tenet 7) | `test_a_failure_answers_failed_with_its_cause_and_frees_the_lock[providers/sync]`, `test_a_refusal_logs_one_line_naming_the_reason` |
| the span (scope 5) | `test_the_span_carries_outcome_targets_ms_and_added_counts` |

Each was checked to fail with its job undone, by editing the code once and
running the file, then restoring it (`diff` clean after):

| Break | Tests that failed |
|---|---|
| window never refuses | 3 (window, refusal sends nothing, dry run keeps the cap) |
| busy never refuses | 2 (both busy tests) |
| `filesystem_local` added to the table | 10 (targets, NAS never sent, table, …) |
| domain check skipped (every loaded provider a target) | 9 |
| dry run ignored (sync sent) | 1 (dry run) |
| dry run does not start the window | 1 (dry run) |
| running task not skipped | 2 (running, pending) |
| once per request removed (orchestrator) | 2 (second call in one run; second call after a refusal) |

**5. The tool** (tool_service mocked at the orchestrator's httpx client):
`test_the_music_agent_has_it_and_home_and_the_coordinator_do_not` (also:
not terminal, in `TAKES_TURN`, not in `READ_ONLY_TOOLS` since it writes);
`test_the_definition_takes_no_arguments_and_states_facts`;
`test_a_refresh_then_a_play_in_one_run` (posts `refresh` then `music`; the
second round reads the result; the spoken answer is the play; the system
message byte-equal across rounds); `test_the_tool_event_carries_the_outcome`;
`test_a_second_call_in_one_run_sends_nothing`;
`test_a_second_call_after_a_refusal_says_so_and_sends_nothing`;
`test_an_exact_repeat_ends_the_run_by_the_loops_duplicate_rule_and_sends_nothing`
(see question 1); the result text: added names, "none", dry run, timeout,
each refusal's reason, the error's cause (`failed` outcome and HTTP 500),
and `test_the_result_renders_the_routes_own_answer`.

**Premise check on dev** (dev pair rebuilt from the working tree;
`docker exec kronk-tool_service-dev-1 printenv MUSIC_DRY_RUN` → `1`;
`/health` → `{"status":"ok","music_dry_run":true}`), two
`POST /music/refresh` to dev's tool_service (port 8103), 2026-12-14
21:29 UTC:

```
{"outcome": "dry_run", "targets": [{"provider": "YouTube Music", "media_type": "playlist"}, {"provider": "Pandora", "media_type": "radio"}], "sync": {"media_types": ["playlist", "radio"], "providers": ["ytmusic--kGmHoQDn", "pandora"]}, "tasks": [], "stations": {"count": 50, "added": [], "removed": []}, "playlists": {"count": 21, "added": [], "removed": []}, "ms": 36}
{"outcome": "capped_window", "minutes_since": 0.0, "frees_in_s": 600, "frees_at": "4:39 PM", "reason": "the stations and playlists were refreshed 0.0 minutes ago; one refresh per 10 minutes, next at 4:39 PM", "ms": 0}
```

Logs:

```
INFO:tool_service:music refresh: dry run, would send music/sync media_types=['playlist', 'radio'] providers=['ytmusic--kGmHoQDn', 'pandora']
WARNING:tool_service:music refresh: capped_window: the stations and playlists were refreshed 0.0 minutes ago; one refresh per 10 minutes, next at 4:39 PM
```

No `music/sync` sent. An earlier attempt went to port 8003 inside the dev
container, where nothing listens; it reached nothing. After the check the
`capped_window` reason was reworded (deviation 4) and the dev pair rebuilt
again at the committed code, which also cleared the window; no further
refresh call was made.

**7. The live sync**: the coordinator's, at promotion.

**8. Docs.** `docs/features/voice-music-control.md`, "Refreshing the
stations and playlists (work item M61-step4)": the tool, the route's five
steps, the targets and why not the NAS (and MA's cross product), the cap
(window, busy, restart, once per request, the exact-repeat rule), dry run
with the dev answer, the span and the event, latency as the criteria's
estimate, marked so until the after-bench. One blog hook. The step plan
line in `M61-criteria.md` is the coordinator's.

**9. Suite.** `./scripts/run_tests.sh`: `9804 passed, 3 skipped,
34 xfailed, 6 warnings in 235.50s`.

## Deviations

1. **`ToolResult.outcome`.** Scope 5 asks for the outcome on the existing
   tool event; the loop only knew text and the failed flag. One optional
   field, set only by this tool; the loop adds `outcome` to
   `tool_complete` and `kronk.tool.outcome` to the tool span when it is
   set. Every other tool's event is unchanged (pinned in
   `test_the_tool_event_carries_the_outcome`).
2. **The tool's timeout** is a code default (`PerToolTimeouts`, 20 s),
   not a line in `config/tuning.yaml` or the live files; the loader's
   test requires the field. The route stays inside it: each MA read's
   reply wait is 2 s, the wait 10 s.
3. **The window starts when the sync is sent, before MA answers**, so a
   send that fails (MA unreachable, or refused) still starts the
   window. The safe side for the only write; the criteria count "a call
   that sent a sync" and a timed-out send may have started one.
4. **`capped_window`'s reason** read "the stations and playlists were
   refreshed N minutes ago", false under dry run, where nothing was. It
   now reads "the last refresh was asked for N minutes ago; one refresh
   per 10 minutes, next at <time>". The premise answers above are from
   the build before this wording change; the behaviour is the same.
5. **`dry_run`'s answer carries `sync`** (the media types and instance ids
   it would have sent), beside the log line, so the test can read it.
6. **`tasks/get` "not found"** (MA's answer for a task never registered,
   e.g. a provider MA has not scheduled yet) reads as not running. Any
   other read error is `failed`.
7. **Refusals are not failures.** `capped_*`, `skipped_running` and
   `no_provider` come back as `[No refresh: <reason>.]` with the failed
   flag off; only `failed` and an HTTP error are flagged (and so get the
   friendly-style phrasing rule).

## Questions for the coordinator

1. **The exact repeat ends the run.** The tool takes no arguments, so a
   second call is almost always `{}` again, and the loop's M43 duplicate
   rule (`agents.run_stream`: same call twice in a no-answer agent ends
   the run) fires before the Turn: the run ends on `_no_answer`, which
   says `Turn.closing` if a play_music search set it (the not-found naming
   the closest) and otherwise "I didn't catch what to play." The Turn's
   "already refreshed" answer is reached only when the second call carries
   some argument. Nothing is sent either way. If refresh → refresh comes
   up in the ordinary-use asks with no search in between, the spoken
   answer is "I didn't catch what to play." rather than ruling 2.4's
   not-found; exempting this tool from the duplicate rule (so the model
   reads "already refreshed" and goes on) is a loop change I did not
   make. Left as it is, pinned by a test.
