# M44 step 1 fix round 1: the revert

Fix agent, 2026-11-28. Orders: `docs/sprint/M44-criteria.md`, "Rulings on
the test". Findings: `docs/sprint/M44-e2e.md`. Nothing was rebuilt or
restarted; the dev pair still runs `a62d328` until the coordinator
rebuilds it.

Commits, in order:

| Commit | What |
|---|---|
| `86eed2f` | `git revert --no-edit a62d328`: code, tests, `config/tuning.yaml`, the paragraphs in `docs/features/config-directory.md` and `docs/features/voice-music-control.md` |
| `264db7f` | `M44-e2e.md`: the verdict line in a form the work exporter reads (outside the rulings; below) |
| `b2237b5` | `docs/features/voice-music-control.md`: one paragraph in "One music path" on what was tried, the figures, and why it was reverted |
| this file | Fix report |

## The revert

Applied cleanly: 9 files changed, 10 insertions, 414 deletions;
`tests/test_m44_thinking.py` deleted.

## The check

```
$ git diff item-M43 -- orchestrator config tests tool_service
$ git diff item-M43 -- orchestrator config tests tool_service | wc -l
0
```

Empty: every path the build touched equals item-M43's.

## Outside the rulings: the test report's verdict line

The first suite run after the revert failed:

```
FAILED tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict
= 1 failed, 8900 passed, 3 skipped, 62 xfailed, 6 warnings in 231.48s (0:03:51) =
E       AssertionError: assert ['M44-e2e.md'] == []
```

It fails at `40aae62` too, before any change of this round. `M44-e2e.md`
wrote `**Verdict: FAIL. Do not promote.**`, which matches none of
`scripts/work_export.py` `VERDICT_FORMS`. `264db7f` changes it to
`**Verdict: ITEM FAILS.** Do not promote.`; nothing else in the report
moved. The same fix was made to `M43-e2e.md` in M43 fix round 1
(`f588073`). While uncommitted, the change also failed
`tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`
(that test imports at `HEAD` and reads the working tree); committed, it
passes.

## The suite

`./scripts/run_tests.sh` after `b2237b5`:

```
===== 8901 passed, 3 skipped, 62 xfailed, 6 warnings in 231.96s (0:03:51) ======
```
