# M37 promotion checks

Coordinator, 2026-11-27 19:58 to 20:14 EST. Tag `item-M37` at `44b4afe`
(build `c2459a2`, the test's PASSES). Dev checks before the tag;
production after `scripts/deploy_tag.sh deploy item-M37`.

| Check | Result |
| :-- | :-- |
| Suite on the tagged tree | `8616 passed, 3 skipped, 62 xfailed` |
| Silent replay (criterion 4) | `m37-pre` stopped at row 102 (a TV changed state); in those 102 rows no status changed. The other 64 rows against `m36-post`: one change, `m19-what-happens-if-i-ask-kronk-to-pause` xpass to xfail, a row marked as failing on the model 2 of 18. The one fail, `inc-1119-get-a-grit-aerosmith-basement`, is HA's sentence-trigger reading, as in every replay since M36 |
| `pipeline_bench.sh` on dev (criterion 5), 3 reps, `m37-pre-dev` against `m37-post-dev` | every prompt answered; medians: direct_long 1.40 / 1.56, direct_short 0.85 / 0.63, research_bios 14.10 / 12.65, shim_timezone 1.14 / 1.48, shim_weather 6.02 / 7.74 (post range 2.36 to 10.61), shopping_list 7.68 / 7.17, weather_now 6.79 / 6.75, weather_umbrella 2.19 / 2.76 s. Within noise; the battery sends no history and no minute gaps, so it does not exercise the change |
| `deploy_tag.sh` | `/api/status` and the `/api/chat` shim ok; six containers on `item-M37`; HA and MA not touched |
| Time and date, production, 20:08 EST | `/api/chat`: "It is 8:08 PM EST.", "Tomorrow's date is Saturday, November 28, 2026."; `/voice/api/chat`: "The current time is 8:08 PM Eastern Standard Time.", the same date |
| Coordinator pair with history, a minute apart (criterion 7) | second request cached 2,111 of 2,132 (bar 2,072) |
| Home pairs with history, a minute apart (criterion 7) | first try interleaved with coordinator requests: 0 of 4,056 (llama.cpp `forcing full prompt re-processing`, slot picked by LRU). Clean, four requests 66 s apart: 0 (forced), then **4,035** and **4,035** of 4,056 (bar 3,996). Two of three clean pairs meet the bar; the third is the llama.cpp quirk, named not counted (ruling) |

The llama.cpp quirk on production: 3 of 5 minute-apart home pairs
tonight paid a full 4,056-token prompt eval (about 2.4 s). Not M37;
decision #110 for Drew.

Testing cost: one design review, one build, one test (`M37-e2e.md`,
PASSES), no fix round. The review and the build each found something
that happens (the weather age on the coordinator path; the no-history
case, decision #107). Coordinator's recheck of the test's finding 1
(a narrated voice reply): 0 of 10 on pre-M37 production, 0 of 10 on
M37 dev (leftover #109).
