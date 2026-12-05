# M48 promotion: a calendar question about the magic mirror reaches devops; /ops/exec masks secrets and says when it cuts

Coordinator, 2026-12-05. Tag `item-M48` at `c2d988f`, deployed about
20:40 UTC.

## What shipped

- `ask_devops`'s description (the coordinator's menu) names the mirror's
  `config.js` and module settings such as the calendar, and diagnosing
  why the mirror or a module shows the wrong thing or misses something
  (`bf1727a`; round 1 `7951860`). No routing rule (rulings on the design
  review).
- `/ops/exec` masks secrets before output leaves tool_service
  (`ops.mask_secrets`), caps output at 20,000 characters (was 8,000, cut
  silently), cuts at a line and says so with the reads that get the rest
  (`ops.cap_output`); the audit line records `masked` (`cf1e3db`).
- Docs: `docs/plans/MAGICMIRROR_PLAN.md` (the cap, the mark, the masking
  and its known gaps, the description).

## Checks

- Suite on `c2d988f`: `9131 passed, 3 skipped, 64 xfailed, 6 warnings in
  233.89s`.
- Build (`M48-build.md`), dev, ask_devops of 5: incident sentence 0 → 2
  (round 1) → 4 (round 2); "Check the calendar config…" 0 → 5; "The
  magic mirror calendar is missing a calendar…" 2 → 5; "Can you read the
  magic mirror's config file?…" 5 → 5 (remote_exec 2 → 5). "please
  upgrade the mirror to the latest version": ask_home 10 of 10 before
  and after.
- Test (`M48-e2e.md`, ITEM PASSES): untried mirror wording reached devops
  each time (F1 aside); non-mirror requests unchanged; masking on
  journalctl, git diff and pm2-shaped text; the cap's mark and its
  `head | tail` read give exactly the rest; voice replay `m48-post`
  against `m46-post`: no route or rule changed, no new failure.
- Quiet-house check: no satellite busy, no orchestrator request in the
  five minutes before. `deploy_tag.sh deploy item-M48`: `/api/status`
  and the `/api/chat` shim ok. Both production shims, "what is two plus
  two": `/voice/api/chat` 200 in 0.57 s, `/api/chat` 200 in 0.13 s.
- Production, read-only on the Pi through `/ops/exec`: `cat
  config/config.js`: exit 0, 481 lines whole, no mark,
  `private-[masked]` 3 times, 0 unmasked `private-` tokens, 8 values
  masked (audit `masked: 8`, `out_len` 18198). `journalctl -n 3000`:
  cut with "[output cut: showing lines 1-93 of 3000 (19,935 of 618,640
  characters). …]". (`journalctl --user` on the Pi is empty.)
- Production, the incident sentence once through `/api/chat`: rule
  `messy` → coordinator → `ask_devops`; devops ran `remote_exec` 3 times
  (`ps aux | grep calendar`, `systemctl status | grep -i calendar`,
  `journalctl -u magicmirror -n 50 --since "1 hour ago"`) and answered
  "The system logs and process checks do not show any active services
  for the calendar widget. I cannot verify the specific configuration of
  the 'family' calendar feed…" in 14.5 s. It reached devops, as the
  item ruled, but devops did not open `config.js`: its prompt
  (`kronk-config/prod/prompts/devops.md`) names the host and status
  commands, not where MagicMirror lives or that module settings are in
  `config/config.js`. Follow-up item M49.

## Rulings at promotion

- F1 (a messy "what modules does the magic mirror run" to ask_assistant,
  invented answer): leftover #147, not this item's.
- The masking's gaps the test found (a Bearer header, `siteKey`, a bare
  token, the audit line's command text): documented in
  `MAGICMIRROR_PLAN.md`; the real `config.js` holds none of them.

## Testing cost

Design review 1 (replaced the routing rule with the menu description;
saved a regression on mixed requests). Build 2 rounds (round 1 missed the
gate on one sentence). Test 1. No fix round. Escapes: none.
