"""/pages, the pages hub (work item M57, docs/sprint/M57-criteria.md).

pages_api.PAGES is the one place a page is named for navigation. The route
test reads the HTML routes from the FastAPI app itself, not from a list
kept here, and fails when one is not in the registry (or the registry
names a path no route serves), so the next page lands in the hub or the
suite says so.

The suite has no JavaScript runtime: the hub's script (which renders
api/pages) is not run here. What is checked is the data it reads, that the
page itself names no page, and that every page's header carries the one
relative hub link, which resolves per instance like a browser would
(urljoin). No socket is opened.
"""
import inspect
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "orchestrator" / "static"
NGINX = (REPO / "nginx" / "nginx.conf").read_text()
HUB_LINK = '<a class="hub-link" href="pages">pages</a>'


def _orch():
    import orchestrator.main as orch
    return orch


def html_routes(app) -> set[str]:
    """Every GET route of the app that serves a page: declared with an
    HTMLResponse response class, or whose endpoint reads an .html file or
    builds an HTMLResponse (a page added without response_class=)."""
    found = set()
    for r in app.routes:
        if not isinstance(r, APIRoute) or "GET" not in r.methods:
            continue
        rc = getattr(r.response_class, "value", r.response_class)  # DefaultPlaceholder
        html = isinstance(rc, type) and issubclass(rc, HTMLResponse)
        if not html:
            try:
                src = inspect.getsource(r.endpoint)
            except (OSError, TypeError):
                src = ""
            html = bool(re.search(r"""["'][\w./-]+\.html["']|HTMLResponse\(""", src))
        if html:
            found.add(r.path)
    return found


def unregistered(app, pages) -> set[str]:
    return html_routes(app) - {p.path for p in pages}


# ── criterion 1: the registry holds every page, and the route test bites ───────

def test_every_html_route_the_orchestrator_serves_is_in_the_registry():
    orch = _orch()
    missing = unregistered(orch.app, orch.pages_api.PAGES)
    assert not missing, f"HTML routes not in pages_api.PAGES (add them there): {sorted(missing)}"


def test_the_registry_names_no_path_the_orchestrator_does_not_serve():
    orch = _orch()
    dead = {p.path for p in orch.pages_api.PAGES} - html_routes(orch.app)
    assert not dead, f"pages_api.PAGES names paths no HTML route serves: {sorted(dead)}"


def test_the_route_test_finds_eleven_pages_today():
    # The nine pages of M57's criteria plus /pages itself, and M58's /ai-artists.
    orch = _orch()
    assert html_routes(orch.app) == {"/", "/pages", "/services", "/agents", "/resources", "/performance",
                                     "/solar", "/work", "/shopping_list", "/settings",
                                     "/ai-artists"}          # M58


def test_the_route_test_fails_when_a_page_is_added_and_not_registered():
    orch = _orch()
    app = FastAPI()
    app.router.routes.extend(orch.app.routes)

    @app.get("/new-page", response_class=HTMLResponse)
    async def new_page():
        return orch._serve("new_page.html")

    # A page added without response_class= is still a page.
    @app.get("/no-class")
    async def no_class():
        return HTMLResponse("<html></html>")

    @app.get("/reads-a-file")
    async def reads_a_file():
        return orch._serve("reads_a_file.html")

    assert unregistered(app, orch.pages_api.PAGES) == {"/new-page", "/no-class", "/reads-a-file"}
    with pytest.raises(AssertionError, match="new-page"):
        missing = unregistered(app, orch.pages_api.PAGES)
        assert not missing, f"HTML routes not in pages_api.PAGES (add them there): {sorted(missing)}"


def test_a_json_route_is_not_taken_for_a_page():
    orch = _orch()
    app = FastAPI()

    @app.get("/api/thing")
    async def thing():
        """Feeds thing.html (a docstring naming a page file is not a page)."""
        return {"ok": True}

    assert unregistered(app, orch.pages_api.PAGES) == set()


# ── criterion 1: /api/pages and /pages ─────────────────────────────────────────

def test_api_pages_serves_the_registry():
    orch = _orch()
    r = TestClient(orch.app).get("/api/pages")
    assert r.status_code == 200
    d = r.json()
    assert d["pages"] == [p._asdict() for p in orch.pages_api.PAGES]
    assert [(s["name"], s["port"]) for s in d["services"]] == [
        ("Home Assistant", 8123), ("Music Assistant", 8095), ("Grafana", 3000)]
    assert d["dev_prefix"] == "/dev"
    for p in d["pages"]:
        assert p["path"].startswith("/") and p["title"] and p["line"] and p["icon"]


def test_pages_answers_with_the_hub(monkeypatch):
    orch = _orch()
    monkeypatch.setattr(orch.pages_api, "STATIC", STATIC)
    r = TestClient(orch.app).get("/pages")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.text == (STATIC / "pages.html").read_text()


def test_the_hub_reads_the_registry_relative_to_its_instance_and_names_no_page():
    page = (STATIC / "pages.html").read_text()
    script = page[page.index("<script>"):]
    # Relative: /dev/pages reads the dev orchestrator's registry.
    assert "fetch('api/pages'" in script and "fetch('/api" not in script
    assert 'href="static/kronk.css"' in page
    # Everything listed comes from the data: pages, services and dev copies.
    for key in ("data.pages", "data.services", "data.dev_prefix", "location.hostname", "s.port"):
        assert key in script, key
    # No page path or service port is written into the page.
    orch = _orch()
    for p in orch.pages_api.PAGES:
        if p.path != "/" and p.path != "/pages":
            assert p.path not in page, f"{p.path} is named in pages.html"
    for s in orch.pages_api.SERVICES:
        assert str(s.port) not in page, f"port {s.port} is written into pages.html"
    # Phone width: rows wrap rather than scroll.
    assert 'name="viewport" content="width=device-width' in page
    assert "overflow-wrap: anywhere" in page


def test_dev_pages_is_the_same_route_behind_nginx_dev_prefix():
    # /dev/pages and /dev/api/pages reach orchestrator-dev's /pages and
    # /api/pages: nginx strips the prefix the registry names.
    orch = _orch()
    prefix = orch.pages_api.DEV_PREFIX
    assert f"location {prefix}/ {{" in NGINX
    assert f"rewrite ^{prefix}/(.*)$ /$1 break;" in NGINX


# ── criterion 2: every page links back ────────────────────────────────────────

def _page_files():
    return sorted(STATIC.glob("*.html"))


def test_there_is_one_page_file_per_registry_entry():
    orch = _orch()
    assert len(_page_files()) == len(orch.pages_api.PAGES)


@pytest.mark.parametrize("f", [p.name for p in sorted(STATIC.glob("*.html"))])
def test_each_page_header_holds_one_hub_link_right_after_its_title(f):
    html = (STATIC / f).read_text()
    headers = re.findall(r"<header>(.*?)</header>", html, re.S)
    assert len(headers) == 1, f"{f}: {len(headers)} <header> blocks"
    header = headers[0]
    assert header.count('class="hub-link"') == 1, f"{f}: hub links in header"
    assert html.count('class="hub-link"') == 1, f"{f}: hub links on the page"
    assert re.search(r'(</h1>|<span class="kronk-name">Kronk</span>)\s*' + re.escape(HUB_LINK), header), \
        f"{f}: the hub link is not right after the title"
    # Nothing else in a header links by absolute path (the chat page's
    # /solar and /performance links became the one hub link).
    assert not re.search(r'href="/', header), f"{f}: absolute link left in the header"


def test_the_chat_page_lost_its_solar_and_performance_links():
    html = (STATIC / "index.html").read_text()
    assert 'href="/solar"' not in html and 'href="/performance"' not in html


@pytest.mark.parametrize("host", ["http://kronk", "http://192.168.1.10"])
def test_the_hub_link_resolves_to_its_instances_hub(host):
    orch = _orch()
    prefix = orch.pages_api.DEV_PREFIX
    for p in orch.pages_api.PAGES:
        assert urljoin(host + p.path, "pages") == host + "/pages", p.path
        assert urljoin(host + prefix + p.path, "pages") == host + prefix + "/pages", p.path
        # A query string does not move it.
        assert urljoin(host + prefix + p.path + "?x=1", "pages") == host + prefix + "/pages", p.path


# ── tenet 8: /services names no page of its own ───────────────────────────────

def test_services_renders_pages_and_apps_from_the_registry():
    html = (STATIC / "services.html").read_text()
    assert "fetch('api/pages')" in html
    assert "const PAGES" not in html and "const APPS" not in html
    assert "name: 'Home Assistant'" not in html and "href: '/" not in html
    # What stays is health wiring: probes keyed by page path and app port.
    orch = _orch()
    probes = re.search(r"const PAGE_PROBES = (\{.*?\});", html).group(1)
    for path in re.findall(r"'(/[\w]*)':", probes):
        assert path in {p.path for p in orch.pages_api.PAGES}, path
    ports = re.search(r"const APP_PROBES = (\{.*?\});", html).group(1)
    assert {int(x) for x in re.findall(r"(\d+):", ports)} == {s.port for s in orch.pages_api.SERVICES}


# ── fix round 1: dev loads its own assets; headers wrap on a phone ────────────

@pytest.mark.parametrize("f", [p.name for p in sorted(STATIC.glob("*.html"))])
def test_each_page_links_the_shared_stylesheet_and_static_assets_relative(f):
    # Relative, so /dev/<page> loads /dev/static/... (the dev pair's copy) and
    # a stylesheet change can be seen on dev before it ships.
    html = (STATIC / f).read_text()
    assert '<link rel="stylesheet" href="static/kronk.css">' in html, f"{f}: kronk.css not linked relative"
    absolute = re.findall(r'(?:href|src)="/static/[^"]*"', html)
    assert not absolute, f"{f}: absolute /static/ links: {absolute}"


def _rules(css: str, selector: str) -> list[str]:
    """Bodies of the rules whose selector list is exactly `selector`."""
    return [m.group(1) for m in re.finditer(r"(?:^|[}\s])" + re.escape(selector) + r"\s*\{([^}]*)\}", css)]


def test_the_shared_header_wraps_rather_than_widening_the_page():
    # The hub link put /solar's header at 438 px on a 360 px phone (M57 test
    # blocker 1): the header must wrap, and no page may switch that off.
    shared = _rules((STATIC / "kronk.css").read_text(), "header")
    assert len(shared) == 1 and re.search(r"flex-wrap:\s*wrap\s*;", shared[0]), shared
    for f in sorted(STATIC.glob("*.html")):
        style = "".join(re.findall(r"<style>(.*?)</style>", f.read_text(), re.S))
        for body in _rules(style, "header"):
            assert not re.search(r"flex-wrap:\s*nowrap|white-space:\s*nowrap|flex-flow:[^;]*nowrap", body), \
                f"{f.name}: its header rule stops the shared wrap: {body.strip()}"
