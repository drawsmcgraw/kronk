"""The pages hub (work item M57): GET /pages and GET /api/pages.

PAGES is the one place a Kronk page is named for navigation (tenet 8). The
/pages hub is built from it, and tests/test_m57_pages_hub.py lists every
HTML route the orchestrator serves and fails when one is not in PAGES, or
when PAGES names a path no route serves. Adding a page means adding its
route and one line here.

/services renders its Pages and Companion apps sections from the same
list (api/pages) and keeps only their health probes.

SERVICES are the three outside web UIs on their own ports. The hub links
them on the host the browser used (location.hostname plus the port here),
so the same entry works from the LAN name, the IP or a tunnel.

DEV_PREFIX is where nginx serves the dev pair (nginx/nginx.conf,
`location /dev/`, which strips the prefix). The hub uses it to tell which
instance it is on and to link the other instance's copy of each page.

Read-only; mounted by main.py with include_router.
"""
import os
from pathlib import Path
from typing import NamedTuple

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

STATIC = Path(os.getenv("STATIC_DIR", "/app/static"))
DEV_PREFIX = "/dev"


class Page(NamedTuple):
    path: str
    icon: str
    title: str
    line: str


class Service(NamedTuple):
    name: str
    icon: str
    port: int
    line: str


PAGES = [
    Page("/", "💬", "Chat", "Main chat interface: ask Kronk, upload files, clear the history."),
    Page("/pages", "🧭", "Pages", "This list: every Kronk page, the dev copies and the apps beside them."),
    Page("/services", "🖥️", "Services", "What runs and whether it answers: pages, agents, model servers, upgrades, backups, config."),
    Page("/agents", "🤝", "Agents", "Agents, tools, and assigned models."),
    Page("/resources", "📊", "Resources", "Model servers as measured, system RAM, GTT, disk, calls in the last 24 hours."),
    Page("/performance", "⏱️", "Performance", "Per-turn latency and token metrics."),
    Page("/solar", "☀️", "Solar", "Production, daily energy, per-panel health."),
    Page("/work", "🗂️", "Work", "The backlog, each work item under way with its stage, and what is done."),
    Page("/shopping_list", "🛒", "Shopping List", "Mobile-friendly shopping list."),
    Page("/ai-artists", "🕵️", "AI Artists", "Artists the nightly review suspects of AI-generated music: block or dismiss each."),
    Page("/settings", "🎛️", "Settings", "Every prompt and tuning value in effect; editing behind a passphrase."),
]

SERVICES = [
    Service("Home Assistant", "🏡", 8123, "Voice pipeline broker, satellites, automations."),
    Service("Music Assistant", "🎵", 8095, "Players, YouTube Music, Pandora, NAS library."),
    Service("Grafana", "📈", 3000, "Telemetry v2: traces and dashboards (Tempo + TraceQL)."),
]


@router.get("/pages", response_class=HTMLResponse)
async def pages_page():
    return HTMLResponse((STATIC / "pages.html").read_text())


@router.get("/api/pages")
async def pages_data():
    return {
        "pages": [p._asdict() for p in PAGES],
        "services": [s._asdict() for s in SERVICES],
        "dev_prefix": DEV_PREFIX,
    }
