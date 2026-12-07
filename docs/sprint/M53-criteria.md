# M53 pass criteria: the patch run does not decline on its own replay's noise, and says why when it declines

Source: Drew, 2026-12-07, on the push "Kronk upgrade: this month's patch
run applied nothing" and the investigation
`docs/incidents/INVESTIGATION_2026-12-07_patch_run_declines.md`
(decision #160): "Add the fix to the queue, then run the update" (the
update: `scripts/upgrade_minor.sh --ignore-month` once this item is
promoted).

Handoff line: the patch run's replay claims every kronk-dev run it starts,
its player guard ignores a player going unavailable or coming back, and a
month with nothing applied names each night's cause.

Plan doc: this file. **Tier 1** (tooling: `scripts/voice_replay.py` and
`scripts/upgrades.py`; no request to production runs through either, no
image carries them). Small item: no design review, no test agent by
default.

## What the premise check found (coordinator, 2026-12-07)

All of it is in the investigation doc. In short:

- **Cause 1, house busy (12-01 to 12-04, 12-06).** `voice_replay.py`
  records one `pipeline_run_id` per executed row: the earliest run in
  HA's `assist_pipeline/pipeline_debug/list` at or after the row's
  `run-start` timestamp (:1066-1071). Some rows start more than one
  `kronk-dev` run. `upgrades.py` `_own_runs()` (:1685) claims only the
  rows' `pipeline_run_id`s; `_held_not_ours()` (:1305) then counts any
  held run that is neither claimed nor in HA's debug list (the last 10 per
  pipeline) as the household's. 12-07: the tracer held 28 runs, all
  `kronk-dev`; 6 were no row's `pipeline_run_id`. Nobody spoke in any
  window (voice-run record).
- **Cause 2, player guard (12-05, 12-07).** `snapshot_diff()` (:189)
  counts any change of any `media_player`: `media_player.xbr_49x800d`
  `unavailable` → `off`; `media_player.sonos_move_derp_2` `idle` →
  `unavailable`.
- **Cause 3, the notice.** `_replay()` puts `r.tail(200)` (the replay's
  last stderr line) in the decline reason, not the replay's
  `meta.stopped`; `month_ended_empty()` (:3140) is given only the last
  night's reason. The six nights before logged "no notice".

## Scope

1. **The replay claims every run it starts.** For each executed row,
   `voice_replay.py` records every `kronk-dev` (target pipeline) run in
   the debug list whose timestamp is at or after the row's `run-start`
   and which no earlier row claimed, as `pipeline_run_ids` (a list).
   `pipeline_run_id` stays (the first, as today) so nothing that reads it
   changes. `upgrades.py` `_own_runs()` claims every id in
   `pipeline_run_ids` (falling back to `pipeline_run_id` for a row
   without the list).
2. **The guard ignores availability changes.** `snapshot_diff()` does not
   count a change where the state before or after is `unavailable` or
   `unknown`, unless the state after is active (playing or buffering:
   the module's `ACTIVE_STATES`). Every other change counts as today. The
   replay prints the change it set aside (one line), so it is visible.
   Applies to every use of `snapshot_diff()` (before a row against the
   baseline, after a row, the history path, the end of the run).
3. **The decline reason is the stop reason.** When the replay exits 3,
   `_replay()` reads `meta.stopped` from the replay's JSON and puts that
   in the reason; `r.tail()` only when the JSON has none.
4. **A month with nothing applied names each night's cause.** Each
   declined or not-started night's reason is kept in the month's record
   (date and one line, cut to about 120 characters). The month-end
   notice (`month_ended_empty()`) lists them, one per night, oldest first,
   within the body's existing cut. Nothing else about when notices are
   sent changes (one notice per month of declines stays).
5. **Docs.** `docs/features/upgrade-cadence.md`: the three behaviours in
   a sentence each. `docs/features/voice-regression-corpus.md` (or
   wherever the replay's player guard is described): availability
   changes are set aside. The investigation doc gets a "Fixed by M53"
   line.

Out of scope: voice_tracer (no change to its state file or the
container); the house check's other parts; HA's 10-run debug list;
`max_attempts`; why a row starts more than one run (it is the dev path's
behaviour, not a fault of the patch run); running the patch run (the
coordinator runs it after promotion, Drew's order).

## Decisions (coordinator)

- Claim by the replay, not by a wait: waiting out the tracer's
  correction window before the house check would also work, but it adds
  minutes and still guesses. The replay sees each run as it happens.
- Runs are claimed per row in time order, so a run is claimed once; the
  target pipeline is `kronk-dev` and nothing else uses it during a
  replay.
- An availability change is set aside, not retried: retrying on it
  (the existing `REPLAY_RETRIES` path) would still decline on a speaker
  that stays off the network.
- An `unavailable` → `playing` change still stops the replay: it cannot
  tell a player coming back mid-song from one the replay started.

## Pass criteria

1. **Tests**, each failing on today's code: `snapshot_diff()` sets aside
   `idle`→`unavailable`, `unavailable`→`off`, `unknown`→`idle`, and still
   reports `unavailable`→`playing`, `idle`→`playing`, `playing`→`paused`;
   a replay row whose debug list shows three new runs records all three
   in `pipeline_run_ids` and the next row does not claim them again;
   `_own_runs()` takes the list; `house_busy()` with held ids that are
   all in the rows' lists reports no busy reason; a replay exit 3 reason
   quotes `meta.stopped`; a month of seven declines sends one notice
   whose body lists seven dated causes. Existing upgrade and replay tests
   pass. Suite passes.
2. **The build's live check (the premise), on dev, once:** run
   `python3 scripts/voice_replay.py --label m53-check` (dry-run; check
   `MUSIC_DRY_RUN=1` first; about 3 minutes; it runs while players play,
   and an availability change now does not stop it). Then compare the
   run ids the tracer logged as `(kronk-dev)` during that window
   (`docker logs kronk-voice_tracer-1`, read only) with the union of the
   rows' `pipeline_run_ids`: every tracer run is claimed. Report the
   counts (tracer runs, claimed, unclaimed: 0) and any availability
   change the replay set aside. If the run is stopped by a real player
   change, say so and stop; do not re-run more than once.
3. **The build's dry run of the patch run:** `scripts/upgrade_minor.sh
   --dry-run` (changes nothing) completes and its house check reports
   no held run as the household's when the replay's runs are still held.
   If the dry run takes no baseline, say what it does show.
4. **Live, at promotion (coordinator):** Drew's order: `scripts/
   upgrade_minor.sh --dry-run`; then **research every version it would
   apply** (Drew, 2026-12-07: "research the versions we're upgrading to
   before upgrading. Make sure we're not about to install something
   infected with malware or is part of a supply chain attack"): for each,
   the project's release notes and repository, the OSV / GitHub advisory
   databases, and any report of a compromised, yanked or hijacked
   release or maintainer account; written to
   `docs/upgrades/2026-12-07-vetting.md`. Any version with a finding is
   held back (not applied) and named to Drew. Then name to Drew any HA
   restart or production redeploy the run plans, then `scripts/
   upgrade_minor.sh --ignore-month`. The run takes its baseline and starts its
   components (whatever each one's outcome), or declines with a reason
   that is a real one (a person, a playing player), quoted.
5. **Docs** as scope 5.

## Testing

Tier 1: no test agent. Criteria 2 and 3 and the suite are the test.

## Expected latency

None in the voice path. The replay makes one extra read of the debug
list per row it already reads (it reuses the same call).
