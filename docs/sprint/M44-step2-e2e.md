# M44 step 2 end-to-end test: the play verify without a fixed one-second wait

Test agent, 2026-11-28, about 21:30 to 21:50 UTC. Build `d6bfa8b` on the
dev pair (report commit `437924b` at HEAD). Spec:
`docs/sprint/M44-step2-criteria.md`. No code changed; the suite was not run
(the coordinator's).

**Verdict: ITEM PASSES.** The loop change is what scope 1 asks for and
nothing more; the step's tests pass; `verify.poll_s` shows on dev and a bad
value is refused with file and line; five dry-run plays (three typed, one
per shim) answer word for word as their `m43-post3` rows. The one way the
earlier read could misreport a play (a player that reports `playing` before
its new title) does not show in ten days of HA history. No blocker. The
keep figure (`verify_lag` p50 under 300 ms) can only come from production.

## Setup checked

- `kronk-tool_service-dev-1` created 2026-11-28 21:29:27 UTC, healthy; its
  `/app/main.py:2045,2065` and `/app/config_loader.py:124` carry the build's
  `poll_s` lines. `kronk-orchestrator-dev-1` healthy.
- `MUSIC_DRY_RUN=1` on tool_service-dev, checked before every request.
- HA states (read only) before and after: no `media_player.*` in
  `playing`. The two PE pucks were `idle` (stale titles), the Shields
  `off`/`idle`; nothing was sent to any of them.

## Criterion 1: the loop does what scope 1 says — PASS

Diff `f7da775..d6bfa8b`, code paths: `tool_service/main.py`
`_play_verified_inner` only (+14/−3), `tool_service/config_loader.py`
`Verify.poll_s`, `config/music.yaml`. Read against scope 1:

- **First read at once.** The `await asyncio.sleep(1)` at the top of the
  loop is gone; the reads run straight after `ha_call_service` returns or
  raises, then `asyncio.sleep(min(poll_s, deadline - now))` after the
  deadline check. The clip puts the last read on the deadline.
- **Success rule unchanged.** Still `state == "playing"` and
  `_now_playing_key(state) != before[entity]`; the failure-but-playing
  warning and return are untouched.
- **Resolve miss unchanged.** The `while not (failure and
  _RESOLVE_MISS_RE.search(failure))` guard is untouched; a miss reads
  nothing.
- **Same item unchanged.** Accepted only at `now >= deadline` with
  `failure is None`, `seen["same_item"] = True`, as before.
- **Deadline unchanged.** `time() + _verify_timeout_s()`, taken after the
  call. `poll_s` is read once per play from `config_loader.current()`
  (the request's pinned config).
- **Other loops untouched.** Pause/resume/volume, skip and shuffle settle
  still `await asyncio.sleep(1)` (`test_only_the_play_verify_reads_poll_s`
  pins it).

The changed test in `tests/test_error_surfacing.py`
(`test_music_other_failure_still_polls`) now counts state reads after the
failed call instead of sleeps. Same intent; with `timeout_s: 0` the old
assertion could no longer hold, since the loop now reads once and leaves
without sleeping.

## Criterion 2: the config key validates and reloads — PASS

- `GET /dev/api/settings`, `music.yaml` row: `{"key": "verify.poll_s",
  "value": 0.25, "source": "code default", "default": 0.25, "bounds":
  {"gt": 0, "le": 2}, "type": "int | float"}`; `config_errors: []`. The
  dev live directory lacks the key and runs on the default.
- Bad value, temporary copy of `config/` in the scratchpad with
  `poll_s: 3`, `config_loader.load(<dir>)`:
  `ConfigInvalid config/music.yaml:28: verify.poll_s: Input should be less than or equal to 2 (got 3)`.
  Line 28 is the key's line.
- Shipped equals built-in: `test_shipped_poll_s_equals_the_builtin_default`
  and the older whole-model comparison pass (below).

## Criterion 3: ordinary use on dev unchanged — PASS

One chat session (`session_id: m44s2-e2e`) on `POST /dev/message`, then one
request through each dev shim. Every reply matches its `m43-post3` row
character for character.

| Path | Sent | Reply | Time | `m43-post3` row |
|---|---|---|---|---|
| `/dev/message` (track) | play The Girl with the Sun in Her Head by Orbital in the Basement Theater | Dry run: would play the track The Girl With The Sun In Her Head by Orbital on the Basement Theater speaker. Nothing was sent to the speaker. | 2.11 s | `plan-girl-with-the-sun`, same |
| `/dev/message` (album) | Play the album Daisies of the Galaxy by Eels on YouTube Music. in the Kitchen | Dry run: would play the album Daisies of the Galaxy by Eels on the Kitchen speaker. Nothing was sent to the speaker. | 1.66 s | `inc-0915-daisies-album-eels-ytm`, same |
| `/dev/message` (Pandora station) | play "groove armada" radio from pandora in the kitchen | Dry run: would play the Pandora station Groove Armada Radio on the Kitchen speaker. Nothing was sent to the speaker. | 1.38 s | `eval-play-groove-armada-radio-from-pandora-in`, same |
| `/dev/voice/api/chat` | Play the song Spirit on the Water by Bob Dylan. in the Kitchen | Dry run: would play the track Spirit On The Water by Bob Dylan on the Kitchen speaker. Nothing was sent to the speaker. | HTTP 200, 1.93 s | `inc-1128-spirit-on-the-water-kitchen`, same |
| `/dev/api/chat` | Oh, play Portishead Radio. in the Basement Theater | Dry run: would play the Pandora station Portishead Radio on the Basement Theater speaker. Nothing was sent to the speaker. | HTTP 200, 5.50 s | `eval-oh-play-portishead-radio`, same |

The chat-page plays streamed narration ("putting on …") and routed
`delegate_music` with `ok: true`. As expected, dry run never reaches the
changed loop. These plays show that everything around it is unchanged.

## Criterion 4: tests — PASS (step's files)

`./scripts/run_tests.sh -q -k "test_m44_play_verify or test_error_surfacing"`
(the script always passes `tests/`, so the selection is `-k`):

```
48 passed, 8935 deselected, 3 warnings in 2.15s
```

17 of the 48 are `tests/test_m44_play_verify.py`. They cover every case
in scope 3: no sleep before the first read; a 0.6 s start seen at 0.75 s,
not 1 s; a target that never changes ending at `timeout_s`; same item at
the deadline; no read on a resolve miss; at most 4 reads in any one-second
window per target. The warnings are the existing Pydantic class-config
deprecations in `orchestrator/main.py`. The full suite is the
coordinator's. The build report records `8918 passed, 3 skipped, 62
xfailed`.

## Criterion 5: docs — PASS

- `docs/features/voice-music-control.md`: a "play verify's cadence"
  paragraph: the cadence, why, the before-figure (p50 1,003 / p90
  1,004 ms, n 20), the read cost (33 vs 8), the rollback, and the loops
  left for later.
- `docs/features/music-measurement.md`: the `verify_lag` row carries the
  before-figure and what it should read now. The after-figure is left for
  promotion, as scope 4 says.
- `config/music.yaml`: the key's comment gives the why, the figures, the
  rollback and the bounds.

## Bounded read: can the earlier read misreport a play? (about 15 min)

Each case, what a person would have to do, and the grade:

1. **Player reports `playing` before its new title (stale-title
   transition).** `_now_playing_key` includes the state field. A player
   that is idle or paused on X and flips to `playing` while still carrying
   X's title and content id therefore counts as started. If that
   in-between write came before the new item's, the read at once would
   catch it, where the old read at 1 s probably missed it. The
   consequences are real if it happens: the reply names X
   (`orchestrator/tools.py:938` builds "now playing" from the state's
   title for tracks), and a genre pick's watcher starts from X's title,
   so at its 10 s read it would score the pick as `skipped`, with a
   false taste penalty. **Reaching it:** an ordinary play on an idle puck
   (both pucks sit idle on stale titles right now). That is enough,
   **if** MA/HA writes `playing` before the new title. **Evidence that
   it does not:** HA history, read only,
   `media_player.home_assistant_voice_0ac919_pe_01`, 2026-11-18 to 11-28:
   76 state records, 36 transitions into `playing`. 31 came with a new
   title. The 5 that kept the prior title were all resumes of the same
   track (for example 2026-11-22 20:58:45 `idle` → `playing` "Ike's Mood
   I", same `pandora://track/TR:448250`, no new-title record after it),
   never a stale title followed by the new one. The other puck had 1
   transition, with a new title. **Note**, not a blocker: not seen in
   live data. A check at promotion costs nothing: in the first real
   Kronk-path plays, does the spoken title match the resolved item?
2. **Player still on the old item when the call returns.** The read at
   once sees the same key and sets `same_item` (playing) or moves on. A
   later read sees the change. Same outcome as before, sooner. No
   effect.
3. **A call that raised (not a resolve miss).** The read at once runs
   after the failure. Old item still playing: not success, and the loop
   runs to the deadline and reports the failure, as before. MA failed but
   started: seen as started after a failure
   (`test_a_failed_call_that_plays_anyway_is_still_seen`). No effect.
4. **`buffering` or another non-`playing` state at the first read.**
   Skipped, read again 0.25 s later. A play that does start is never
   reported failed earlier than the deadline: failure only comes at
   `now >= deadline`. No effect.
5. **Two targets.** The reads run in sequence each round, and the first
   target seen started wins, as before. Each target is read at most once
   per round, so 1 / `poll_s` per target holds
   (`test_state_reads_per_target_stay_at_most_one_per_poll_s`). Reads
   against HA rise from 8 to 33 per target for a play that never starts.
   That is loopback and was accepted in the criteria. No effect.
6. **Asked for what is already playing.** Accepted at the deadline as
   before. Still 8 s, unchanged by design. No effect.

## Notes for the coordinator

- The criteria's "seen at the third check" counts one off if the read at
  once is the first check. The test asserts the time (0.75 s), which is
  what the criteria mean. The build report says the same.
- `verify.poll_s` has no row in the `tests/fixtures/m21` pins (build
  report, "Unsettled"). Your call. The new tests cover the value.
- The keep figure needs real plays. See case 1 above for the one
  thing to read beside `verify_lag` in those first plays.
