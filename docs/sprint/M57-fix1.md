# M57 fix round 1: phone-width headers, relative stylesheet links

Fix agent (Opus 5.5), 2026-12-13. Order: the "Test rulings" in
`docs/sprint/M57-criteria.md` (blocker 1; the `/performance` header note;
the six absolute `/static/kronk.css` links). Base: cb438e8.

## Result

Every page's header fits at 360 and 375 px; `/solar` no longer scrolls
sideways. The fix is one shared rule, `flex-wrap: wrap` on `header` in
`kronk.css`: on a phone the right-hand block drops to a second row. At 1280
px nothing wraps and the headers are unchanged (every element's position
and size identical, measured). The six pages now link their stylesheet and
`/static/` scripts relative, so `/dev/` shows the dev stylesheet. Suite
passes.

## What changed, file by file

- `orchestrator/static/kronk.css`: `flex-wrap: wrap` in the `header`
  rule, with a comment naming why. The file's header comment now gives the
  relative include (`href="static/kronk.css"`) instead of the absolute one.
- `index.html`, `solar.html`, `settings.html`, `agents.html`,
  `shopping_list.html`, `performance.html`: `href="/static/kronk.css"` to
  `href="static/kronk.css"`.
- Script links of the same kind in those files, also made relative:
  `agents.html` and `performance.html` `src="/static/js/kronk.js"` to
  `static/js/kronk.js`; `solar.html` `src="/static/chart.min.js"` to
  `static/chart.min.js`. Live on dev both load from `/dev/static/...`
  (200).
- Left as they are: the CDN scripts (`marked`, `dompurify`, `chart.js`;
  not `/static/`), and 13 absolute API `fetch('/...')` calls in five of the
  six files (data calls, not asset links; outside the ruling). See Notes.
- `tests/test_m57_pages_hub.py`: two tests (below).
- `tests/test_m21s2_view.py`: `test_page_is_phone_width_ready` asserted the
  substring `"/static/kronk.css"` in `settings.html`; it now asserts
  `href="static/kronk.css"`. Same intent (settings links the shared
  stylesheet); the old form failed the suite once the link was relative.

No per-page CSS was touched. `/performance`'s and `/resources`' table
overflow is untouched, as ordered.

## Tests

- `test_each_page_links_the_shared_stylesheet_and_static_assets_relative`,
  parametrized over every `static/*.html` (ten): the page carries
  `<link rel="stylesheet" href="static/kronk.css">` and no
  `href="/static/..."` or `src="/static/..."`.
- `test_the_shared_header_wraps_rather_than_widening_the_page`:
  `kronk.css` has exactly one `header { }` rule and it sets
  `flex-wrap: wrap`; no page's own `header { }` rule turns it off
  (`flex-wrap: nowrap`, `white-space: nowrap`, a `flex-flow` with `nowrap`).
  The suite has no layout engine, so it guards the rule the measurement
  below depends on, not the pixel widths.
- Shown to bite: with `orchestrator/static` stashed back to cb438e8, the
  two tests give `7 failed, 5 passed` (six pages with absolute links, and
  the header rule).

## Measurements

Dev pair rebuilt from the tree (`docker compose --profile dev up -d
--build tool_service-dev orchestrator-dev`); sha256 of `kronk.css` and the
six pages in `kronk-orchestrator-dev-1:/app/static` equal the tree. Method
as the test agent's: snap Firefox headless, profile
`~/snap/firefox/common/m57-fix1-profile` (removed after), geckodriver on
127.0.0.1, a same-origin `<iframe>` of the given width on `/dev/pages`.
Read: the frame's `innerWidth`, `documentElement.scrollWidth` ("page"),
the header's `scrollWidth` ("hdr") and height ("h").

"Before" is the dev pair at cb438e8 with the frame's stylesheet switched to
`/dev/static/kronk.css`, i.e. what would have shipped (it reproduces the
test report's numbers). "After" is the dev pair as served now, fresh
profile.

| Page | 360 before | 360 after | 375 before | 375 after |
|---|---|---|---|---|
| `/dev/solar` | page 414, hdr 438, h 58 | page 360, hdr 360, h 94 | page 414, hdr 438, h 58 | page 375, hdr 375, h 94 |
| `/dev/performance` | page 396, hdr 384, h 58 | page 396 (table), hdr 360, h 94 | page 396, hdr 384, h 58 | page 396 (table), hdr 375, h 94 |
| `/dev/resources` | page 410, hdr 361, h 74 | page 410 (table), hdr 360, h 94 | page 410, hdr 375, h 74 | page 410 (table), hdr 375, h 94 |
| `/dev/pages` | 360, hdr 360 | 360, hdr 360 | 375, hdr 375 | 375, hdr 375 |
| `/dev/` (chat, plain page) | 360, hdr 360 | 360, hdr 360 | 375, hdr 375 | 375, hdr 375 |
| `/dev/shopping_list` | 360, hdr 320, h 63 | 360, hdr 320, h 67 | 375, hdr 335, h 63 | 375, hdr 335, h 67 |
| `/dev/work`, `/dev/agents`, `/dev/settings`, `/dev/services` | no scroll | no scroll | no scroll | no scroll |

No header element's right edge passes the viewport after the fix, on any
of the ten pages. The remaining page widths on `/performance` (396) and
`/resources` (410) are their tables, pre-existing and out of scope.

Desktop, 1280 px, before against after:

| Page | header h before / after | every header element's rect (left, top, width, height) |
|---|---|---|
| `/dev/solar` | 57 / 57 | identical |
| `/dev/performance` | 57 / 57 | identical |
| `/dev/` | 55 / 55 | identical |

Screenshots of `/dev/solar` at 360 and 1280 looked at: at 360 the title
and hub link sit on row one, the `1d 7d 30d 90d` buttons and the clock on
row two, right-aligned; at 1280 one row, as before.

`/shopping_list` at 360 is 4 px taller: without the wrap, the hub link
squeezed the title into two lines ("Shopping / List") and the "updated"
time into two; with it, the title is on one line and the time drops to a
second row, right-aligned. Measured by injecting `header{flex-wrap:nowrap}`
into the frame against the new rule. Kept; it reads better than the
squeeze.

## Suite

`./scripts/run_tests.sh`, last line, exit 0:

```
===== 9462 passed, 3 skipped, 65 xfailed, 6 warnings in 238.54s (0:03:58) ======
```

Two earlier runs, for the record. The first failed
`tests/test_m21s2_view.py::test_page_is_phone_width_ready` (the absolute
href pin, fixed above). The second passed every test
(`9462 passed, 3 skipped, 65 xfailed`) but exited 1 on conftest's guard:
`FAILED: the test run changed the live work database: .../work.db,
.../work.db.dump.sql`. Read-only look at the database: the write was
`work.py note M60 --criteria ...` and `work.py step add M60 criteria` at
2026-12-13T21:00:37Z from session `544401a5-...` (the coordinator), during
the run. Not the tests. The third run above was clean.

## Notes

- **The chat page under `/dev/` talks to production.** `index.html` calls
  `fetch('/message')`, `/history`, `/files`, `/api/status` absolute, so
  `/dev/` chat sends to production's orchestrator. Same kind on
  `solar.html` (`/api/solar/...`), `performance.html` (`/api/metrics`),
  `shopping_list.html` (`/api/shopping_list`), `agents.html`
  (`/probe/ollama-ps`). Pre-existing, outside this ruling, left alone. It
  matters because a tester driving `/dev/` chat is on a production chat
  route, which the guard rails forbid.
- **No `Cache-Control` on `/static/`.** My first "after" run, in the same
  profile as the "before" run, still showed 414: Firefox kept the old
  `kronk.css` by heuristic freshness (the response has only `etag` and
  `last-modified`). A phone that opened a page before the deploy may show
  the old header until it revalidates. Worth a reload in the live check
  after the tag. Pre-existing.

## Questions for the coordinator

- The absolute API fetches above, `/dev/` chat to production `/message`
  first: fix in this item, a follow-up, or a note?

## Guard rails

Dev pair only. No deploy, no tag. Every page the browser opened was a
`/dev/...` page, but because of the absolute fetches in the first note,
loading them made those pages' on-load reads against production: `GET
/api/status` (chat), `/api/solar/status` and `/api/solar/energy`,
`/api/metrics`, `/api/shopping_list`, `/probe/ollama-ps`. Reads only: no
button clicked, no message sent, `/history` and `/files` not touched (they
fire only on a click or upload). geckodriver and headless Firefox stopped;
the profile removed. Nothing sent to any speaker.
