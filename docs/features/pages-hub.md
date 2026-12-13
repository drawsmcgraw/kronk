# Feature: /pages, the pages hub

**Shipped:** work item M57 (2026-12-13 build). **Origin:** Drew, 2026-12-13:
"there are a lot of pages on kronk now. I need a single plane to go to see
all of them." Criteria and evidence: `docs/sprint/M57-criteria.md`,
`M57-build.md`.

## What it does

`/pages` (and `/dev/pages`) lists, top to bottom:

1. **Kronk pages**: every page the orchestrator serves, with its path and
   one line on what it is for. Links are relative, so on `/dev/pages` they
   open the dev copies.
2. **Apps on their own ports**: Home Assistant (:8123), Music Assistant
   (:8095) and Grafana (:3000), linked on the host the browser used
   (`location.hostname` plus the port), so the same link works from the LAN
   name or the IP.
3. **Dev copies** (on production) or **Production copies** (on dev): the
   other instance's copy of each page, set apart as a row of small links.
   The dev copies answer 502 while the dev pair is stopped.

Every page carries one `pages` link in its header, right after its title.
Its href is the relative `pages`, so the browser resolves it against the
page's own URL: `/services` goes to `/pages`, `/dev/services` to
`/dev/pages`, and the chat page (`/` or `/dev/`) the same way. No page
needs to know which instance it is on. The chat page's old `solar` and
`performance` links were replaced by this one link.

No health or status here; that is `/services`.

## The registry: the one place a page is named

`orchestrator/pages_api.py` holds two lists:

- `PAGES`: path, icon, title, one line, for every HTML route.
- `SERVICES`: name, icon, port, one line, for the three outside apps.

`GET /api/pages` serves both plus `dev_prefix` (`/dev`, where nginx's
`location /dev/` serves the dev pair). The hub renders only from it, and
`/services` renders its Pages and Companion apps sections from it too,
keeping only the health probes (keyed by page path and app port). Nothing
else names a page for navigation.

`tests/test_m57_pages_hub.py` reads the HTML routes from the FastAPI app
itself (any GET route with an `HTMLResponse` response class, or whose
endpoint reads an `.html` file or builds an `HTMLResponse`) and fails when
one is missing from `PAGES` or `PAGES` names a path no route serves. It
also checks that every file in `orchestrator/static/*.html` carries exactly
one hub link right after its header title.

## Adding a page

1. The route in the orchestrator (`main.py` or a router module) and the
   file in `orchestrator/static/`.
2. One `Page(...)` line in `pages_api.PAGES`.
3. In the page's `<header>`, right after the `<h1>`:
   `<a class="hub-link" href="pages">pages</a>` (styled by `kronk.css`).
4. If the page has a health probe worth a dot on `/services`, add its path
   to `PAGE_PROBES` in `services.html`.

Skip step 2 or 3 and `./scripts/run_tests.sh` says so.

## Blog hooks

- The test that keeps a list honest: the page list is checked against the
  app's own routes, not against a second list, so the next page cannot be
  forgotten. And the test that proves the test bites: it adds a page and
  expects the failure.
- One relative href, two instances: `href="pages"` lets the browser do the
  instance routing that nginx's `/dev/` prefix would otherwise force every
  page to know about.
- The second list nobody counted: the order said nothing lists every page,
  but `/services` held its own page list; tenet 8 folded it into the
  registry.
