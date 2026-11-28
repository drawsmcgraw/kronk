# M42 pass criteria: music latency and accuracy measured per stage

Source: `docs/plans/MUSIC_ONE_PATH_PLAN.md` (agreed 2026-11-28), item M42.
Drew, 2026-11-28: "i accept the time penalty but we need lots of
measurement so we can find bottlenecks so we can work on making it
faster", and "let's be sure to measure along the way like we've already
decided. a sort of 'go in with eyes open' situation". Drew trusts the
coordinator to write the criteria (2026-11-28, no OK needed); "Test only
what is relevant".

Handoff line: every spoken music request gets one per-stage record, from
end of speech to the player playing, on both the blueprint and the Kronk
path, with a report, a Grafana panel, a played-against-asked check and a
dev bench, so M43 and M44 are measured against a baseline.

Plan doc: this file. Tier 2 (telemetry, a report, a panel; no request's
behaviour changes). Large by WORKFLOW.md step 3 (it touches the agent
loop's LLM call recording and the voice tracer's join), so a design
review before the build; one test agent; one fix round by default.

## What the investigation found (coordinator, 2026-11-28)

Checked against the running system: production `kronk` containers on tag
item-M37 (voice_tracer, orchestrator, tool_service), Tempo up with 2160 h
retention, the dev pair from the working tree, `llama-gemma4-e4b` shared
by both orchestrators.

- **Gap 1 holds.** Voice-run record since 2026-11-17, production:
  `kronk` 36 runs, 36 joined; `blueprint_then_kronk` 28 runs, 0 joined
  (`kronk_join_matches` 0); `blueprint` 15; `ha_local` 25. Cause: the
  blueprint hands off with `conversation.process` (agent id and text
  only), so the Kronk root carries no `kronk.origin.device_id`, and
  `voice_tracer/main.py` `find_kronk_traces` searches by that device id.
  The Kronk trace is in Tempo: for the Modern Times hand-off (voice run
  `1fa5b163…`, 07:25:41) one production `/voice/api/chat` root,
  `4191b3a4…`, started 4.8 s into the 11.1 s run, inside the intent
  stage, with no `kronk.origin.*` attribute.
- **Gap 2 holds, half of it is already recorded.** Nothing records end
  of speech to `playing`. Both verifiers already wait for it: the
  blueprint's `wait_template` is event-driven and is a `bp.wait` span
  (with `bp.wait_completed`); Kronk's `music.play_verified`
  (`tool_service/main.py`, the verify loop) sleeps 1 s before each poll,
  so its end is up to 1 s after the player started, and never under
  1 s. The plan's baseline "verify 1,055 ms" is mostly that sleep (an
  M44 lead, not M42's). The voice tracer already subscribes to HA
  `state_changed` (`voice_tracer/main.py`), so it can see the target
  player turn `playing` with no new access. `music.play_verified` does
  not name the entity it verified; `blueprint.run` carries `bp.target`.
- **Gap 3 holds.** The LLM span carries input, output and cached tokens
  (`kronk.cached_tokens`); `kronk.ttft_ms` is set only on streamed
  calls (the baseline trace has none). llama.cpp returns its own
  `timings` on every completion (`prompt_n`, `prompt_ms`, `cache_n`,
  `predicted_n`, `predicted_ms`, draft counts; read directly from
  127.0.0.1:11438, 2026-11-28). The orchestrator calls it through
  LiteLLM v1.88.1; whether `timings` survives LiteLLM is not known.
- **Gap 4 holds.** Nothing compares what played with what was asked.
  The voice run holds the heard text; the player's `media_title`,
  `media_artist`, `media_album_name` are in its HA state.
- **A trap kept out of scope.** `kronk-voice-runs-export.timer` runs
  `scripts/voice_runs_export.py` from the working tree every 60 s
  against the kept-for-good voice-run record. A commit to that file is
  live on production within a minute (leftover #28 is the same trap for
  `work_export.py`). M42 does not touch that script or that database.
- HA's recorder has no `recorder:` block, so it keeps 10 days; M42 does
  not read HA history.

## Plumbing (coordinator's decisions, open to the review)

1. **The join for hand-offs.** One rule in `voice_tracer/convert.py`,
   used live by the tracer and by the report for runs recorded before
   the change: for a voice run the tracer marks `blueprint_then_kronk`,
   the Kronk pipeline roots of the same service (production or dev)
   with `kronk.transport` `voice` and no `kronk.origin.device_id` that
   started inside the joined blueprint run's span (with the tracer's
   existing slack). More than one match is kept and flagged ambiguous as
   today. The device-id join for direct Kronk runs is unchanged.
2. **Speech end to `playing`.** End of speech is the end of the
   `voice.stt.listen` span. Live: the tracer keeps the last few minutes
   of `media_player` transitions to `playing` from its `state_changed`
   subscription and, once a music run's target is known, records the
   first one on that target after the play call started. The target is
   `bp.target` on the blueprint path and, on the Kronk path, the entity
   `music.play_verified` returns, which the tool service adds to that
   span (a span attribute, nothing else). For runs recorded before the
   change, the report derives it from the verifier's end (`bp.wait`,
   `music.play_verified`) and says so: the source is a field on every
   figure (`player_state` or `verifier`).
3. **Played against asked.** Computed where both are known: live in the
   tracer (heard text against the target's `media_title`,
   `media_album_name`, `media_artist` at that first `playing`), and in
   the bench (the sentence against the item the dry-run reply says it
   would play). Verdicts: `title_or_album` (every word of the played
   title or album, normalized, is in the heard text), `artist_only`,
   `none` (a suspected wrong success), `radio` or another named
   verdict where MA exposes no comparable name (the build reports what
   MA's player shows for a Pandora station), `no_text`, `no_state`.
   Normalizing strips case, punctuation, a leading track number and a
   file extension. One function, unit-tested on the two real cases:
   "Play the song Spirit on the Water by Bob Dylan." against "12 Door of
   Holy Spirits.mp3" is `none`; "Play the album Modern Times by Bob
   Dylan." against a track of the album Modern Times by Bob Dylan is
   `title_or_album`. For runs recorded before the change, the report
   counts corrected runs (`voice.corrected_by`) among music runs as the
   proxy and labels it so.
4. **LLM timings.** Each `llm.*` span carries llama.cpp's own figures
   for that call: prompt tokens evaluated, prompt ms, cached tokens,
   decode tokens, decode ms, draft accepted. The source is llama.cpp's
   `timings`; if LiteLLM drops them, the build finds a way that keeps
   llama.cpp as the source and says which, and does not estimate.
5. **The record.** Spans in Tempo are the record (90 days); the per-run
   stage record is what `scripts/music_stages.py` builds from them. The
   script reads Tempo only, writes only the output file it is given, and
   imports the join and verdict functions from `voice_tracer/` rather
   than copying them. Stages per run, in time order, each with start
   offset from end of speech and duration: listen, transcribe, HA intent
   before the hand-off (intent start to the Kronk root's start), lock
   wait, routing, each LLM round (with the timings of plumbing 4), each
   tool, MA searches (`ma.command`), the play call, verify, end of
   speech to `playing`, the verdict. Rows per path: `blueprint`,
   `blueprint_then_kronk`, `kronk`. Summary: count, p50, p90 per stage
   and path, any date range, production or dev.
6. **The panel.** Added to the music dashboard through
   `telemetry/grafana/build_dashboards.py` and its regenerated JSON, as
   the other panels are: end of speech to `playing` p50/p90 by path,
   LLM prompt ms and decode ms p50/p90, and the verdict counts.
7. **The dev bench.** A mode of `scripts/music_stages.py`. It sends each
   corpus row whose `expect.tool` is `play_music` (103 rows today, both
   tiers: after M43 every play goes to Kronk) to the dev Kronk's
   `/dev/voice/api/chat`, as the text the blueprint hand-off would send
   for the row's origin, one row at a time, then reads the dev traces and
   writes the same per-run rows. It uses `voice_replay.py`'s dry-run gate
   (import, not a copy), refuses without `MUSIC_DRY_RUN=1` on the dev
   tool service, and refuses when anything plays or a production voice
   run started in the last five minutes (the two orchestrators share one
   llama.cpp server). It clears no history and is not
   `pipeline_bench.sh`.

## Criteria

1. **Join.** Over production voice runs since 2026-11-17, the report's
   join (plumbing 1) gives exactly one Kronk trace for at least 27 of
   the 28 `blueprint_then_kronk` runs, and each joined trace's
   `kronk.input` holds the run's heard sentence; a run left unjoined or
   ambiguous is named with why. The 36 direct Kronk runs keep their
   trace. Unit tests cover a hand-off, two concurrent hand-offs
   (ambiguous) and a direct run with a device id.
2. **LLM timings.** One home request on dev through `/dev/api/chat` and
   one through `/dev/voice/api/chat`: each LLM span carries the figures
   of plumbing 4, and prompt plus cached tokens equal the span's input
   tokens.
3. **Speech end to `playing`.** The report gives the figure, with its
   source, for every production music run since 2026-11-17 that
   reached `playing` on either path (verifier source), and the Modern
   Times hand-off reads within 1 s of its trace (Kronk root end minus
   listen end, about 6.5 s). Live player-state source: unit tests with
   recorded `state_changed` events for both paths (the target turns
   `playing`; another player turning `playing` is ignored; the target
   never playing gives no figure). Checked live at promotion (criterion
   9).
4. **Played against asked.** The function's unit cases of plumbing 3
   pass, plus a radio case from what MA's player shows for a station
   (the build reports it, read-only). The bench rows carry a verdict.
5. **Report.** `scripts/music_stages.py` run once over production
   2026-11-17 to the test day: per-path counts that match the voice-run
   record's tier counts for music runs, p50/p90 per stage, the verdict
   or its proxy. The Modern Times run's row matches the plan's baseline
   table (LLM round 1 4,533 ms; `music.resolve` 591 ms; verify
   1,055 ms; within 1 ms). The output is committed as
   `docs/bench/music_stages_<date>_prod-baseline.json` with a short
   markdown summary beside it. Read-only: Tempo only.
6. **Panel.** The music dashboard JSON regenerated from
   `build_dashboards.py`; each new panel's query returns data from
   Tempo for the last 7 days (checked through Tempo's or Grafana's
   query API; a browser look is Drew's).
7. **Dev bench.** One run over the 103 play_music rows on dev, under
   the gates of plumbing 7, committed as
   `docs/bench/music_stages_<date>_dev-baseline.json` and summary.
   Wall clock: about 103 rows at 6 to 8 s, 11 to 14 minutes, the test
   agent's. Every row has its stages and a verdict, or a named reason
   why not.
8. **No behaviour change.** Routing, prompts, tool results, the spoken
   reply, the blueprint and the voice-run record are untouched; the
   diff touches no file under `ha/`, `config/`, `orchestrator/routing.py`,
   `scripts/voice_runs_export.py`. The suite passes (last lines quoted).
9. **At promotion (coordinator).** Deploy by tag (voice_tracer,
   orchestrator, tool_service); both shims answer; one production home
   request's LLM span carries the timings; the first real music request
   after the deploy (or one spoken by Drew) carries the join,
   end of speech to `playing` with source `player_state`, and a
   verdict; the report once over production for that day.
10. **Docs.** `docs/features/music-measurement.md` (what is recorded,
    the stages, the verdicts, how to run the report and the bench, the
    sources' limits, "Blog hooks"); `docs/features/telemetry.md` points
    to it. The coordinator updates the plan's status header and ROADMAP
    at promotion.

## Out of scope

- Any change to what a request does: no routing, prompt, tool, verify,
  blueprint or MA change. The verify loop's 1 s sleep is M44's.
- `scripts/voice_runs_export.py` and the voice-run record (plumbing,
  "A trap kept out of scope").
- Reading HA history; any HA or MA restart (none is needed).
- The M11 parser (stays in shadow, no new work).
- Text-only (chat page) music requests: the record is for voice runs
  and the bench.

## Costs named

- Design review: one agent, reading only; no measurements beyond what
  decides the design (WORKFLOW.md "Measure once", point 4).
- Test: the report over production (minutes of Tempo queries) and the
  dev bench (11 to 14 minutes on the shared llama.cpp server, quiet
  house only).
- Promotion: one sample on production; the live music criterion waits
  for the house's next play or Drew's spoken one.

## Rulings

- 2026-11-28, coordinator, on the design review (`M42-review.md`: build
  with these changes). All nine taken; where the text above differs,
  this holds.
  - **Tier 3** (review 1). The LLM timings need a change to the agent
    loop's LLM request: `orchestrator/llm.py` stops sending
    `stream_options.include_usage`, so llama.cpp puts `timings` on the
    finish chunk, which LiteLLM v1.88.1 keeps (it drops them from the
    choices-empty usage chunk). That touches the agent loop, so M42 is
    tier 3: after a fix round, a fresh narrow test. The build's first
    job is a probe on dev, one request each way, confirming on the wire
    that `timings` is dropped today and kept without `include_usage`;
    if the probe disagrees with the review, the build stops and reports.
    Token counts on the span, `metrics.record` and the `agent_round`
    event come from `timings` (`prompt_n + cache_n` input, `cache_n`
    cached, `predicted_n` output), which are the same llama.cpp
    counters `usage` reports. Every reader of the old usage dict keeps
    working (the build lists them). A call whose stream carries no
    `timings` records the counts as unknown and flags the span
    (`kronk.timings_missing`); nothing is estimated or filled. Both
    models behind LiteLLM are llama.cpp (gemma, Talkie); one Talkie
    request on dev shows its span carries `timings` too.
  - **Join** (review 2): every hand-off searches production
    `kronk-orchestrator`, dev runs included (the blueprint always hands
    to production Kronk). Window: the blueprint span with the 50 ms
    jitter `join_blueprint` allows, no 5 s slack. Search `pipeline.*`
    spans, not the root. The rule is a pure function in `convert.py`
    over candidates and a window; each caller does its own Tempo search.
    The record shows `kronk_join_matches` NULL for 19 of the 28 and 0
    for 9 (the investigation said 0 for all); it does not change the
    build.
  - **"Playing"** (review 3, 4) is the blueprint's wait rule
    (`playing`, and the state, content id or title changed against the
    snapshot before the play call), computed from each event's old and
    new state. Blueprint path: `bp.wait` end when `bp.wait_completed`
    is true, source `bp_wait`; no buffer. Kronk path, hand-offs
    included: Kronk's target (the entity `music.play_verified` names,
    a new span attribute) after Kronk's `play_media` call. The tracer
    keeps qualifying `media_player` events 15 minutes, computes the
    figure in `_finish_voice`, always records the verifier figure from
    the joined trace it already fetches, and adds the `player_state`
    figure when its buffer covers the play call. The tool service marks
    a same-item verify on the span (`music.outcome` `same_item`), which
    then gives no verifier figure. "Reached playing" is as review
    plumbing 2 states; a run with no `music.play_verified` gets no
    figure, with its reason.
  - **Verdicts** (review 5) are chosen by the request's media type:
    track and album by title or album words; artist by artist words
    (`artist_only` is the match there); `genre`, `playlist` and `radio`
    named verdicts, with what MA's player shows reported. The summary
    counts suspected wrong successes (`none`) on track and album
    requests only. When the qualifying event's title is empty, the
    first update on that target within a few seconds is used, else
    `no_state`. The transcript is passed to the verdict in memory, not
    put on a span.
  - **Music run** (review 6): a voice run in tier `blueprint` or
    `blueprint_then_kronk`, or a `kronk` run whose joined trace has
    `tool.play_music` (15 / 28 / 4 today). MA searches are the
    `ma.command` spans under `music.resolve`, `music.pandora_station` or
    `music.genre_plan`; the M11 shadow's after the reply are not
    counted. On album and radio hand-offs, HA intent before the
    hand-off is split into the blueprint's own attempt and the rest.
    `lock.wait` is reported inside its LLM round. The report searches
    Tempo per run window. A Kronk root's end is never a stage end
    (criterion 3's Modern Times cross-check excepted).
  - **Panels** (review 7) filter to production services. Criterion 6
    checks the LLM timings panel at test time (dev spans allowed for
    that check only); the end of speech to `playing` and verdict panels
    are checked at promotion, criterion 9.
  - **Bench** (review 8): text is the row's text plus " in the
    <origin.area>" when the area is set and the sentence names no player
    or room, else the bare text; the bench file says it is a stand-in.
    It imports `voice_replay.py`'s `history_target`, `require_dry_run`,
    `player_snapshot` and `kronk_evidence`. Its verdict reads new
    `music.dry_run` span attributes (resolved name, artist, type,
    station), not the reply sentence. Its stages: routing, lock wait,
    LLM rounds, tools, MA searches. Gate before every row: no
    `assist_satellite` other than idle (HA state API, read-only), no
    production `kronk-orchestrator` `pipeline.*` span in the last 5
    minutes, nothing playing. A row that overlapped a production span
    afterwards is flagged, not retried. Rows tagged `needs-context` or
    `url`, and rows with `history`, are skipped with the reason.
  - **Criterion 1** (review 9): "holds" is the normalized heard text
    contained in `kronk.input`; the three hand-offs before text
    recording began are checked by `kronk.input_chars >= heard_chars`
    and named.
  - **Criterion 2** becomes: one home request on each dev shim and one
    Talkie request on dev; every LLM span carries `prompt_n`,
    `prompt_ms`, `cache_n`, `predicted_n`, `predicted_ms` and the draft
    counts; the span's token counts equal those figures; the reply and
    the tool calls are what they were before the change (the same
    request on dev before and after the build, one each).
  - **Criterion 8**: `orchestrator/llm.py` may change for the
    `include_usage` line and reading `timings`, nothing else in the
    request. The voice corpus layer one passes unchanged (it is in the
    suite). The tool service gets span attributes only.
- 2026-11-28, coordinator, on the test (`M42-e2e.md`: fails criterion 6
  on B1). One fix round:
  - **B1** (blocker: every look at the panel): `llama.prompt_ms` and
    `llama.predicted_ms` are written to the span as integer ms
    (rounded; llama.cpp stays the source), so Tempo 3.1.1's
    `quantile_over_time` returns series. The existing float
    `kronk.tokens_per_sec` panel has the same fault; it is fixed the
    same way (an integer, or the panel moved to an aggregate that works
    on floats), since it is the same one-line cause on the same
    dashboard.
  - **S1**: the same-item suspicion compares verify end with the
    `play_media` call's end, not the span's length.
  - **S2, N1**: the Kronk path gets a `verify_lag` stage (verify end
    minus the call's end); the summary says `verify` contains
    `play_call`, and that the blueprint's `verify` is 0 ms because
    `play_media` returns after the player changed.
  - **S3**: LLM rounds are labelled by agent (the `agent.*` parent):
    `llm_<agent>_round_<n>`, so a coordinator call and the home agent's
    call are separate stages.
  - **N2**: `no_wait` is split so a blueprint run that never ran its
    wait because the automation was already running (`failed_single`)
    says so; the doc lists every reason the report emits.
  - **N5**: the summary prints the suspected wrong successes on track
    and album requests.
  - **N3**: the doc's Limits section names the misspelled transcript
    case (a right pick read as `none`).
  - The production baseline is regenerated with the fixed script over
    the same range (a read-only report, not a new measurement). The dev
    bench is not rerun: if its saved rows can be relabelled for S3
    without new requests, the summary is regenerated; otherwise the
    file says it predates the fix.
  - **S4** is a leftover, not a fix: half the bench rows lose their
    tool side while `satellite1` is offline. M43's before-bench runs
    under the same conditions as its after-bench and settles the room
    for rows with no area then.
  - N4 (null `ttft_ms` on `/api/metrics`, before and after) and N6 (a
    second voice-shim client in a blueprint window) need no work.
  - Tier 3: a fresh narrow test of the fix's diff after it.
