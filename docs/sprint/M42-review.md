# M42 design review

Reviewer: design review agent, 2026-11-28. Read-only: Tempo
(`localhost:3200`), the voice-run record (`mode=ro`), the source of the
deployed LiteLLM image (one in-process check, no network), the llama.cpp
source tree on disk. No request was sent to the dev pair, to LiteLLM or to
llama.cpp: a dev-pair request cannot show the raw stream (the orchestrator
drops unknown chunk fields, `orchestrator/llm.py:107-115`), so it could not
settle the timings question.

## Verdict

**Build with these changes.** The join rule (plumbing 1) holds on the
real data: 28 of 28. Plumbing 4 cannot work as written, because LiteLLM
drops llama.cpp's `timings` on the path the orchestrator uses today. The
fix is small, but it changes the LLM request, so the coordinator has to
rule on it (change 1). The rest are rules the builder would otherwise
guess.

1. **LLM timings source (plumbing 4).** Send the stream without
   `stream_options.include_usage` (`orchestrator/llm.py:65`), read
   `timings` from the finish chunk, and derive the span's token counts
   from it (`prompt_n + cache_n` input, `cache_n` cached, `predicted_n`
   output). The first build step is a one-request probe on dev, both
   ways. This changes the agent loop's LLM request, though not what the
   request does. The coordinator rules whether that keeps M42 in tier 2.
   Details under "Plumbing 4".
2. **Hand-off join (plumbing 1):** search production
   `kronk-orchestrator` for every hand-off, dev voice runs included. Use
   the blueprint span with no 5 s slack, and use `pipeline.*` spans, not
   the trace root.
3. **"Playing" means the blueprint's own rule, not a transition to
   `playing`.** For a hand-off, the target and the play call are Kronk's,
   never the blueprint's.
4. **Blueprint path: take `bp.wait`'s end as the figure.** It comes from
   the same HA state change. The tracer's state buffer is needed only
   for the Kronk path.
5. **Verdicts depend on media type.** Add `genre` and `playlist`.
   `artist_only` on an artist request is a match.
6. **Define "music run"** for criteria 3 and 5, and the "reached
   playing" test.
7. **Panel criterion 6 cannot pass before the deploy** for two of the
   three panels. Move those to criterion 9, and filter the panels to
   production.
8. **Bench:** fix the hand-off text, the verdict source and the
   production-quiet gate as stated below.
9. **Criterion 1:** check "holds" by normalized containment, and only
   where `kronk.input` was recorded. Three runs predate text recording.

## Plumbing 1 on the real data

For each of the 28 production `blueprint_then_kronk` runs since
2026-11-17, I fetched the voice trace and its `ha.blueprint_trace_id`
`blueprint.run` span. Then I searched `kronk-orchestrator` for
`pipeline.*` spans from 60 s before the blueprint span to 60 s after it,
and read each candidate's `pipeline.*` span attributes.

- **28 of 28 runs:** exactly one `pipeline.shim` span with
  `kronk.transport = voice` and no `kronk.origin.device_id` starts inside
  the blueprint span `[start, end]`, with zero slack. That includes the
  Modern Times run `01M8H1WKFW7X41GJ0QPT5EX3A5` → `4191b3a4…`.
- **Start offset inside the blueprint span:** 0.01 s for the 21
  catch-all hand-offs. For the 7 album and radio triggers it is 0.03
  to 18.2 s, because the blueprint plays first and hands off only when
  that play did not start (`ha/blueprints/mass_assist_kronk.yaml:559-571`).
  Run `01M87KCZXRYBVZEWMHQSME29TG` hands off at 18.2 s.
- **Nearest other voice-shim root outside the span:** 19.7 s away (runs
  `01M7XBQ563H0TP7HSNHZ6RMKPE`/`01M7XBQSXA4V4350B2QM65D3SQ`, back to
  back). With the tracer's 5 s slack (`voice_tracer/main.py:234`) the
  result is still 28 of 28. The slack adds nothing, though: the
  blueprint span encloses the blocking `conversation.process` call, so
  the root cannot start outside it. Two hand-offs from two rooms within
  5 s would read as ambiguous under the slack. Use the span, plus the
  50 ms jitter `join_blueprint` already allows (`voice_tracer/convert.py:392-395`).
- **One hand-off ran no music tool:** `01M7T3T2ZMYBKNEWXT3TJCNSG7`
  (Kronk `3c6cedaa…`, no `tool.play_music`). It still joins.
- **The record shows `kronk_join_matches` NULL for 19 of the 28, 0 for
  9.** The criteria file says 0 for all. This doesn't change the build.

Things the builder must not guess:

- **Search `pipeline.*`, not the root.** The trace root is the FastAPI
  span `POST /voice/api/chat`, which carries no `kronk.*` attribute. The
  attributes are on its child `pipeline.shim`. `find_kronk_traces`
  already searches by span name (`voice_tracer/main.py:238`); keep that.
  The TraceQL `span.kronk.origin.device_id = nil` / `!= nil` works on
  Tempo 3.1.1; I used `!= nil`.
- **Production service for every hand-off.** The blueprint hands off to
  HA's `kronk_agent`, which is production Kronk, even when the run came
  through the `kronk-dev` pipeline (`scripts/voice_replay.py:29-31`).
  Plumbing 1's "of the same service (production or dev)" would search
  `kronk-orchestrator-dev` for a dev hand-off and find nothing.
- **Where the rule lives.** `convert.py` is pure (no I/O). Put the
  selection rule there as a function over candidates
  `(trace_id, start_s, attrs)` and a blueprint window. Each caller (the
  tracer, `music_stages.py`) runs its own Tempo search. Importing
  `voice_tracer/main.py` from a script pulls in OTel and httpx.
- **Current code path.** `resolve_joins` calls `intent_window`, which
  returns the satellite's device id, so a hand-off today searches by a
  device id its Kronk root never carries (`main.py:505-513`). The new
  branch keys on `voice.handled_by == "blueprint_then_kronk"`. It takes
  the window from the joined blueprint specs (in `recent_bp` by
  `ha.blueprint_run_id`), not from the intent span.
- **Root end is not the reply time.** Two joined `pipeline.shim` spans
  ran 394 s and 607 s while their blueprint spans ended at 23.9 s and
  7.0 s (runs `01M7XBQSXA4V4350B2QM65D3SQ`, `01M803SK2BN2W1FXAH7W9XM7J2`).
  The report must not use a Kronk root's end as a stage end, except in
  criterion 3's one Modern Times cross-check, where it is fine
  (6.25 s root).

## Plumbing 4: LLM timings, and whether LiteLLM passes them

**Answer: with the request as sent today, no.** Evidence:

- **llama.cpp puts `timings` on the last chunk.** With `include_usage`
  on, the last chunk is the usage chunk, whose `choices` is empty
  (`~/pai/pai_workspace/llama-cpp/llama-b11413-src/tools/server/server-task.cpp:501-518`,
  `deltas.back()["timings"]`). That tree is b11413; the unit runs b9611.
  This layout has not changed between those builds as far as I know,
  but the probe in change 1 confirms it on the running binary.
- **LiteLLM v1.88.1 drops a choices-empty chunk's extra fields.** Its
  stream wrapper copies unknown top-level fields
  (`preserve_upstream_non_openai_attributes`,
  `litellm/litellm_core_utils/core_helpers.py:270-280`) only inside the
  branch for chunks with choices. A choices-empty chunk returns early
  (`litellm_core_utils/streaming_handler.py:989-1005`), and usage is
  rebuilt field by field (`:1458-1470`).
- **In-process check** in the running `kronk-litellm-1` image: I fed
  `CustomStreamWrapper` (provider `openai`) three synthetic llama.cpp
  chunks and serialized each output as the proxy does
  (`model_dump_json(exclude_none, exclude_unset)`). With `timings` on
  the usage chunk, no output chunk carried it. With `timings` on the
  finish chunk, the finish chunk carried it. This did not exercise the
  proxy's HTTP layer or `litellm/hooks.py`.

**The simplest source that is still llama.cpp's own figure:** stop
asking for `include_usage`. llama.cpp then puts `timings` on the finish
chunk (it has choices), and LiteLLM keeps it. `timings` holds
everything the span records today, from llama.cpp itself: `prompt_n`
(evaluated), `cache_n` (cached), `prompt_ms`, `predicted_n`,
`predicted_ms`, and `draft_n` / `draft_n_accepted` when MTP drafting is
on (it is, `--spec-type draft-mtp`).

- **Token counts.** `usage.prompt_tokens` in llama.cpp is
  `n_prompt_tokens`, and `cached_tokens` is `n_prompt_tokens_cache`
  (`server-task.cpp:365-371`), the same counters as `cache_n`. So
  `gen_ai.usage.*` and `kronk.cached_tokens` can come from `timings`
  with no change in meaning. `metrics.record` and the `agent_round`
  event (`orchestrator/agents.py:826-840`, `:1068-1082`) read the same
  dict.
- **Criterion 2's check needs a source.** If the counts come from
  `timings`, "prompt plus cached tokens equal the span's input tokens"
  is true by construction. Keep the check only if the build keeps
  `usage` as a separate source. Otherwise replace it with: every LLM
  span on both shims carries `prompt_n`, `prompt_ms`, `cache_n`,
  `predicted_n`, `predicted_ms` (and the draft counts when present),
  and a span with no `timings` is flagged, not filled.
- **Rejected alternatives.** `timings_per_token`: it puts timings on
  every content chunk, but the last one with choices precedes the final
  token, so the figures are off by one token, and LiteLLM's
  `drop_params: true` may drop the parameter. llama.cpp `/metrics`:
  needs `--metrics`, a unit change, and the counters are shared by both
  orchestrators. Server log lines: no container can read the user
  journal. LiteLLM callbacks only see chunks after the wrapper.
- **Probe first.** Before coding, one request on dev each way (current
  payload, and the payload without `include_usage`), to confirm the
  dropped and kept cases on the wire. The builder can log the top-level
  keys of each raw chunk in `_stream_body` behind a dev-only flag, or
  the coordinator can allow one direct call from the dev container to
  LiteLLM.
- **A small correction to gap 3.** Every LLM call is streamed.
  `kronk.ttft_ms` is missing from pure tool-call rounds because
  `first_token()` fires only on content tokens (`agents.py:792`), not
  because those calls aren't streamed. `prompt_ms` is the figure for
  those rounds.

## Plumbing 2: end of speech to `playing`

- **"Playing" must mean the blueprint's wait rule.** The rule is:
  `playing`, and also the old state was not `playing`, or
  `media_content_id` changed, or `media_title` changed
  (`mass_assist_kronk.yaml:523-528`). `tool_service/main.py:1537`
  `_now_playing_key` is the same idea. With music already on, a new
  play makes no transition to `playing`, so "the first transition"
  gives no figure. Worse, "first `state_changed` with new state
  `playing`" would match the old track's attribute updates right after
  the play call, which gives an early, false figure. Compute it per
  event from `old_state`/`new_state`, both of which the subscription
  delivers (`voice_tracer/main.py:768-772`).
- **Hand-offs use Kronk's target and Kronk's play call, never the
  blueprint's.** On the album and radio triggers `bp.target` is set
  (`convert.py:349`) and the blueprint's own `play_media` ran first, then
  failed or did not start, and Kronk played. For `blueprint_then_kronk`
  the target is the entity `music.play_verified` names (the new
  attribute), and "after the play call started" means Kronk's
  `ha.call_service` `play_media` span. On the blueprint path the play
  call is `ha.music_assistant.play_media`.
- **Simplification, blueprint path.** `bp.wait` ends at the step after
  the event-driven `wait_template` (`convert.py:369`), within
  milliseconds of the same `state_changed` the tracer would buffer. Use
  `bp.wait` end when `bp.wait_completed` is true, with source
  `bp_wait`. Then the tracer's buffer and target logic are needed only
  for the Kronk path. That is less code, and the pre-change and live
  figures on the blueprint path become the same measurement.
- **Buffer length and the late join.** The Kronk play happens inside
  the intent stage, before the run ends. The join resolves 15 to 60 s
  after the run ends (`JOIN_DELAYS_S`, `main.py:114`). Intent stages run
  up to about 36 s in this data. So a "few minutes" buffer is
  borderline. Keep `media_player` qualifying events for 15 min, matching
  `EXPORT_AGE_MAX_S` (`main.py:122`). That answers "what if the player
  turned playing before the join resolved": the event is in the buffer.
  Compute the figure in `_finish_voice`, before the run is held.
- **After a tracer restart or a websocket drop** the buffer is empty for
  runs it backfills (`BACKFILL_S`, `HELD_RECOVERY_S`). Rule: the tracer
  always computes the verifier figure from the joined trace (it already
  fetches the whole Kronk trace in `kronk_routing`, `main.py:526-535`;
  reuse that one fetch). It adds the player-state figure when the buffer
  covers the play call. Record both. The report prefers `player_state`.
  The pair gives the verifier's lag per run, an M44 lead, for free.
- **Same-item plays.** Asked for what is already playing, the verifier
  returns at its deadline with outcome `started`
  (`tool_service/main.py:1953-1954`), so the verifier figure for that
  run is the timeout. The tool service should mark it
  (`music.outcome = same_item`, or a boolean). That is a span attribute,
  like the entity. Without it, old runs need a "duration ≥ verify
  timeout" test. Live, the player-state figure correctly gives none.
- **"Reached playing"** (criterion 3): blueprint `bp.wait_completed`
  true; Kronk `music.play_verified` `music.outcome` in `started`,
  `started_after_failure`, not same-item. Six joined hand-offs have no
  `music.play_verified` span (Pandora station or resolve failures, e.g.
  `01M7SWWBH2V597B6FXCAD0V797`). They get no figure, with a named
  reason.
- **The verdict's media attributes.** At the first qualifying event MA
  may not have filled in `media_title`/`media_artist` yet. If the
  qualifying event has an empty title, take the first later update on
  that target within a few seconds. Otherwise the verdict is `no_state`.
- **Text.** `pipeline_run_spans` keeps the transcript off the specs
  unless `record_text` (`convert.py:156`). The live verdict needs it in
  memory, not on a span. Pass it beside the specs.

## Plumbing 3: verdicts

The rule "every word of the played title or album is in the heard text"
fits track and album requests. Applied to everything, it makes false
`none` results. The corpus's play_music rows: radio 36, artist 18,
genre 14, track 12, album 12, playlist 11.

- **`genre`:** a genre pick (`music.genre_plan` outcome a pick, or corpus
  `kind: genre`) plays a track whose title is not in "play some jazz".
- **`playlist`:** MA's player state shows the track, not the playlist
  name. Treat it like `radio`; the build reports what the player shows.
- **`artist_only`:** for an artist request this is the match. The summary
  counts suspected wrong successes (`none`) only on track and album
  requests.
- **Choose the verdict by the request's media type:** `bp.media_type`,
  `music.play_verified` `music.media_type`, or `music.decide`
  `music.media_type`.

## Plumbing 5 and criterion 5: which runs are "music runs"

The voice-run record since 2026-11-17 (production) has `blueprint` 15,
`blueprint_then_kronk` 28, and `kronk` 36. Of the 36, 4 called
`play_music`, and the rest are playback control (pause, next, volume),
`rate_music`, `now_playing`, and non-music requests. Criterion 5's "tier
counts for music runs" needs a rule. Suggested: a music run is a voice
run in tier `blueprint` or `blueprint_then_kronk`, or a `kronk` run
whose joined trace has `tool.play_music`. Today that is 15 / 28 / 4.
Playback control is out (the plan's out of scope).
`01M7T3T2ZMYBKNEWXT3TJCNSG7` stays in the 28 with no music stages and a
named reason.

Stage scoping:

- **"MA searches"** are the `ma.command` spans under `music.resolve` (or
  `music.pandora_station` / `music.genre_plan`). The M11 shadow's
  `music.decide`/`music.shadow` issue their own `ma.command` after the
  reply: in `4191b3a4…` at +6,270 ms, after the 6,250 ms pipeline span.
  Counting them would add post-reply time to the stage.
- **"HA intent before the hand-off"** on album and radio hand-offs holds
  the blueprint's own failed play and wait (up to 18.2 s above). Split
  it into the blueprint's attempt (its spans) and the rest, or the p90
  of that stage reads as HA time.
- **`lock.wait`** is a child of each `llm.*` span (`4191b3a4…`): one per
  round, inside the round's duration. Report it inside the round, not
  added to it.
- **Tempo search.** `find_kronk_traces` uses `limit=10`
  (`main.py:240`). The report should search per run window, as the join
  does, not one 12-day query.

## Plumbing 6 and criterion 6: the panel

- **Two of the three panels have no data before the deploy.** End of
  speech to `playing` and the verdict counts read attributes that only
  the new tracer writes, live on production. The dev bench runs dry: no
  play, no `playing`, no live verdict. Criterion 6's "returns data from
  Tempo for the last 7 days" can pass only for the LLM-timings panel, at
  test time and on dev spans. Move the other two panels' data check to
  criterion 9, after the first live music run.
- **Filter by service.** Without a service filter the 103-row dev bench
  lands in the LLM panel. Filter on `resource.service.name =
  "kronk-orchestrator"` (and the production tracer), or add a service
  variable. The existing LLM TTFT panel has no filter
  (`telemetry/grafana/build_dashboards.py:144`), so don't copy it.

## Plumbing 7 and criterion 7: the dev bench

- **Hand-off text.** The blueprint's `kronk_text` is the sentence plus a
  room or player phrase chosen by a five-rung ladder over the live MA
  players (`mass_assist_kronk.yaml:383-396`). The recorded hand-offs
  carry " in the <room>" (input 15 characters longer than heard).
  Rule: the row's text, plus " in the <origin.area>" when `origin.area`
  is set and the sentence names no player or room; otherwise the bare
  text (61 rows have `area: null`). Use the same rule for the 28
  `tier: kronk` rows, since the bench cannot attach a device id. It is
  a stand-in; the bench file says so.
- **Reuse.** `voice_replay.py`'s history mode already posts to
  `/dev/voice/api/chat` under the dry-run gate and player snapshots,
  and collects the trace id and dry-run lines: `history_target`
  (`:719`), `require_dry_run` (`:863`), `player_snapshot` (`:168`),
  `kronk_evidence` (`:304`). Import those, not only the gate.
- **Verdict source.** The reply is the dry-run sentence "would play the
  album X by Y on Z" (`tool_service/main.py:1774-1792`). Parsing it
  breaks on titles holding " by ", which is the failure this plan
  exists for. Add `music.resolved_name`, `music.resolved_artist`,
  `music.resolved_type` and the station name to the `music.dry_run`
  span through `telemetry.text` (`main.py:1235-1243`; dev records
  text). That is a span attribute, nothing else. The bench reads them
  from the dev trace.
- **Which stages a bench row has.** Routing, lock wait, LLM rounds,
  tools, MA searches. No listen, transcribe, HA intent, play, verify or
  `playing`. Criterion 7's "every row has its stages" means these.
- **The production-quiet gate.** Voice runs reach Tempo and the record
  2 or more minutes after the utterance (held 60 s, joined up to 60 s).
  Neither can show "a production voice run in the last five minutes".
  Gate on what is current: no `assist_satellite` in a state other than
  idle (HA state API, read-only, the same token the snapshot uses), and
  no production `kronk-orchestrator` `pipeline.*` span in Tempo in the
  last 5 minutes. The orchestrator exports within seconds, and this
  covers chat as well as voice, both of which share the llama.cpp
  server. Check before every row. `model_lock` is per process
  (`orchestrator/llm.py:31-38`), so a production request arriving
  mid-row is not queued behind the bench. After the run, flag any row
  that overlapped a production `pipeline.*` span instead of retrying it
  (Measure once).
- **Rows to skip, with a named reason:** 3 tagged `needs-context` or
  `url`, and 2 with `history`.

## Criterion 1: "holds the heard sentence"

Text recording began 2026-11-17 at about 17:11. Of 101 production
voice-shim roots since 2026-11-17, 16 have no `kronk.input`. Among the
hand-offs, the first three (`01M7MKCM12HMMPSJJGFNS09SNA`,
`01M7N7T7PNHKTYSZEZ6TWQJ6XW`, `01M7NQG5SY57FFBFZXYT3MB2M2`) predate it.
Where it is recorded, `kronk.input` is the heard sentence plus the room
phrase (5 of 5 sampled), so "holds" means: the heard text, normalized as
in plumbing 3, is contained in `kronk.input`. Not equality. For the
three early runs, check `kronk.input_chars ≥ heard_chars` and name them.

## No conflicts found

- **Drew's conditions** ("lots of measurement", "go in with eyes open",
  "test only what is relevant"): none conflicts with the plumbing.
- **Change 1 versus criterion 8.** Change 1 is not on criterion 8's
  list of untouched files. It does change the agent loop's LLM request
  (`orchestrator/llm.py`), which the criteria file names as the reason
  for this review. The coordinator rules on the tier.
- **Criterion 5's Modern Times row** (4,533 / 591 / 1,055 ms) matches
  the trace span for span. Criterion 3's cross-check (root end minus
  listen end, about 6.5 s) is consistent with `music.play_verified`
  ending 3 ms before the 6,251 ms root.
