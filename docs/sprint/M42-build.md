# M42 build report

Build agent `m42-build`, 2026-11-28. Criteria: `M42-criteria.md` (rulings
at its end); review: `M42-review.md`. Measurement only: no request does
anything different.

## Probe (rulings, "Tier 3"): agrees with the review

A script run inside `kronk-orchestrator-dev-1`, posting to LiteLLM
(`$LLM_SERVICE_URL`, `http://host.docker.internal:8002`) directly. One
request each way, "Say hi in two words.", `max_tokens` 8. Nothing changed
on production. Raw output, top-level keys of every SSE chunk:

```
== A: today (include_usage) model=gemma-4-e4b include_usage=True
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=stop
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint', 'usage'] n_choices=1 finish=None usage={"completion_tokens": 4, "prompt_tokens": 22, "total_tokens": 26, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens_details": {"cached_tokens": 12}}
  [DONE]
== B: without include_usage model=gemma-4-e4b include_usage=False
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint'] n_choices=1 finish=None
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint', 'timings'] n_choices=1 finish=stop timings={"cache_n": 21, "prompt_n": 1, "prompt_ms": 17.648, "prompt_per_token_ms": 17.648, "prompt_per_second": 56.66364460562104, "predicted_n": 4, "predicted_ms": 60.822, "predicted_per_token_ms": 15.2055, "predicted_per_second": 65.76567689322943, "draft_n": 9, "draft_n_accepted": 1}
  [DONE]
== C: talkie without include_usage model=talkie include_usage=False
  ... (4 content chunks, as above)
  keys=['choices', 'created', 'id', 'model', 'object', 'system_fingerprint', 'timings'] n_choices=1 finish=stop timings={"cache_n": 0, "prompt_n": 9, "prompt_ms": 253.169, "prompt_per_token_ms": 28.12988888888889, "prompt_per_second": 35.549376108449295, "predicted_n": 4, "predicted_ms": 366.89, "predicted_per_token_ms": 91.7225, "predicted_per_second": 10.902450325710705}
  [DONE]
```

With `include_usage`, no chunk carries `timings` (dropped, as the review
said). Without it, the finish chunk carries it. One difference from the
review's reading, which changes nothing: through the proxy the usage chunk
arrives with one (empty) choice, not with none. Talkie's `timings` has no
draft counts (no MTP on that server).

## What changed

| File | Change |
|---|---|
| `orchestrator/llm.py` | No `stream_options.include_usage`; yields `{"timings": …}` from any chunk that carries it (the finish chunk), and no longer yields `usage`. Nothing else in the request. |
| `orchestrator/agents.py` | `_cached_tokens` / `_usage` replaced by `_counts(timings)` and `_end_generation`: the `llm.*` span gets `llama.prompt_n`, `llama.prompt_ms`, `llama.cache_n`, `llama.predicted_n`, `llama.predicted_ms`, `llama.draft_n`, `llama.draft_n_accepted`; token counts (span, `agent_round`, `metrics.record`) come from them: input `prompt_n + cache_n`, cached `cache_n`, output `predicted_n`. No timings: counts None, span `kronk.timings_missing`, event `timings_missing: true`. `last_timings` resets per round. |
| `tool_service/main.py` | Span attributes only. `music.play_verified`: `music.entity` (the target that started), `music.outcome` `same_item` (signalled by an optional `seen` dict to `_play_verified_inner`; return value unchanged). `music.dry_run`: `music.resolved_name`, `music.resolved_artist`, `music.station` (all `telemetry.text`), `music.resolved_type`, `music.would_media_type`, `music.pick_kind`. |
| `voice_tracer/convert.py` | Pure functions: `transcript_of`, `handoff_query`, `search_candidates`, `handoff_window`, `select_handoff` (the join), `flat_spans`, `specs_as_spans`, `player_key`, `player_event`, `first_playing` (the playing rule), `norm_words`, `played_verdict`, `listen_end_s`, `kronk_music`, `blueprint_music`. |
| `voice_tracer/main.py` | Hand-off branch in `resolve_joins` (`find_handoff_traces`, production always); the joined Kronk trace fetched once (`kronk_trace`) for routing and music; 15-minute `media_player` buffer from the existing `state_changed` subscription (`note_player_event`, `player_since` set at subscribe, cleared on a drop); `music_figures` / `is_music_run`; `_apply_music` in `_finish_voice`. Transcript kept in the pending entry, in memory. |
| `scripts/music_stages.py` | New: `report` and `bench` modes. Imports `convert` and `voice_replay` (`history_target`, `require_dry_run`, `player_snapshot`, `kronk_evidence`, plus `require_text_logs`, `post_json`, `http_json`, `ha_token`, `snapshot_diff`). |
| `telemetry/grafana/build_dashboards.py`, `dashboards/music.json` | Four panels on Music (production services only): end of speech to playing p50/p90 by path, llama.cpp prompt and decode ms p50/p90, played against asked over time, no playing figure by reason. Verify-outcome description gains `same_item`. JSON regenerated; only `music.json` changed. |
| `tests/test_m42_music_measurement.py`, `tests/fixtures/m42/` | 50 tests. Fixtures: the three production traces of the Modern Times hand-off, text attributes removed except the heard sentence and the hand-off text (both already in the incident doc). |
| `tests/test_m9_cache_tokens.py` | Rewritten against `timings` (the M9 split now comes from there), plus the missing-timings case. |
| `tests/test_voice_tracer.py` | The catch-all hand-off test answers with a voice-shim span set (the new query shape) and asserts the query has no device id. |
| `docs/features/music-measurement.md` | New, with Blog hooks. `docs/features/telemetry.md` points to it; `docs/TELEMETRY_GUIDE.md` lists the new attributes. |

Untouched: `ha/`, `config/`, `orchestrator/routing.py`,
`scripts/voice_runs_export.py`, every prompt, the voice-run record.

## Readers of the old usage dict, and how each still works

| Reader | Now | Shown by |
|---|---|---|
| `agents._cached_tokens` / `_usage` | removed; `_counts(timings)` | `test_m9_cache_tokens.py` (5 cases) |
| `llm.*` span via `telemetry._Obs.end(usage=…)`: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `kronk.cached_tokens`, `kronk.tokens_per_sec` | same dict shape from `_counts` | `test_generation_span_carries_the_cache_split`; live dev spans below |
| `agent_round` event (round loop and forced synthesis): `prompt_tokens`, `cached_tokens`, `completion_tokens` | from `_counts`; same keys | `test_agent_round_event_carries_the_cache_split` |
| `scripts/m9_lock_bench.py` (reads those event keys) | keys unchanged | `test_m9_bench.py` passes |
| `metrics.record` (two calls) → `llm_metrics` → `/api/metrics` (`performance.html` shows `?? '—'` for null), `metrics.activity` (COALESCE) | counts from `_counts`; None, not 0, when timings are missing | event test asserts the `metrics.record` kwargs; live `/dev/api/metrics` below |
| Grafana "LLM generation tokens/s" (`kronk.tokens_per_sec`) | still set from `predicted_n` | live span carries output tokens |
| `llm.complete` (non-streaming `usage`) | unchanged; no production caller | — |
| `main.py` `/v1/chat/completions` `usage` | unchanged; estimated from text, never read from LiteLLM | — |
| Test fakes that yield `{"usage": …}` | ignored now (the round reads as timings missing); no test asserted their counts except M9's | full suite |

## Dev checks (only what the build needed)

Dev pair rebuilt with `docker compose --profile dev up -d --build
tool_service-dev orchestrator-dev` (its only dependency is within the
pair). Production containers were up 15 h before and after.

The same home request, "What is the temperature in the living room?", on
each dev shim before the build (the old working tree) and after, for
criterion 2's comparison:

| | Route | Tools | Trace |
|---|---|---|---|
| before, `/dev/api/chat` | direct/default | `coordinator:ask_home` | `638685defcab6dc4b5f63d9dc177b805` |
| before, `/dev/voice/api/chat` | direct/default | `coordinator:ask_home` | `a7818c3dd14aec45fa6c154cd5724f01` |
| after, `/dev/api/chat` | direct/default | `coordinator:ask_home` | `557fcc3b45e966a6e388fd8fe9284d7e` |
| after, `/dev/voice/api/chat` | direct/default | `coordinator:ask_home` | `141fbd324abfaa23c73d0305d0625595` |

Replies differ in wording only (sampling); each says it cannot read a room
temperature. After the build, all six `llm.*` spans across the two traces
carry the seven `llama.*` figures, no `kronk.timings_missing`, and
`gen_ai.usage.input_tokens == llama.prompt_n + llama.cache_n` on each
(e.g. 2183 = 97 + 2086, cached 2086). `/dev/api/metrics` rows carry the
counts (2235 / 178, 3843 / 217, 2164 / 276). The Talkie request of
criterion 2 is the test agent's; the probe above shows Talkie's stream
carries `timings`.

Report, one production window (12:25 to 12:27 UTC, 2026-11-28): 4 voice
runs (blueprint 2, blueprint_then_kronk 1, ha_local 1). The Modern Times
row: join 1 match `4191b3a4…`, `kronk.input` holds the heard sentence;
`llm_round_1` 4,533 ms (4,033 input, 0 cached, 209 output), `music.resolve`
591 ms, `ma_searches` 8, `verify` 1,055 ms; end of speech to playing
6,597 ms (verifier), Kronk root end 6,599 ms. The two blueprint runs:
`bp_wait` 854 ms (Spirit on the Water, the wrong success) and 386 ms; their
`bp.wait` spans are 0 ms long, the player already reported the change when
the wait began.

Bench, three rows (dry run on, gates open):

| Row | Rule | Verdict |
|---|---|---|
| `plan-anime-pop-radio-wet` | direct/messy | none: no `music.dry_run` span; the model aimed at the satellite1 player, unavailable, and `POST /music` answered 503 before the dry run. The reason now names the status. |
| `inc-1108-artist-portishead-basement` | home/music | `artist_only` (artist request: the match) |
| `inc-0915-daisies-album-eels-ytm` | home/music | `title_or_album` (Daisies of the Galaxy, Eels) |

The five new panel queries parse in Tempo (`/api/metrics/query_range`,
7 days); all return no series yet, as expected before the deploy.

## What MA's player shows (read-only HA state, 2026-11-28)

- **Pandora station**, kitchen puck (`…0ac919_pe_01`, idle after a station):
  `media_title` "Coming Down", `media_artist` "Lemongrass",
  `media_album_name` "Trust In Love", `media_content_id`
  `pandora://track/TR:57912564`, `source` "Music Assistant Queue",
  `app_id` `music_assistant`. Track-level only; no attribute names the
  station. Used as the radio unit case.
- **Playlist**: not observed directly (no HA history read, no play). The
  basement puck shows the same attribute set for a library track
  (`library://track/11151`, "Another Brick In The Wall (Part Two)", Pink
  Floyd, Pulse). Every MA queue exposes the same fields, so a playlist
  shows its current track and not the playlist name; `playlist` is a named
  verdict for that reason.

## Decisions the criteria left open

1. **Attribute names.** llama.cpp figures as `llama.*`; voice-run figures
   as `music.speech_to_playing_ms` + `music.speech_to_playing_source`
   (preferred), `music.verifier_speech_to_playing_ms` +
   `music.verifier_source`, `music.player_state_speech_to_playing_ms`,
   `music.no_playing`, `music.player_state`, `music.verdict`,
   `music.path`, `music.target`, `music.media_type`, `music.run`.
2. **Playing window.** A target counts as playing only within 30 s of the
   play call (`PLAY_WAIT_MAX_S`); the names fill from an update within 5 s
   (`TITLE_FILL_S`). Media position is left out of the rule
   (state_changed does not carry it reliably).
3. **Snapshot.** The "before" state is the old state of the target's first
   event after the play call, so the buffer needs nothing from before it.
4. **Buffer coverage.** `player_since` is the time of the current
   `state_changed` subscription, cleared when the connection drops; a play
   call before it gets the verifier figure only (`music.player_state`
   `not_covered`).
5. **Live verdict on the blueprint path** uses the same buffer for the
   played names (bp.target after the blueprint's play call); the figure
   there is still `bp_wait`.
6. **Token counts when `cache_n` is absent**: input unknown (None), not
   `prompt_n` alone. llama.cpp always sends it; the case is defensive.
7. **`metrics.record` with no timings** writes NULL, not 0 (the ruling's
   "unknown"). Both readers handle NULL.
8. **Pre-M42 same-item verifies**: the report keeps the figure and flags a
   `started` verify that ran to 8 s (`suspect_same_item`).
9. **Bench "nothing playing"** means no Music Assistant queue
   (`app_id` `music_assistant`) in `playing` or `buffering`. Both Shields
   were playing TV during the build; a literal "no media_player playing"
   gate would block the bench whenever the TV is on. A Music Assistant
   player that changes during the run stops it. Satellites `unavailable`
   or `unknown` are not busy (satellite1 is offline). The coordinator can
   tighten either.
10. **Bench gate wait**: a closed gate is waited on in 30 s steps up to
    `--gate-wait` (600 s), then the run stops and writes what it has.
11. **Stage offsets in the bench** are from the dev pipeline span's start
    (there is no end of speech).
12. **HA intent before the hand-off** always excludes the blueprint's own
    attempt; `blueprint_attempt` is a stage only when the blueprint played
    before handing off.

## Not settled

- The production-quiet gate reads Tempo, which shows a trace 30 to 90 s
  after it ends; a production request in the last minute is invisible to
  it. The overlap flag after the run catches those rows.
- The tracer's live path (buffer, join, figures) is covered by unit tests
  over recorded traces and HA-shaped events only; it runs for real at
  promotion (criterion 9).
- Whether the 0 ms `bp.wait` spans mean HA's step timestamps sit at the
  wait's end rather than its start is not checked; the figure (wait end)
  is the same either way.

## Suite

`./scripts/run_tests.sh` before the code commit (`fbf9bb6`):

```
8725 passed, 3 skipped, 62 xfailed, 6 warnings in 227.28s (0:03:47)
```

One run with this report uncommitted in the tree failed
`tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`
(`{'GONE': ['items[M42].steps[M42-build.md]']}`): that test compares the
working tree's `docs/sprint/` with HEAD, so an uncommitted step file reads
as gone. With the file moved aside: `32 passed`. It passes once the report
is committed.
