"""HTTP surface of the AI-artist review (work item M58;
docs/features/ai-artist-review.md). Mounted by main.py with include_router.

- GET /ai-artists: the page (registered in pages_api.PAGES).
- GET /api/ai_artists, POST /api/ai_artists/block|dismiss|unblock: the
  page's data and actions, forwarded to tool_service's store as
  /api/shopping_list is. Each action writes the store only.
- POST /api/ai_artists/guard {"on": bool}: the guard's toggle (M58-step2),
  forwarded to tool_service's POST /ai_artists/guard. A guard that is on
  sends thumbs down to Pandora, so when SETTINGS_PASSPHRASE_HASH is set the
  toggle needs the /settings session (cookie and X-Settings-Token, as a
  settings save does); unset, it is open, as Block is (criteria R5).
- POST /internal/ai_artists/run: starts the nightly run as a background task
  and answers 202 at once; 409 while one runs. kronk-ai-artist-review.timer
  calls it by `docker exec` into the orchestrator, to its own localhost.
- POST /internal/ai_artists/check: one artist through facts, signal and
  agent, written nowhere (the build's calibration; same route on dev).

/internal/ is for the host and the compose network only: nginx answers 404
for /internal/ and /dev/internal/, and refuse_if_proxied turns away
anything nginx forwarded (config_api.py, same reasons).
"""
import dataclasses
import logging
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

import ai_artist_review
import config_loader
import model_lock
import pages_api
import settings_auth
import tools

logger = logging.getLogger(__name__)

router = APIRouter()


def refuse_if_proxied(request: Request, what: str) -> None:
    """nginx sets X-Real-IP on everything it proxies (config_api.py has the
    same check for /config/reload)."""
    if request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for"):
        raise HTTPException(status_code=403,
                            detail=f"{what} is not served through nginx; start a review from the host "
                                   "with scripts/ai_artist_review.sh")


@router.get("/ai-artists", response_class=HTMLResponse)
async def ai_artists_page():
    return HTMLResponse((pages_api.STATIC / "ai_artists.html").read_text())


async def _forward(method: str, path: str, **kw):
    try:
        async with httpx.AsyncClient(timeout=10, transport=ai_artist_review.TRANSPORT) as client:
            resp = await client.request(method, f"{tools.TOOL_SERVICE_URL}{path}", **kw)
    except Exception as e:
        logger.warning("ai_artists proxy failed: %s", e)
        raise HTTPException(status_code=502, detail=f"Could not reach tool_service: {type(e).__name__}: {e}")
    if resp.status_code != 200:
        try:
            detail = resp.json().get("detail") or resp.text[:200]
        except ValueError:
            detail = resp.text[:200]
        raise HTTPException(status_code=resp.status_code if resp.status_code < 500 else 502,
                            detail=f"tool_service: {detail}")
    return resp.json()


def guard_auth(request: Request) -> dict:
    """What the page needs to send the toggle: whether a passphrase guards
    it, and the session's second token when this browser is unlocked.
    Reads the session without touching its idle clock: the page refreshes
    every minute and must not keep a /settings session alive."""
    if not settings_auth.stored_hash():
        return {"passphrase": False, "unlocked": True, "token": None}
    s = settings_auth.session_of(request) if settings_auth.hash_problem() is None else None
    return {"passphrase": True, "unlocked": s is not None, "token": s.token if s else None}


@router.get("/api/ai_artists")
async def ai_artists_data(request: Request):
    data = await _forward("GET", "/ai_artists")
    data["running"] = ai_artist_review.running()
    data["guard_auth"] = guard_auth(request)
    return data


class GuardToggle(BaseModel):
    on: bool


@router.post("/api/ai_artists/guard")
async def ai_artists_guard(request: Request, req: GuardToggle):
    if settings_auth.stored_hash():
        settings_auth.require(request)
    return await _forward("POST", "/ai_artists/guard", json={"on": req.on})


class Decision(BaseModel):
    key: str = Field(..., min_length=1, max_length=300)


@router.post("/api/ai_artists/{action}")
async def ai_artists_action(action: str, req: Decision):
    if action not in ("block", "dismiss", "unblock"):
        raise HTTPException(status_code=404, detail="Actions: block, dismiss, unblock.")
    return await _forward("POST", f"/ai_artists/decide/{action}", json={"key": req.key})


class RunRequest(BaseModel):
    cap: int | None = Field(None, ge=1, le=2000)


@router.post("/internal/ai_artists/run")
async def ai_artists_run(request: Request, req: RunRequest | None = None):
    refuse_if_proxied(request, "/internal/ai_artists/run")
    if not ai_artist_review.start(req.cap if req else None):
        return JSONResponse({"detail": "A review is already running."}, status_code=409)
    return JSONResponse({"detail": "Review started."}, status_code=202)


class CheckRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=300)
    force_agent: bool = False


@router.post("/internal/ai_artists/check")
async def ai_artists_check(request: Request, req: CheckRequest):
    """One artist through facts, signal and (when there is a signal, or
    force_agent) the agent and the verdict check. Writes nothing."""
    refuse_if_proxied(request, "/internal/ai_artists/check")
    cfg = config_loader.current().tuning.ai_artist_review
    token = model_lock.batch.set(True)
    try:
        out = await ai_artist_review.review_one(req.name, cfg, write=False, force_agent=req.force_agent)
    finally:
        model_lock.batch.reset(token)
    return dataclasses.asdict(out)
