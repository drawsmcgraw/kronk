# M44 step 2 pass criteria: the play verify sees the player start without a fixed one-second wait

Source: `docs/plans/MUSIC_ONE_PATH_PLAN.md`, item M44 ("take the largest
slice Kronk controls, one change, bench before and after, keep or revert,
repeat"; "visible candidates: ... the verify poll"), and the stop rule in
`docs/sprint/M44-criteria.md`. Step 1 (reasoning off for the music agent)
failed its test and was reverted (`M44-criteria.md`, "Rulings on the
test"; `M44-e2e.md`).

Handoff line: the play verify checks the player as soon as the play call
returns and then every quarter second, which takes about 0.8 s off every
verified play.

Plan doc: this file. **Tier 2**: one tool_service function on the play
path; no routing, shim, agent loop or prompt; nothing stored. Not large by
WORKFLOW.md step 3, so no design review. One test agent; one fix round by
default.

## What the investigation found (coordinator, 2026-11-28, about 21:35 UTC)

- **The poll waits a fixed second before it looks.**
  `tool_service/main.py` `_play_verified_inner`: after
  `music_assistant.play_media` returns, the loop runs `await
  asyncio.sleep(1)` and only then reads each target's state; it repeats
  every second until `verify.timeout_s` (8 s, `config/music.yaml`).
- **The player has almost always started by the first look.** Production,
  `music_stages_2026-11-28_prod-baseline` (Kronk path, 2026-11-17 to
  11-28, n 20): `verify_lag` (verify end minus the play call's end, the
  poll's own time) p50 1,003 / p90 1,004 ms. Every verified play ended on
  the first check, one second after the call. The blueprint's own wait
  reads 0 ms for the same reason: `play_media` returns after the player
  has changed (same file, notes).
- **The dev bench cannot see it.** The dev pair runs `MUSIC_DRY_RUN=1`, so
  no play call and no verify run there; the bench has no `verify` or
  `verify_lag` row. The before-figure is production's; the after-figure
  is production's first real plays after the deploy. No real music run
  has reached production since the M43 deploy (`music_stages.py report
  --since 2026-11-28T16:38:00Z`: 0 voice runs).
- **The same fixed wait sits in three other loops** (the pause, resume and
  volume verify near `main.py:2883`, the skip verify near `:3044`, the
  shuffle settle near `:2186`). Playback control is out of this step (one
  change); named as the next candidate.

## Scope

1. In `_play_verified_inner` only: the first state check runs as soon as
   the play call returns (or fails), then every `verify.poll_s` until the
   deadline. Everything else about the loop stays: success is a target
   reaching `playing` with an item other than the one it had before the
   call; a resolve miss skips the poll; the same-item case is accepted at
   the deadline; the deadline is `verify.timeout_s`.
2. `config/music.yaml` `verify.poll_s`, default 0.25, with its comment
   (why, the figures above); `tool_service/config_loader.py` `Verify`
   gains it, validated (more than 0, at most 2; a bad value is an error
   naming file and line). Built-in default the same; the live directories
   lack the key and run on it.
3. Tests, with a fake clock and stubbed HA states (no sockets): a player
   already playing the new item when the call returns is seen with no
   sleep before the check; one that starts 0.6 s after the call is seen at
   the third check (0.5 to 0.75 s), not at 1 s; a player that never
   changes still ends at `timeout_s` with the existing failure; the
   same-item case still ends at the deadline; a resolve miss still makes
   no state read; HA state reads per second stay at most 1 / `poll_s` per
   target.
4. Docs: `docs/features/voice-music-control.md` (where the verify is
   described) and `docs/features/music-measurement.md` if it explains
   `verify_lag`: the cadence, why, the before-figure; the after-figure is
   added at promotion when real plays have produced it.

## Out of scope

- The pause, resume, volume and skip verify loops and the shuffle settle
  (the next candidate).
- `verify.timeout_s`; the success rule; anything in the blueprint, HA or
  MA.
- Anything the model does (step 1's ground; see leftover #124).

## Decisions (coordinator, 2026-11-28)

- **One change, two parts.** "Check at once" and "then every 0.25 s" are
  one change to the poll's cadence: checking at once alone would still
  leave a full second when the player starts a moment after the call
  returns. 0.25 s is four state reads a second per target for at most
  `timeout_s` (8 s): 32 reads at worst for one target, against today's 8,
  against HA's local REST API on loopback. Accepted.
- **The value lives in `config/music.yaml` `verify`,** beside `timeout_s`
  (tenet 8); rollback is `verify.poll_s: 1` in the live file and a reload,
  which restores today's cadence apart from the check at once.
- **No dev measurement.** Dry run on dev skips the play and the verify;
  making a dev play real would make sound (guard rails). The tests are
  the check before the deploy; the live figure is read after it.

## Expected latency (tenet 12)

`verify_lag` from p50 1,003 ms to under 300 ms; end of speech to playing
on the Kronk path about 0.7 to 1.0 s faster at p50. Nothing slower.

## Wall-clock waits

None in the build or test. After the deploy, the live figure waits on
household plays (Drew's spoken test #123 is one).

## Pass criteria

1. The loop does what scope 1 says: by the tests in scope 3, and by
   reading the diff (only `_play_verified_inner`, `Verify`, the shipped
   file and docs change in code paths).
2. The config key validates and reloads: `verify.poll_s` shows on
   `/dev/settings`; a bad value in a temporary config directory is refused
   with file and line; the shipped file equals the built-in default.
3. Ordinary use on dev is unchanged: with nothing playing and
   `MUSIC_DRY_RUN=1`, three typed plays (a track, an album, a station)
   answer the same dry-run replies as their rows in `m43-post3`; one
   through each dev shim path (`/dev/voice/api/chat`, `/dev/api/chat`).
   No bench run (the step cannot change a dry-run row).
4. Tests and suite: the step's tests pass; `./scripts/run_tests.sh`
   passes before the build commits.
5. Docs as in scope 4.

## At promotion (the coordinator's, named here)

- Suite on the tagged tree; tag `item-M44` (step 1 was never tagged);
  `deploy_tag.sh plan`, `deploy`; both production shim paths checked with
  a non-music request.
- No music request to production by the coordinator (sound). The first
  real plays after the deploy are read with `music_stages.py report
  --since <deploy time>`: `verify_lag` under 300 ms at p50 is the keep
  figure; recorded as a leftover until three real plays have it. If it
  does not drop, the rollback is the live `verify.poll_s: 1`, and the
  step is ruled on again.
- After that, the stop rule in `M44-criteria.md` decides whether M44
  takes the playback-control loops next or stops.
