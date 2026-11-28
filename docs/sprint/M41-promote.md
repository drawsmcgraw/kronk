# M41 promotion checks

Coordinator, 2026-11-27. Tag `item-M41` (build `ec00106`, the test's
PASSES). A host script and `work.py`; nothing in a container changed, so
no deploy: the scripts run from the working tree.

| Check | Result |
| :-- | :-- |
| Suite on the tagged tree | see the commit that carries this file (run before the tag) |
| Criterion 7: WORKFLOW.md "Clearing the coordinator between items" against what was built | matches: when to arm, `arm`'s refusals (off, item under way, no startable item, next waits on Drew, escape watch, six a day, agent working, outside herdr, a file already there), the unit's 15-minute wait for an idle pane with an empty input line, the new-session check, `RESUME_PROMPT`, on/off and `cancel`, what a push means |
| The handoff in the live database | off: `work.py handoff` gives `"on": false`, `resume` prints "== Handoff …: off; last fired never; no handoff armed" |
| Units and workspaces | `systemctl --user list-units --all 'kronk-coord-handoff*'`: 0 loaded units; herdr: only `kronk-claude` |

Drew turns it on: `python3 scripts/work.py handoff on`.

Testing cost: one build (with its live probe of `/clear` through herdr
and the full loop), one test (`M41-e2e.md`, PASSES: the loop live, a
typed draft held off for 15 minutes, a faint suggestion let through), no
fix round. Leftover #111: a first `cancel` of a handoff not yet fired
exits 1 and keeps the file.
