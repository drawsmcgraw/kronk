# M57 test: the pages hub

Test agent (Opus 5.5), 2026-12-13. Tier 2, one round. Build: 82e6287
(code), 718cc62 (report). Criteria: `docs/sprint/M57-criteria.md`. No code
changed, suite not run (brief).

## Result

One blocker: `/solar` scrolls sideways on a phone once this ships. The
new header link pushes the range buttons and clock off the right edge at
360, 375 and 390 px; production's `/solar` does not scroll at 375 or 390
today. Everything else passes: every link on `/dev/pages` opens, every
page carries one hub link that lands on `/dev/pages`, `/dev/pages` has no
horizontal scroll at 375 px, `/dev/services` renders its sections and
probes as production does.

## What was run

**Dev pair matches the tree.** sha256 of `static/*.html`, `kronk.css`,
`pages_api.py` and `main.py` in `kronk-orchestrator-dev-1:/app` equal the
working tree at 718cc62 (13 files, all OK).

**Browser.** Snap Firefox headless, profile under
`~/snap/firefox/common/m57-test-profile` (starts there; removed after),
driven through `geckodriver` on 127.0.0.1 with plain WebDriver calls from a
urllib script in the session scratchpad. Two things learned:

- `firefox --screenshot` fires before the hub's `fetch('api/pages')`
  returns: it shows "loading…". Not usable for these pages.
- Under WebDriver the window does not go below 500 px wide (window/rect
  and `--window-size` both give `innerWidth` 500). Phone widths were
  therefore measured inside a same-origin `<iframe>` of the given width:
  its `innerWidth` is 360/375/390 and media queries apply to it. Measured
  `documentElement.scrollWidth` against the frame's `innerWidth`, the
  header's `scrollWidth`, and listed elements whose right edge passes the
  viewport. Screenshots of `/dev/pages`, `/dev/services` and `/dev/solar`
  looked at.

**Ordinary use, dev.**

- Opened `/dev/pages`: header "Pages · pages · dev"; sections "Kronk
  pages (dev)" with ten rows, "Apps on their own ports" with three,
  "Production copies" with ten.
- Every link on it, by HTTP status (curl, GET):

  | Link | Status |
  |---|---|
  | `/dev/`, `/dev/pages`, `/dev/services`, `/dev/agents`, `/dev/resources`, `/dev/performance`, `/dev/solar`, `/dev/work`, `/dev/shopping_list`, `/dev/settings` | 200 each |
  | `http://localhost:8123/` | 200, `<title>Home Assistant` |
  | `http://localhost:8095/` | 200, `<title>Music Assistant - Your music, Your way` |
  | `http://localhost:3000/` | 200, `<title>Grafana` |
  | Production copies: `/`, `/services`, `/agents`, `/resources`, `/performance`, `/solar`, `/work`, `/shopping_list`, `/settings` | 200 each |
  | Production copy `/pages` | 404: not deployed yet (expected; see notes) |

  App links use the host the browser used (`localhost` here). Read-only
  GETs; nothing logged into or changed.
- Each of the ten pages on `/dev/`: loaded in the browser, counted
  `header a.hub-link` (1 on every page), clicked it. All ten landed on
  `http://localhost/dev/pages`, title "Kronk — Pages", 10 rows rendered.
- `/dev/services` against production `/services` (pre-M57 code), same
  browser, 8 s after load:

  | | dev | production |
  |---|---|---|
  | Page cards | 10 | 8 |
  | App cards | 3 | 3 |
  | Page probes | Chat, Solar, Shopping List: `status-dot up` | Chat, Shopping List, Solar: `status-dot up` |
  | App probes | HA, MA, Grafana: `status-dot up` | same |

  The two new cards are Services and Pages. Card order follows the
  registry, so Shopping List moved from second to ninth. Look unchanged
  (screenshot).

**Production, read only.** Plain GETs of the nine pages: all 200. `/pages`
404 (not deployed). Nothing else requested.

**Phone width.** `scrollWidth` / frame `innerWidth`; "hdr" is the
header's own `scrollWidth`.

As served on dev now:

| Page | 375 px |
|---|---|
| `/dev/pages` | 375 / 375, hdr 375: no scroll |
| `/dev/`, `/dev/services`, `/dev/agents`, `/dev/work`, `/dev/shopping_list`, `/dev/settings` | no scroll |
| `/dev/performance` | 396 / 375 (body table) |
| `/dev/resources` | 410 / 375 (body table `act-table`) |
| `/dev/solar` | 399 / 375, hdr 423 (`.header-right` at 399) |

Six pages (`index`, `solar`, `settings`, `agents`, `shopping_list`,
`performance`) link `/static/kronk.css` absolute, so under `/dev/` they
load production's stylesheet, which has no `.hub-link` rule yet: on those
pages the dev hub link shows as a bare underlined link (screenshot of
`/dev/solar`). To see what production will look like after the deploy,
the same pages were measured again with the frame's stylesheet switched to
`/dev/static/kronk.css`:

| Page | 360 | 375 | 390 | production today, 375 / 390 |
|---|---|---|---|---|
| `/dev/solar` | 414, hdr 438 | 414, hdr 438 | 414, hdr 438 | 375 / 390: no scroll |
| `/dev/performance` | 396, hdr 384 | 396, hdr 384 | 396, hdr 390 | 396, hdr 375 |
| `/dev/resources` | 410, hdr 361 | 410, hdr 375 | 410, hdr 390 | 402, hdr 375 |
| `/dev/`, `/dev/settings`, `/dev/agents`, `/dev/shopping_list` | no scroll | no scroll | no scroll | — |

At 412 px `/dev/solar` does not scroll (stylesheet as served).

## Verdict per criterion

1. **Unit.** Pass on the evidence available: `/dev/pages` 200 live and
   lists every registry entry (10 pages, 3 apps, as `/dev/api/pages`
   serves them). `tests/test_m57_pages_hub.py` holds the route test and
   the test that adds an unregistered page; the suite was not run here
   (brief), the build report gives its result.
2. **Every page links back.** Pass. Dev, live: ten pages, one hub link
   each in the header, each lands on `/dev/pages`. Production: the same
   files with the relative `href="pages"`, which resolves to `/pages`;
   live only after the deploy.
3. **Live on dev.** Links: pass (none 404s on dev; the one 404 is
   production `/pages`, not yet deployed). Phone width on `/pages`: pass
   (375 / 375). Phone width elsewhere: fails on `/solar` (blocker 1).
4. **Docs.** Pass. `docs/features/pages-hub.md` has "Blog hooks"; README
   line 112 points to `/pages`, the registry and the feature doc.
5. **Suite.** Not run by the test agent (brief). Build report:
   `9451 passed, 3 skipped, 65 xfailed, 6 warnings in 239.46s (0:03:59)`.

## Findings

### Blocker

1. **`/solar` scrolls sideways on a phone after this ships.** To reach it:
   open `/solar` on a phone 360 to 390 px wide (most phones in portrait).
   The header gains the hub link after "Solar"; with the `1d 7d 30d 90d`
   buttons and the "last updated" clock it no longer fits and the header
   does not wrap. The page scrolls to 414 px; the `90d` button sits at the
   edge and the clock is cut off. Production `/solar` today: no scroll at
   375 or 390. The dev copy shows it already (399 px with the unstyled
   link); with the real stylesheet it is 414. Wrapping the header, as
   `pages.html` does with `header { flex-wrap: wrap; }`, is the obvious
   fix; the fix agent decides.

### Should-fix

None.

### Notes

- **Six pages load `/static/kronk.css` absolute.** Under `/dev/` they get
  production's stylesheet. Pre-existing, not this build's; it is why the
  dev hub link is unstyled on `index`, `solar`, `settings`, `agents`,
  `shopping_list` and `performance` until the deploy, and why a CSS change
  can't be seen on those dev pages before it ships. Reached by anyone
  opening those pages under `/dev/` today.
- **`/performance` header now overflows by 9 px at 360 and 375** (hdr
  384). The page already scrolls to 396 on production from its table, so
  a phone user sees no new scroll; the header itself is now one of two
  causes.
- **`/resources` scrolls on a phone, before and after** (402 on
  production, 410 on dev, in the `act-table` body, not the header; the
  width follows the rows each instance has). Pre-existing.
- **Production copies on the dev hub include `/pages`, which 404s** until
  the deploy. Goes away with the tag.
- **`/services` card order** now follows the registry (Shopping List
  moved from second to ninth). Same cards, same probes.

### Corner cases

- App links were checked only from `localhost`; from another host they
  take that hostname by the same code path `/services` already uses. Not
  tested (no LAN requests).
- The dev hub's "Production copies" and production's "Dev copies" were
  checked only as status codes; the dev pair stopped would give 502s, as
  the hub's note says.

## Questions for the coordinator

- Fix the six absolute `/static/kronk.css` hrefs in the same fix round
  (one-character change each, makes dev show what will ship), or leave
  them as a note? Not required for the blocker.
