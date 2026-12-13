# M57 promotion checks

Item: `/pages` lists every Kronk page from one registry, plus Home
Assistant, Music Assistant, Grafana and the dev copies, and every page
links back to it.

Tag `item-M57` on d8e9fb9 (build 82e6287, fix round 1 d8e9fb9). Deployed
2026-12-13 with `scripts/deploy_tag.sh deploy item-M57`. Tier 2: build,
one test, one fix round; the fix stayed inside its findings, so the
coordinator read its diff against the ruling (no fresh test).

## Checks (coordinator, 2026-12-13)

- **Fix diff against the ruling:** `kronk.css` `header { flex-wrap:
  wrap }`; six pages' `/static/` stylesheet and script links made
  relative; two tests and one pinned test updated. Nothing else.
- **Suite on the tagged tree:** `9462 passed, 3 skipped, 65 xfailed, 6
  warnings in 236.63s (0:03:56)`.
- **Deploy plan:** no pin changed between `item-M56` and `item-M57`
  (compose, litellm, searxng, nginx, lockfiles: empty diff). Live config
  diffs are the known ones (prod devops prompt, music.yaml; no prod
  `prompts/music.md`).
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production:** `/pages` 200, `/api/pages` 200; every registry
  page (`/`, `/pages`, `/services`, `/agents`, `/resources`,
  `/performance`, `/solar`, `/work`, `/shopping_list`, `/settings`) 200
  with exactly one `hub-link` to `pages`; Home Assistant :8123, Music
  Assistant :8095, Grafana :3000 200; `/static/kronk.css` serves the
  wrap rule. `/voice/api/chat` and `/api/chat` "What day is it today?" →
  "Today is Sunday, December 13, 2026." both.
- Phone width on production is not re-measured: the fix measured it on
  dev from the same files (`docs/sprint/M57-fix1.md`). A phone that had
  a page open before the deploy may keep the old `kronk.css` until it
  revalidates (no `Cache-Control` on `/static/`; fix report note).

## Testing cost

Build 13 min; test one round (found one blocker that happens: `/solar`
scrolled sideways on a phone); fix round 1 (fixed it, and the two notes
ruled in). No retest (tier 2, fix inside its findings).

## Left over

- Pages under `/dev/` still make their data calls absolute (chat's
  `/message`, `/history`, `/files`, `/api/status`; `/api/solar/...`,
  `/api/metrics`, `/api/shopping_list`, `/probe/ollama-ps`), so a dev
  page reads, and the dev chat page writes, production. Extends leftover
  #105.
- `/static/` answers without `Cache-Control`; a CSS change can sit stale
  on a phone after a deploy.
