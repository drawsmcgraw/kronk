# M57 build: the pages hub

Build agent, 2026-12-13. Criteria: `docs/sprint/M57-criteria.md`.

## What was built, file by file

- `orchestrator/pages_api.py` (new): the registry. `PAGES` (path, icon,
  title, one line) for all ten HTML routes, `SERVICES` (name, icon, port,
  one line) for Home Assistant :8123, Music Assistant :8095, Grafana :3000,
  and `DEV_PREFIX = "/dev"`. A router with `GET /pages` (reads
  `pages.html` from `STATIC_DIR`, as `settings_api` does) and
  `GET /api/pages` (`{"pages", "services", "dev_prefix"}`).
- `orchestrator/main.py`: `import pages_api` and
  `app.include_router(pages_api.router)` beside the other routers.
- `orchestrator/static/pages.html` (new): the hub. Fetches the relative
  `api/pages`; renders Kronk pages (relative links, path shown), apps on
  their own ports (`location.protocol//location.hostname:port/`, the same
  form `/services` already used), and the other instance's copies as a row
  of small dashed links: "Dev copies" on production (`/dev/...`),
  "Production copies" on dev. Header subtitle says `production` or `dev`.
  The page names no path or port of its own; all of it comes from the data.
- `orchestrator/static/kronk.css`: one `.hub-link` rule (the small bordered
  pill the chat page's old links used, as a class instead of inline styles).
- The nine pages (`index`, `services`, `agents`, `resources`,
  `performance`, `solar`, `work`, `shopping_list`, `settings`): one
  `<a class="hub-link" href="pages">pages</a>` in the header, right after
  the title (`<h1>`, or the chat page's `Kronk` name). The chat page's
  `solar` and `performance` links are gone.
- `orchestrator/static/services.html`: its hard-coded `PAGES` and `APPS`
  lists are gone. The Pages and Companion apps sections render from
  `api/pages`; what stays is `PAGE_PROBES` (path -> probe) and
  `APP_PROBES` (port -> probe), the health wiring. Cards render before the
  first `refresh()` so their dots are probed on the first pass, as before.
  See "Beyond the order" below.
- `tests/test_m57_pages_hub.py` (new): 24 tests (below).
- `tests/test_m27_work_page.py`: `test_services_lists_the_page` reads the
  registry instead of the removed `PAGES` literal (suite, below).
- `docs/features/pages-hub.md` (new): what it is, the registry, how to add
  a page, Blog hooks.
- `README.md`: the line listing the UI pages now points to `/pages`, the
  registry and the feature doc. ROADMAP does not list M57; not touched.

## Why the registry is its own module

`pages_api.py` follows the repo's router pattern (`work_api`,
`backups_api`, `config_api`, `settings_api`): a small module holding one
concern and its routes, mounted with `include_router`. Out of `main.py`
(1,500+ lines), the one list sits in an 80-line file the feature doc can
point at; in `settings_api` or `work_api` it would tie navigation to an
unrelated feature. The page routes themselves stay where
they are; only the naming moved.

## How the hub link resolves on production and dev

The href is the relative `pages`. A browser resolves it against the page's
own URL; every page is served at one path segment, so it replaces the last
segment:

| Page URL | Resolves to |
|---|---|
| `/`, `/services`, `/shopping_list`, `/settings` ... | `/pages` |
| `/dev/`, `/dev/services`, `/dev/settings` ... | `/dev/pages` |
| `/dev/work?x=1` | `/dev/pages` (query dropped) |

nginx's `location /dev/` strips the prefix and sends `/pages` to
orchestrator-dev. No page has to know which instance it is on. Checked by
`urljoin` for every registry path on both instances (test below) and on the
live dev pair (`/dev/services`'s link resolves to `/dev/pages`, 200).

The same holds for the hub's own links: `"/"` becomes `./` and `"/x"`
becomes `x`, so `/pages` opens `/x` and `/dev/pages` opens `/dev/x`; and its
`fetch('api/pages')` reads the instance's own registry.

## Pass criteria

1. **Unit.** Met.
   - `/pages` answers 200 with `pages.html`
     (`test_pages_answers_with_the_hub`); `/api/pages` serves every
     registry entry and the three apps with their ports
     (`test_api_pages_serves_the_registry`); the hub renders only from that
     data and names no page or port itself
     (`test_the_hub_reads_the_registry_relative_to_its_instance_and_names_no_page`).
     `/dev/pages` is the same route behind nginx's prefix strip
     (`test_dev_pages_is_the_same_route_behind_nginx_dev_prefix`), and
     answered 200 live on dev.
   - The route test reads the app's routes, not a hand list: any GET
     `APIRoute` with an `HTMLResponse` response class, or whose endpoint
     source reads a quoted `*.html` file or builds `HTMLResponse(`. It fails
     when one is missing from `PAGES`
     (`test_every_html_route_the_orchestrator_serves_is_in_the_registry`)
     and when `PAGES` names a path no route serves
     (`test_the_registry_names_no_path_the_orchestrator_does_not_serve`).
   - Shown to bite: `test_the_route_test_fails_when_a_page_is_added_and_not_registered`
     adds `/ai-artists` (with `response_class`), `/no-class` (builds an
     `HTMLResponse`, no `response_class`) and `/reads-a-file` (serves an
     `.html`, no `response_class`) to a copy of the app; all three are
     reported, and the assertion raises naming `ai-artists`.
     `test_a_json_route_is_not_taken_for_a_page` shows a JSON route whose
     docstring mentions an `.html` file is not counted.
2. **Every page links back.** Met for the files and the resolution; the
   live walk is the test agent's.
   `test_each_page_header_holds_one_hub_link_right_after_its_title`
   (parametrized over every `static/*.html`, ten files): exactly one
   `<header>`, exactly one hub link on the page, placed right after the
   title, no absolute `href="/` left in the header.
   `test_there_is_one_page_file_per_registry_entry` ties the file count to
   the registry. `test_the_hub_link_resolves_to_its_instances_hub` checks
   `/pages` and `/dev/pages` for every registry path, two hosts, with and
   without a query string.
3. **Live on dev.** Left to the test agent, as briefed. What I checked on
   the rebuilt dev pair: `/dev/pages` 200, `/dev/api/pages` 200 with the
   registry, `/dev/services`, `/dev/`, `/dev/settings`,
   `/dev/static/kronk.css` 200; `/dev/services` carries
   `<a class="hub-link" href="pages">`, which resolves to `/dev/pages` (200).
   Phone width not checked by me: headless Firefox here is the snap build
   and would not start with a profile under the scratch directory. The
   hub's CSS wraps (`flex-wrap`, `overflow-wrap: anywhere`, `min-width: 0`,
   `max-width: 760px`); the header link adds about 50 px to each page's
   header, worth a look at 375 px on `/dev/performance`, `/dev/resources`
   and `/dev/solar`, whose headers already carry a right-hand block.
4. **Docs.** Met: `docs/features/pages-hub.md` with Blog hooks; README's
   page list points to `/pages`.
5. **Suite.** Met: `./scripts/run_tests.sh`, last line:

   ```
   9451 passed, 3 skipped, 65 xfailed, 6 warnings in 239.46s (0:03:59)
   ```

   Run on commit 82e6287 with this report held out of the tree. The first
   run (before that commit) had two failures:
   - `tests/test_m27_work_page.py::test_services_lists_the_page - assert (None)`:
     it read `/work` out of the `PAGES` literal in `services.html`, which
     this item removed. The test now checks the registry holds `/work`,
     `/services` fetches `api/pages`, and `/work` has no probe.
   - `tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`:
     `AssertionError: {'GONE': ['items[M57].steps[M57-build.md]']}`. The
     legacy reader sees an uncommitted `docs/sprint/M57-build.md`; the
     database import at `HEAD` does not. It passes with the file out of the
     tree (checked alone: `1 passed`) and once the report is committed. A
     tree-state artifact any build agent writing its report before the
     final run will hit, not a defect of this change.

## Beyond the order

- **`/services` held a second page list.** The criteria's survey says
  nothing lists the pages, but `services.html` had its own `PAGES` (8 pages)
  and `APPS` (HA, MA, Grafana with ports). Scope 1 says the registry is the
  only place a page is named (tenet 8), so `/services` now renders both
  sections from `api/pages`. Same cards, same look, same probes; the Pages
  section gains `/services` itself and `/pages`. The registry's lines and
  icons are the ones `/services` already used (lightly edited), so the text
  Drew sees there barely changes. The coordinator may rule this out of
  scope; reverting is one file (`services.html`) and one test
  (`test_services_renders_pages_and_apps_from_the_registry`).
- `/services`' page cards keep their absolute hrefs (`/x`, opening in a new
  tab), as before: on `/dev/services` they open production pages. Not
  changed (pre-existing; the hub is where instance-aware links live now).

## Not settled

- The route test recognizes a page by its response class or by its
  endpoint reading a quoted `.html` file or building `HTMLResponse(`. A
  page served some other way (a `FileResponse`, a `StaticFiles` mount, a
  template engine) would slip it. None exists today; the file-count test
  (`static/*.html` equals `len(PAGES)`) catches a new HTML file in
  `static/` either way.
- The dev copies on production's hub answer 502 while the dev pair is
  stopped; the hub says so in a note rather than probing (no health on the
  hub, per Out of scope).
