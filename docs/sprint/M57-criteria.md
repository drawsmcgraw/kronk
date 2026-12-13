# M57 pass criteria: one page lists every Kronk page, and every page links back to it

Source: Drew, 2026-12-13: "there are a lot of pages on kronk now. I need a
single plane to go to see all of them."

Handoff line: `/pages` lists every Kronk page with what it is for, plus
Home Assistant, Music Assistant, Grafana and the dev copies, and every
page links back to it.

Plan doc: this file. **Tier 2**: a page on production, no pipeline,
routing, shim or agent-loop change. Not large: no design review. One
build agent, one test agent, one fix round by default.

## What exists (coordinator, 2026-12-13)

Nine HTML pages, served by the orchestrator (`orchestrator/main.py:139-154`,
`:1521`; `orchestrator/settings_api.py:92`): `/` (chat), `/services`,
`/agents`, `/resources`, `/performance`, `/solar`, `/work`,
`/shopping_list`, `/settings`. Each has a dev copy under `/dev/` (nginx
`location /dev/`). Home Assistant (:8123), Music Assistant (:8095) and
Grafana (:3000) run on their own ports. The chat page links to two pages,
`/solar` and `/performance` (`orchestrator/static/index.html:449-450`);
nothing lists them all.

## Scope

1. **One registry.** One list in the orchestrator holds every page: path,
   title, one line on what it is for. It is the only place a page is
   named for navigation (tenet 8).
2. **`/pages`.** Served from the registry: every Kronk page with its line;
   Home Assistant, Music Assistant and Grafana, linked on the host the
   browser used (`location.hostname` and the service's port); and the
   dev copy of each page, set apart. Same look as the other pages
   (`kronk.css`), readable on a phone.
3. **Back to the hub.** Every page carries one link to `/pages` in its
   header, in the same place on each. On a dev page the link goes to
   `/dev/pages`. The chat page's two links become one link to `/pages`.
4. **A new page cannot be missed.** A test lists every HTML route the
   orchestrator serves and fails when one is not in the registry, so the
   next page (M58's `/ai-artists`) lands in the hub or the suite says so.

## Out of scope

- Restyling the pages beyond the one header link.
- Authentication or hiding pages; `/settings` keeps its own passphrase.
- Health or status on the hub (that is `/services`).

## Decisions (coordinator)

- Registry: a Python list in the orchestrator (the build picks the
  module), also served as `GET /api/pages` for the page's script.
- The ports of HA, MA and Grafana come from the registry, not hard-coded
  in the HTML.

## Pass criteria

1. **Unit.** `/pages` and `/dev/pages` answer 200 and list every registry
   entry; the route test fails when an HTML route is missing from the
   registry (shown by a test that adds one).
2. **Every page links back.** For each of the nine pages, production and
   dev: the header holds a link to its instance's `/pages`.
3. **Live on dev** (test agent): open each page on `/dev/`, follow its hub
   link, follow every link on `/dev/pages`; none 404s. Phone width: no
   horizontal scroll on `/pages`.
4. **Docs.** A short feature doc (`docs/features/pages-hub.md`) with a
   Blog hooks section; README's page list points to `/pages`.
5. **Suite.** `./scripts/run_tests.sh` passes.

After promotion, on production: `/pages` answers, and every link on it
opens.

## Build ruling (coordinator, 2026-12-13)

- `/services`' own page and app lists moved onto the registry (build
  report, "Beyond the order"): in scope. Scope 1 says the registry is the
  only place a page is named (tenet 8).

## Test rulings (coordinator, 2026-12-13, on `docs/sprint/M57-test.md`)

- **Blocker 1, upheld.** `/solar` at 360 to 390 px scrolls to 414 px once
  the hub link is in its header; production does not scroll today. A
  phone in portrait is ordinary use. Fix round 1: the header link must
  not widen any page's header past the viewport at 360 px.
- **Note, `/performance` header 384 at 375 px: in the same round.** Same
  cause, same fix; the page's table overflow is pre-existing and out of
  scope.
- **Note, six pages link `/static/kronk.css` absolute: in the same
  round.** Under `/dev/` they load production's stylesheet, so the fix
  cannot be seen on dev before it ships. Make them relative, as the other
  pages are.
- `/resources`' table overflow, card order on `/services`: no action.
- After the fix (tier 2): the coordinator reads the diff against this
  ruling and the suite's result; the fix agent measures the headers at
  360 and 375 px on dev itself, since this is the fix's own check.
