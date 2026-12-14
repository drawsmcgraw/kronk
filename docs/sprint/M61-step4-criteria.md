# M61-step4 pass criteria: the music agent can refresh Music Assistant's stations and playlists, capped

Source: `docs/sprint/M61-criteria.md` (Drew, 2026-12-14: "We should add
the list of stations (and the ability to refresh the metadata in music
assistant)"; scope B2, rulings 1.7, 2.4 and 6, step plan 4) and decision
#212 (Drew, 2026-12-14: "(a) promote as is; rows 14 and 42 stay a known
limit"), which promoted step 3 and put this step next.

Handoff line: the music agent can refresh Music Assistant's Pandora
stations and YouTube Music playlists once per request and once per ten
minutes, and sees what the refresh added.

**Tier 3**: the agent loop and the music path, and the only Kronk tool
that writes to Music Assistant's library. The design review is M61's
(`M61-review.md`, ruled in `M61-criteria.md` rulings 1.7 and 6); this step
is its step plan item 4 and needs no second review.

## What was checked (coordinator, 2026-12-14)

- **Production and dev run `item-M61-step3`**; HEAD a315f6c, which differs
  from the tag by docs only. Live `max_rounds.music` is 4 on both
  (ruling 1.7: refresh, play, pick, refusal). The music agent has one
  tool, `play_music` (`orchestrator/agents.py` `AGENTS["music"]`), and
  gets the step-3 facts each run (`GET /music/facts`; stations and
  playlists in the system text).
- **MA's sync** (2.11.0b11, `controllers/music/controller.py`
  `start_sync`, read in `music-assistant-server`): `music/sync` takes
  `media_types` and `providers` (**instance ids**, not domains), needs
  `Scope.LIBRARY_MANAGE`, skips a provider whose `library_sync_<type>s`
  config is off, and answers the started `BackgroundTask`s. A sync task's
  id is deterministic: `music_sync_<instance_id>_<media_type>`.
  `active_sync_tasks` is any `music_sync` task PENDING or RUNNING.
  `tasks/get` and `tasks/list` read task status (`Scope.SYSTEM_READ`).
- **Kronk's token can do both.** It is MA user `drew`, role admin
  (step 3), and MA's admin role is `Scope.ALL`
  (`webserver/helpers/auth_middleware.py`). `tasks/list` answered on dev
  with Kronk's token (one read, 2026-12-14 21:25 UTC, nothing written).
- **MA already syncs these on its own schedule**, every 12 hours (the
  task list, same read): `music_sync_pandora_radio` last ran 20:38:52 UTC
  and took 0.11 s; `music_sync_ytmusic--kGmHoQDn_playlist` 20:56:29,
  0.38 s. Also scheduled: builtin (3 h), `filesystem_local--C7G2mf6f`
  (12 h, the NAS). So a refresh runs a job MA already runs twice a day,
  sooner; what it adds is a station or playlist made in the last 12 hours.
- **Loaded music providers** (`providers`, same read): `builtin`,
  `filesystem_local--C7G2mf6f`, `ambient_sounds`, `pandora`,
  `ytmusic--kGmHoQDn`, all available. No Spotify provider is configured.

## Scope

1. **A tool_service route, `POST /music/refresh`.** No body. In order:
   1. The cap (below). A refused call answers at once with the reason.
   2. Resolve the targets from `providers`: each loaded, available
      provider whose **domain** is `pandora` (media type `radio`) or
      `ytmusic` or `spotify` (media type `playlist`), by its instance id.
      The domain-to-type table is a constant; `filesystem_local` and every
      other domain are never sent (ruling 6: it rescans the whole NAS).
      None loaded: answers `outcome: no_provider` and syncs nothing.
   3. If any target's sync task (`music_sync_<instance_id>_<type>`, by
      `tasks/get`) is PENDING or RUNNING, answer `outcome: skipped_running`
      and send nothing (ruling 6: skipped while a sync runs).
   4. Read the station and playlist lists (step 3's `_facts_stations`,
      `_facts_playlists`), then `music/sync` once with all targets' media
      types and instance ids, then poll `tasks/get` for each returned task
      every 0.25 s until none is PENDING or RUNNING, bounded at **10 s**
      (ruling 6). Then read both lists again.
   5. Answer: `outcome` (`synced`, or `timeout` when the bound ran out:
      the lists are read anyway and say what MA had by then), the targets
      (provider name and type), each task's final status, `ms`, and for
      stations and playlists: count after, names added, names removed
      (folded-name compare, as the facts sort).
   
   **Under `MUSIC_DRY_RUN=1`** the route makes every read in steps 2 to 4
   but sends no `music/sync`: it logs the sync it would have sent
   (instance ids and types) and answers `outcome: dry_run` with the
   lists as read. The cap applies in dry run too, so tests on dev see it.

2. **The write, kept narrow.** `music/sync` is sent only through one
   function that builds its arguments from the constant table and the
   `providers` read; `ma_read` and `MA_READ_COMMANDS` stay reads.
   `tasks/get` (and `tasks/list` if the build uses it) join
   `MA_READ_COMMANDS` by exact name; `tasks/run`, `tasks/cancel` and every
   other `tasks/*` write stay out.
3. **The cap** (ruling 6), in tool_service's memory, one per instance:
   - **once per 10 minutes**: a call within 600 s of the last call that
     sent a sync (or, in dry run, would have) answers `outcome:
     capped_window` with the minutes since and the time it frees;
   - one sync at a time: a second call while one is in its wait answers
     `capped_busy`;
   - a tool_service restart clears the window (stated; a restart is rare
     and MA's own 12-hour schedule bounds the cost).
   **Once per request** is the orchestrator's (the run's `tools.Turn`): a
   second `refresh_music_library` call in one run answers that the lists
   were refreshed in this request, and sends nothing to tool_service.
4. **The tool, `refresh_music_library`**, the music agent's only: no
   arguments; non-terminal (the run goes on after it). Its description
   states what it does and when it helps, as facts: it asks Music
   Assistant to re-read the Pandora stations and YouTube Music playlists
   the house's accounts have, which Music Assistant otherwise does every
   12 hours, so a station or playlist made since may be on neither list;
   it does not search and plays nothing. The tool result is one short
   text block: what was refreshed and how long it took, the names added
   (or "none"), the counts; or the refusal's reason; or `error:` with the
   most specific cause (tenet 7). The system text is not rewritten mid-run
   (the cached prefix stays); the added names reach the model in the tool
   result. Home and the coordinator do not get the tool. The music prompt
   is unchanged.
5. **Telemetry.** A `music.refresh` span (tool_service) with `outcome`,
   targets, `ms`, `stations_added`, `playlists_added` (counts); the
   orchestrator's tool call carries the outcome on the existing tool
   event. A refused or failed refresh logs one line naming the reason.

## Latency (tenet 12)

Only a run that calls the tool pays: one more music-agent round (about
+1.6 s p50, `llm_music_round_2`) plus the sync (0.1 to 0.4 s measured by
MA above) and two list reads (about 20 ms). Every music run's tool block
grows by the one definition, cached after the first request.

## Out of scope

Searching providers for a station the account lacks (MA's
`offer_new_stations` path is the blueprint's and step 2's); syncing
artists, albums or tracks; any MA config change (the sync schedule stays
MA's); home's prompt (#204); the known limit of rows 14 and 42 (#212).

## Pass criteria

1. **Ordinary use, dev, dry run** (test agent; through `/voice/api/chat`
   with a heard room): three asks for stations on neither list (one is
   leftover #177's "play Hipster Holiday Radio on Pandora."): the music
   agent calls `refresh_music_library` at most once each, and the answer
   is an honest not-found naming the closest (ruling 2.4) or a play of a
   candidate it was offered, never a claim of a station that did not
   play. Three exact owned-station asks ("play Nujabes Radio" and two
   others from the station list): no refresh call. One two-turn chat on
   `/api/chat` (an ask on neither list, then "try again"): the second
   turn, inside ten minutes, gets the window's refusal and still answers.
2. **The 47, no worse** (test agent): the bench on dev, dry run, one try
   per row, tag `m61s4-post`; before is step 3's after-bench
   (`docs/bench/music_stages_2026-12-14_m61s3-post.*`). W/X accepted at
   least 5 of 11 (step 3: 6), R/N not accepted at most 6 of 36 (step 3:
   5), wrong plays reported as success at most 2 (step 3: 2); one row of
   sampling slack on the first two, none on the third. The rows that
   called the tool are listed with their outcome. About 5 minutes.
3. **Latency**: rows exact in both benches, p50 within +0.2 s of step
   3's after-bench (the added tool definition only); the round-1 prompt
   tokens before and after stated.
4. **The route** (unit tests, MA mocked): the targets come from the
   constant table and `providers` (a loaded `filesystem_local` is never
   sent; Spotify is sent when loaded; none loaded answers
   `no_provider`); a running sync task skips with nothing sent; the 10 s
   bound answers `timeout` with the lists; added and removed names are
   right; the window refuses inside 600 s and frees after; a concurrent
   call answers `capped_busy`; dry run sends no `music/sync` and still
   applies the cap; `ma_read` still refuses `music/sync` and `tasks/run`.
5. **The tool** (unit tests, tool_service mocked): the music agent has it
   and home and the coordinator do not; a second call in one run sends
   nothing; the result text carries the added names, the refusal reason,
   or the error's cause; the run goes on after it (non-terminal) and a
   play in the same run still works.
6. **Voice**: layer one of the voice corpus in the suite; a live dev
   replay of the music rows (`scripts/voice_replay.py --tag music`) after
   (the test); before is step 3's (`voice_replay_2026-12-14_195618_m61s3-post.json`):
   every row that passes before passes after, or the difference is named
   and graded. About 2 minutes. The spoken "Okay Nabu" test is Drew's at
   promotion.
7. **The live sync, once, at promotion** (coordinator; M61 criterion 3):
   one `POST /music/refresh` on production tool_service, its outcome,
   time and effect on the station and playlist lists recorded in the
   promotion's checks, and MA's task list read after to show the tasks
   finished.
8. **Docs**: `docs/features/voice-music-control.md` states the tool, the
   route, the targets and why not the NAS, the cap, dry-run behaviour,
   the span, and the measured latency; `M61-criteria.md`'s step plan
   marks step 4 done at promotion (coordinator).
9. **Suite**: `./scripts/run_tests.sh` passes.

## Plumbing decided by the coordinator

- Names: route `POST /music/refresh`; tool `refresh_music_library`; span
  `music.refresh`; outcomes `synced`, `timeout`, `dry_run`,
  `skipped_running`, `capped_window`, `capped_busy`, `no_provider`,
  `failed`.
- The cap lives in tool_service memory (single-operator scale, tenet 4);
  no table, no file.
- The window counts from a call that sent (or in dry run would have
  sent) a sync, not from refusals or skips.
- No live config change: `max_rounds.music` is already 4.
- No before-bench or before-replay: step 3's after-runs are at the same
  code as the tag (`item-M61-step3`). The after-bench and after-replay are
  the test agent's.

## Testing never plays anything, and never syncs

Every music request on dev runs with `MUSIC_DRY_RUN=1`, so the dev route
sends no `music/sync`. No agent sends `music/sync`, `tasks/run` or any
other write to Music Assistant, on dev or production, by any path; unit
tests mock MA. No agent sends a play, pause or volume command to a
player. The one real sync is the coordinator's, at promotion (criterion
7).

## Rulings on the build (coordinator, 2026-12-14)

`M61-step4-build.md` (09ed37b). Suite at the build: `9804 passed, 3
skipped, 34 xfailed`.

- **Deviations 1 to 7: accepted.** `ToolResult.outcome` is optional and
  set by this tool only; the 20 s code-default timeout bounds a route
  whose own waits are 2 s per read and 10 s for the sync; the window
  starting at the send is the safe side of the only write.
- **Question 1 (refresh, then the same empty call again, ends the run on
  M43's duplicate rule with "I didn't catch what to play."): no loop
  change before the test.** Nothing is sent either way. The test's
  ordinary-use asks (criterion 1) count how often the model repeats the
  call; a repeat in ordinary use is a finding that happens (WORKFLOW.md,
  "What a test is for"), and the fix round would exempt the no-argument
  tool from the duplicate rule. Absent from the asks, it is a leftover.

## Rulings on the test (coordinator, 2026-12-14)

`M61-step4-e2e.md` (b21d414): ITEM FAILS on criterion 1's window clause.
No blocker. Criteria 2 to 6 and 8 pass: the 47 at W/X 7 of 11, R/N not
accepted 3 of 36, wrong played as success 1; exact rows +0.08 s p50.

- **F1 (the music agent never calls the tool, 0 in 86 dev requests, "refresh
  my Pandora stations and then play …" included): graded fail, and a
  design gap, not sampling.** The music prompt says "Answer by calling
  play_music", so round 1 is always a search; pick 0 is terminal
  (`music_pick_none`), so no round follows in which a refresh could come.
  Ruling 2.4 ("refresh once, then the not-found naming the closest")
  cannot happen through the model as built. The fix decides who triggers
  a refresh, which moves the item's shape (Drew's order gave the agent
  the ability); decision #214 to Drew. No fix round until he answers.
- **F2**: open until a fix makes the tool run.
- **F3** (the doc's latency is the estimate): corrected with whatever
  the fix round measures, or by the coordinator at promotion.
- **F4** (an off-list playlist plays a YouTube Music look-alike, named):
  pre-existing, same family as #211. Noted.
- **F5**: sampling inside the bars. Noted.
