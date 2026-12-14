# M62 promotion checks

Item: an agent the coordinator delegated to can hand an ask its tools
cannot do back to the coordinator with a note, once per request, and the
coordinator picks again (`escalate`, reused, on delegated runs; music and
artist_check excluded; the agent that handed back is not asked again in
that request).

Tag `item-M62` on b370b85 (build 4edf394, report d8a76ba, test 460969e,
rulings). Deployed 2026-12-14 with `scripts/deploy_tag.sh deploy
item-M62`. Tier 3: design review (`M62-review.md`), build, test (passes,
no blocker). No fix round.

## Checks (coordinator, 2026-12-14)

- **Suite on the tagged tree:** `9496 passed, 3 skipped, 33 xfailed, 6
  warnings in 236.00s (0:03:56)`. The first run failed one test,
  `tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict`
  (`assert ['M62-e2e.md'] == []`): the test report had a verdict table but
  no line in the form the work export reads. The coordinator added
  `**Verdict: ITEM PASSES.**` to `M62-e2e.md` (b370b85, doc only, as for
  M58-step2), and the suite passed on the rerun.
- **Deploy plan:** `production live config against item-M62's schema:
  valid`. The shipped-defaults diff against the production live files is
  information only and predates M62. Kronk containers only; HA and MA not
  touched.
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production:** `HANDBACK_RESULT_TEXT` present in
  `kronk-orchestrator-1:/app/agents.py`. "how hot is the hot tub right
  now" on `/voice/api/chat` → "The hot tub is currently online and the
  water temperature is 101.0°F." (rid `4bb2971a`), on `/api/chat` → "The
  hot tub is currently 101°F." (rid `9c6a719d`): both went coordinator →
  `ask_home`, the run now offered the hand-back, with no hand-back.
  No hand-back was sent on production: the asks that hand back on dev
  (a volume percentage, the mirror config) reach real devices there.
  The hand-back itself was seen live three times on dev (`M62-e2e.md`).

## Testing cost

Review 1 (6.1 min). Build 1, with the before replay. Test rounds 1 (about
20 min): 25 requests to dev by hand, a 35-row replay against the before
replay (20 rows run both times, all the same status; 0 hand-backs),
latency within +0.3 s, the Tempo query. Of its findings, N1 (the
coordinator's reasoning spoken on voice, 2 of 59) happens in ordinary use
but is not M62's; nothing in M62 needed a fix. Fix rounds 0.

## Left over

- Coordinator: the N1 and N4 leftovers (`M62-criteria.md`, "Rulings on
  the test").
- M61-step2 tests the live play hand-back from home with its real trigger
  (R5).

No escape recorded.
