# Feature: music requests measured per stage

**Work item:** M42 (`../sprint/M42-criteria.md`, rulings at its end) ·
**Plan:** `../plans/MUSIC_ONE_PATH_PLAN.md` · **Telemetry:** `telemetry.md`.

Every spoken music request gets one per-stage record, from end of speech to
the player playing, on the blueprint path and the Kronk path, with a report,
Grafana panels, a played-against-asked check and a dev bench. M43 (one music
path) and M44 (speed) are measured against the baseline it gives.
Measurement only: no request does anything different.

## What is recorded

- **LLM calls.** Every `llm.*` span carries llama.cpp's own figures for
  that call, from the `timings` object on the stream's finish chunk:
  `llama.prompt_n` (prompt tokens evaluated), `llama.prompt_ms`,
  `llama.cache_n` (prompt tokens taken from the cache), `llama.predicted_n`,
  `llama.predicted_ms`, and `llama.draft_n` / `llama.draft_n_accepted` when
  MTP drafting is on (gemma; Talkie has none). The token counts on the span,
  in `metrics.record` and on the `agent_round` event come from the same
  object: input = `prompt_n + cache_n`, cached = `cache_n`, output =
  `predicted_n` (the counters llama.cpp's `usage` reported). A call whose
  stream carried no `timings` records the counts as unknown and carries
  `kronk.timings_missing`; nothing is estimated.
- **The hand-off join.** A blueprint hand-off (`conversation.process`)
  carries no device id, so the voice tracer joins it to the production
  Kronk `pipeline.*` span with transport `voice` and no
  `kronk.origin.device_id` that started inside the blueprint run's span
  (± 50 ms). Always production: the blueprint hands to HA's `kronk_agent`
  even for a run on the dev pipeline. More than one match is kept and
  flagged (`kronk.join_ambiguous`). Direct Kronk runs keep the device-id
  join. The rule is `voice_tracer/convert.py` `select_handoff`.
- **End of speech to `playing`**, on `voice.run`:
  `music.speech_to_playing_ms` and `music.speech_to_playing_source`.
  End of speech is the end of `voice.stt.listen` (VAD end). "Playing" is
  the blueprint's own wait rule: the target is `playing` and its state,
  content id or title differs from what it was just before the play call.
  Sources:
  - `bp_wait` (blueprint path): the end of `bp.wait` when the wait
    completed. The wait is event-driven, on the same state change.
  - `player_state` (Kronk path, hand-offs included): the first qualifying
    `state_changed` on Kronk's target (`music.entity` on
    `music.play_verified`) after Kronk's `play_media` call, from the
    tracer's 15-minute buffer of `media_player` changes. Recorded only when
    the buffer covers the play call (the subscription was up before it).
  - `verifier` (Kronk path): the end of `music.play_verified`. Its poll
    sleeps 1 s before each check, so it is up to 1 s late and never under
    1 s after the call. Always recorded as
    `music.verifier_speech_to_playing_ms` beside the player-state figure;
    the pair is the verifier's lag per run.
  A run with no figure says why in `music.no_playing` (the report's
  `reason`):
  - `no_play_verified`: the Kronk trace has no `music.play_verified`
    (nothing was played, or the resolver found nothing).
  - `same_item`: the verify was accepted at the deadline on the item
    already playing.
  - `not_started:<outcome>`: the verify ended without a start
    (`not_started:resolve_miss`, `not_started:timeout`, …).
  - `wait_not_completed`: the blueprint's `bp.wait` timed out.
  - `no_wait`: the blueprint run has no `bp.wait` step.
  - `no_wait:already_running`: the blueprint run was refused at once
    because the automation was already running (`bp.script_execution`
    `failed_single`), so it never played or waited.
  - `no_blueprint_run`: the blueprint trace has no `blueprint.run`.
  - `no_kronk_trace`: a Kronk-path run whose Kronk trace was not found.
  - `no_listen_end`: no `voice.stt.listen`, so no end of speech.
  - `unknown` (report only): none of the above applied; not seen in the
    data.
  `music.player_state` reads `not_covered` or `never_playing` when the
  player-state figure is missing.
- **Played against asked**, `music.verdict` on `voice.run`, chosen by the
  request's media type (`bp.media_type`; on the Kronk path `genre` when the
  genre plan picked, `radio` for a Pandora station, else
  `music.play_verified`'s `music.media_type`):
  - `title_or_album`: every word of the played title or album is in what
    was heard. `artist_only`: only the artist's words are (the match on an
    artist request). `none`: neither, a suspected wrong success; counted
    on track and album requests.
  - `radio`, `playlist`, `genre`: MA's player shows the track, not the
    name asked for. For a Pandora station the player state carries the
    current track's `media_title`, `media_artist`, `media_album_name`,
    `media_content_id` `pandora://track/…` and `source` "Music Assistant
    Queue"; no attribute names the station.
  - `no_text` (nothing heard), `no_state` (no media names on the player,
    or the buffer did not cover the play).
  Words are compared after dropping case, accents, punctuation, a file
  extension and a leading track number ("12 Door of Holy Spirits.mp3" →
  door of holy spirits). When the qualifying event has no title yet, the
  first update on the target within 5 s supplies the names. The transcript
  and the media names stay in the tracer's memory; only the verdict goes
  on the span. `convert.played_verdict`.
- **Tool service span attributes.** `music.play_verified` names the entity
  it verified (`music.entity`) and marks a verify accepted at the deadline
  on the item already playing (`music.outcome` `same_item`). `music.dry_run`
  carries what would have played: `music.resolved_name`,
  `music.resolved_artist` (text, `TELEMETRY_RECORD_TEXT` only),
  `music.resolved_type`, `music.would_media_type`, `music.station` (text),
  `music.pick_kind`.

Since M43 each row carries `bp_trigger` (the blueprint's trigger id) and,
for a hand-off, `handoff`: `planned` when the trigger is one blueprint
change 16 may hand straight to Kronk (`album`, `track`, `artist`, `radio`,
`playlist`) and the blueprint neither played nor looked up a playlist,
else `other` (loose, catch-all, a failed play, an unowned playlist). The
summary reports `blueprint_then_kronk:planned` and
`blueprint_then_kronk:other` beside the combined bucket, because the two
take different routes (`music_stages.handoff_kind`). On the Kronk path the
LLM stages are named by agent, so a bench after M43 shows
`llm_music_round_1` where one before shows `llm_home_round_1`; no tool
joins the two benches by row (join the JSON files on `id`).

The M11 shadow (retired in M61) wrote one record per utterance: a
music-agent turn that returns candidates and then picks makes two `/music`
calls, and the pick (`MusicRequest.pick`) was not shadowed. Its spans
(`music.decide`, `music.shadow`) stay excluded from the stages, for traces
recorded before the M61 deploy.

A music run is a voice run in tier `blueprint` or `blueprint_then_kronk`,
or a `kronk` run whose joined trace has `tool.play_music`. Playback control
is out.

## The stages

Each run's row, in time order, with the start offset from end of speech and
the duration (ms):

| Stage | From |
|---|---|
| `listen`, `transcribe` | `voice.stt.listen`, `voice.stt.transcribe` |
| `ha_intent_before_blueprint` | intent start → `blueprint.run` start (blueprint path) |
| `blueprint_attempt` | `blueprint.run` start → `bp.handoff_kronk` (album and radio hand-offs, where the blueprint played first) |
| `ha_intent_before_handoff` / `ha_intent_before_kronk` | intent start → Kronk's `pipeline.*` start, less `blueprint_attempt` |
| `routing` | `routing.decide` |
| `llm_<agent>_round_N` | `llm.*` by agent (its `agent.*` parent: `llm_coordinator_round_1` and the delegated `llm_home_round_1` are separate), with tokens, llama.cpp's figures and `lock_wait_ms` (inside the round, not added); `llm_round_any` is every call |
| `tool.<name>` | the orchestrator's tool spans |
| `music.genre_plan`, `music.resolve`, `music.pandora_station` | tool service |
| `ma_searches` | first to last `ma.command` under those three (count, longest); the M11 shadow's after the reply are excluded |
| `play_call` | `ha.call_service` `play_media` (Kronk) or `ha.music_assistant.play_media` (blueprint) |
| `verify` | `music.play_verified` (contains `play_call`: do not add the two) or `bp.wait` (0 ms: `music_assistant.play_media` returns after the player has changed, so the blueprint's time is in `play_call`) |
| `verify_lag` | verify end minus the `play_media` call's end (Kronk path): the poll's own time. Before M44 step 2 the poll slept a second before its first read, so this read p50 1,003 / p90 1,004 ms on production (2026-11-17 to 11-28, n 20). Since then the first read runs as soon as the call returns and the next every `verify.poll_s` (0.25 s), so a player already playing reads about 0 ms and one that starts later reads within 0.25 s of starting |

Then end of speech to `playing` with its source, and the verdict. A Kronk
root's end is never a stage end (a joined root ran 607 s while its
blueprint span ended at 7 s); `kronk_root_end_from_speech_ms` is a
cross-check only.

## Running it

The report, over any date range, production or dev. Tempo only; writes only
the files it is given:

```bash
python3 scripts/music_stages.py report --since 2026-11-17 --until 2026-11-28 \
    --out docs/bench/music_stages_<date>_prod-baseline.json \
    --summary docs/bench/music_stages_<date>_prod-baseline.md
```

Runs recorded before the M42 tracer get the `verifier` / `bp_wait` figure
and, for the verdict, the proxy: whether the run was corrected
(`voice.corrected_by`). Runs the tracer measured live carry its figures and
verdict, and the report uses them. Summary: count, p50, p90 (nearest rank)
per stage and path, the playing figure by source, llama.cpp prompt and
decode figures, the verdicts or the proxy, runs with no figure by reason.

The dev bench, music playing or not (about 103 rows at 6 to 8 s):

```bash
python3 scripts/music_stages.py bench [--no-area-room "Basement Theater"] \
    --out docs/bench/music_stages_<date>_dev-baseline.json \
    --summary docs/bench/music_stages_<date>_dev-baseline.md
```

`--no-area-room <room>` (M43) appends " in the <room>" to a row with no
`origin.area` that names no player or room; unset, such a row goes bare
(M42's behaviour; dev's default player, the office satellite, was
unavailable for 51 of M42's 100 rows). M43's benches pass "Basement
Theater", the HA area of `media_player.home_assistant_voice_0ab117`. The
summary reports rows by their corpus origin area (`by_origin_area`), so
office rows, which keep their area, are read apart.

It posts each corpus row whose `expect.tool` is `play_music` to
`/dev/voice/api/chat`, one at a time, as a stand-in for the blueprint
hand-off's text (the row's text plus " in the <origin.area>" when the area
is set and the sentence names no player or room; no device id). Rows with
a history or tagged `needs-context` / `url` are skipped and named. It uses
`voice_replay.py`'s target, dry-run gate, player snapshot and request
evidence. Before every row: dry run on, no assist satellite busy
(`unavailable` is not busy), and no production Kronk `pipeline.*` span in
Tempo in the last five minutes; a Music Assistant player that is playing
does not close the gate (dry run, nothing goes to a speaker; Drew,
2026-12-04), and the players playing at the start are in the result's
`meta.ma_playing_at_start`; a closed gate is waited on up to `--gate-wait`
(600 s), then the run stops. After the run, rows that overlapped a
production span are flagged (`overlapped_production`), not retried. A Music
Assistant player that starts, stops or pauses during the run stops it; a
playing player's next track does not (`voice_replay.snapshot_diff`). Bench stages:
routing, LLM rounds with lock wait, tools, the music steps, MA searches.
The verdict reads the `music.dry_run` span, not the reply sentence (titles
holding " by " break a parse). It is not `pipeline_bench.sh` and clears no
history.

## Panels

On the Music dashboard (`telemetry/grafana/build_dashboards.py`),
production services only: end of speech to `playing` p50 / p90 by path,
llama.cpp prompt ms and decode ms p50 / p90 (`llama.prompt_ms` and
`llama.predicted_ms` are written as integer ms: Tempo 3.1.1's
`quantile_over_time` returns no series for a float attribute), played against asked over
time, and music runs with no playing figure by reason.

## Limits

- The player-state figure needs the tracer's websocket up from before the
  play call: after a restart or a drop, backfilled runs get the verifier
  figure only.
- HA's `state_changed` time is when HA saw the change, not when sound
  left the speaker.
- Media position is not part of the playing rule (the blueprint's wait has
  it; `state_changed` does not carry it reliably). A same item restarted
  reads as no change.
- The verdict compares words, not identity: a title made of common words
  that happen to be in the sentence passes, and a misspelled transcript
  fails a right pick: "destiny waving" against the album "Destiny Waiving"
  reads `none`, a suspected wrong success that isn't.
- The bench's Tempo gate lags: a production trace is searchable 30 to 90 s
  after it ends, so the gate cannot see a request that started in the last
  minute; the overlap flag after the run catches it.
- Pre-M42 runs: a same-item verify reads `started` at the timeout; the
  report flags a verify that ended 8 s or more after its `play_media` call
  returned (`suspect_same_item`). The deadline starts there, so a slow
  call alone is not flagged.

## Blog hooks

- Measuring the latency a person hears: end of speech to the speaker's own
  state change, joined across Home Assistant, a blueprint and an agent
  loop, from telemetry nobody designed for it.
- The token counts that vanished: asking LiteLLM for `include_usage` moved
  llama.cpp's timings onto a chunk the proxy throws away, and dropping the
  option brought them back on the finish chunk.
- A verify loop that sleeps first: the poll that made every play look a
  second slower than it was, found by timing the same event two ways.
- "Did it play what I asked?" as a word check, and why radio, playlists
  and genres can't be checked from the player's state at all.
