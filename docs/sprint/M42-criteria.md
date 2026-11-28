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
