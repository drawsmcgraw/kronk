# M44 step 2 build report: the play verify without a fixed one-second wait

Build agent, 2026-11-28. Criteria: `docs/sprint/M44-step2-criteria.md`.
Build commit: `d6bfa8b` ("The play verify checks the player as soon as the
play call returns and then every quarter second").

## What changed

- `tool_service/main.py:2036-2066`, `_play_verified_inner`: the loop no
  longer opens with `await asyncio.sleep(1)`. It reads every target at
  once after `play_media` returns (or raises), checks the deadline, then
  sleeps `min(poll_s, deadline - now)` (`:2065`) and reads again. The
  clip puts the last read on the deadline for any `poll_s`, so a target
  that never starts ends at `verify.timeout_s`, not at the next multiple
  of `poll_s` past it. `poll_s` is read at use from
  `config_loader.current().music.verify.poll_s` (`:2045`), like
  `timeout_s`. The success rule (a target in `playing` with a new
  `_now_playing_key`), the resolve-miss skip, the same-item acceptance at
  the deadline and the deadline itself (`time() + timeout_s`, taken after
  the call) are unchanged. No other loop changed: the pause/resume/volume
  verify, the skip verify and the shuffle settle still
  `await asyncio.sleep(1)` (pinned by
  `test_only_the_play_verify_reads_poll_s`).
- `tool_service/config_loader.py:121-124`, `Verify.poll_s: int | float =
  Field(0.25, gt=0, le=2)`. `int | float` like `timeout_s`, so the
  rollback value reads back as `1`, not `1.0`, in the reload's change line.
- `config/music.yaml:20-28`: `poll_s: 0.25` with its comment (why, the
  production figures, the rollback). `kronk-config/*` not touched; the
  live directories lack the key and run on the built-in default.
- Docs: `docs/features/voice-music-control.md`, a "play verify's cadence"
  paragraph after the play steps (cadence, why, before-figure, read cost
  33 vs 8 for a target that never starts, rollback, the loops left for
  later); `docs/features/music-measurement.md`, the `verify_lag` row
  (before-figure and what it should read now). The after-figure is the
  coordinator's at promotion.

## Tests

`tests/test_m44_play_verify.py`, 17 tests. The loop runs on a fresh event
loop whose `time()` reads a fake clock; the patched `asyncio.sleep`
advances it. `_get_state` and `ha_call_service` are stubs; no sockets.

| Criteria scope 3 | Test |
|---|---|
| already playing the new item when the call returns: no sleep before the check | `test_a_player_already_playing_the_new_item_is_seen_with_no_sleep` (sleeps `[]`, one read at t 0) |
| starts 0.6 s after the call: seen between 0.5 and 0.75 s, not at 1 s | `test_a_player_that_starts_0_6_s_after_the_call_is_seen_at_0_75_not_1` (reads at 0, 0.25, 0.5, 0.75; seen at 0.75) |
| never changes: ends at `timeout_s` with the existing failure | `test_a_player_that_never_changes_ends_at_timeout_s_with_no_start` ((None, None) at t 8; `_no_start_sentence` still says "within 8s"); `test_the_last_read_lands_on_the_deadline_whatever_poll_s_is` (poll 2, timeout 3: reads at 0, 2, 3) |
| same item: still ends at the deadline | `test_the_same_item_is_still_accepted_at_the_deadline` (t 8, `seen == {"same_item": True}`) |
| resolve miss: no state read | `test_a_resolve_miss_makes_no_state_read` (no read after the call, no sleep) |
| reads per second at most 1 / `poll_s` per target | `test_state_reads_per_target_stay_at_most_one_per_poll_s` (two targets, 33 reads each, gaps at least 0.25 s, at most 4 in any one-second window) |

Also: a failed call that plays anyway is still seen
(`test_a_failed_call_that_plays_anyway_is_still_seen`); the rollback
value gives one read a second after the immediate one
(`test_the_rollback_value_restores_a_read_a_second`).

Criterion 2: `test_shipped_poll_s_equals_the_builtin_default` (shipped
file, `Verify()` and `defaults()` all 0.25; the older
`test_shipped_music_yaml_loads_and_equals_the_builtin_defaults` still
compares the whole model); `test_a_file_without_the_key_runs_on_the_default`;
`test_a_bad_poll_s_is_refused_with_file_and_line` (0, -0.25, 2.5 and the
string `'0.25'`, each `("music.yaml", 4, "verify.poll_s: ...")`);
`test_the_rollback_value_loads_and_reload_names_the_change`
(`music.yaml:verify.poll_s: 0.25 -> 1`).

One existing test changed: `tests/test_error_surfacing.py`
`test_music_other_failure_still_polls` asserted the verify slept at least
once with `timeout_s: 0`. With the read at once, a zero deadline reads
once and returns without sleeping, so the test now counts state reads
after the failed call instead of sleeps. Same intent (a non-resolve
failure still polls).

Suite: `./scripts/run_tests.sh -q -x`: `8918 passed, 3 skipped, 62
xfailed, 6 warnings in 231.73s (0:03:51)`.

## Dev check

`docker compose --profile dev up -d --build tool_service-dev
orchestrator-dev`: `kronk-tool_service-dev-1` recreated, `Up 11 seconds
(healthy)`; orchestrator-dev unchanged and left running (healthy).
`http://localhost/dev/api/settings`, `music.yaml` row: `verify.poll_s`,
value 0.25, source "code default", bounds `{"gt": 0, "le": 2}`;
`config_errors` empty. The one warning is pre-existing and not this
step's (orchestrator, `config/prompts/music.md` missing in the dev live
directory, built-in prompt in effect). No music request sent; criterion
3's dry-run plays are the test agent's.

## Unsettled

- Criteria scope 3 says the 0.6 s start is seen "at the third check (0.5
  to 0.75 s)". Counting the read at once as the first, it is the fourth
  read (0, 0.25, 0.5, 0.75), the third after a sleep. The test asserts the
  time (0.75, inside the stated window, not 1 s) and the reads; the
  count in the criteria reads one off under that counting.
- `verify.poll_s` has no row in `tests/fixtures/m21` pins
  (`test_m21_pins.effective_values` pins `timeout_s` only). Not added:
  the new tests and the loader-defaults test cover it, and a pin change
  would touch the M21 fixtures. The coordinator's call if it wants one.
