"""Web page, Spotify sign-in, and the daily scheduler."""

import asyncio
import hashlib
import hmac
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import config, downloader, jobs, spotify, state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("playlist-sync")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
COOKIE = "ps_auth"


def next_run(now: datetime) -> datetime:
    hour, minute = (int(x) for x in config.CHECK_TIME.split(":", 1))
    run = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return run if run > now else run + timedelta(days=1)


async def scheduler() -> None:
    tz = ZoneInfo(config.TZ)
    while True:
        when = next_run(datetime.now(tz))
        state.update(next_check=when.isoformat(timespec="minutes"))
        log.info("Next check at %s", when)
        await asyncio.sleep(max(1, (when - datetime.now(tz)).total_seconds()))
        # If a download is running, wait for it rather than skip the day.
        while not jobs.start("check", scheduled=True):
            await asyncio.sleep(300)
        await asyncio.sleep(61)


@asynccontextmanager
async def lifespan(app: FastAPI):
    for d in (config.DATA_DIR, config.LIBRARY_DIR, config.ZIP_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for stale in config.ZIP_DIR.glob("*.part"):
        stale.unlink(missing_ok=True)
    if not (config.SECRET_KEY and config.ACCESS_CODE):
        log.warning("SECRET_KEY and ACCESS_CODE should both be set; the page is locked until they are")
    task = asyncio.create_task(scheduler())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _token() -> str:
    return hmac.new(config.SECRET_KEY.encode(), config.ACCESS_CODE.encode(), hashlib.sha256).hexdigest()


def authed(request: Request) -> bool:
    if not (config.SECRET_KEY and config.ACCESS_CODE):
        return False
    return hmac.compare_digest(request.cookies.get(COOKIE, ""), _token())


def login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse(request, "login.html", {"error": error})


@app.post("/login")
def login(code: str = Form(...)):
    if config.ACCESS_CODE and config.SECRET_KEY and hmac.compare_digest(code.strip(), config.ACCESS_CODE):
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(COOKIE, _token(), max_age=60 * 60 * 24 * 30, httponly=True,
                        samesite="lax", secure=config.PUBLIC_URL.startswith("https"))
        return resp
    return RedirectResponse("/login?error=1", status_code=303)


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    if not authed(request):
        return login_redirect()
    s = state.load()
    zips = [{"name": p.name, "mb": round(p.stat().st_size / 1e6, 1),
             "at": datetime.fromtimestamp(p.stat().st_mtime, ZoneInfo(config.TZ))}
            for p in downloader.list_zips()]
    return templates.TemplateResponse(request, "index.html", {
        "s": s, "cfg": config, "progress": dict(downloader.progress), "zips": zips,
        "spotify_configured": spotify.configured(), "spotify_connected": spotify.connected(),
        "ytm_private": config.YTM_AUTH_FILE.exists(), "cookies": config.YTDLP_COOKIES.exists(),
        "library_count": sum(1 for p in config.LIBRARY_DIR.glob("*") if p.suffix in downloader.AUDIO_EXTS),
    })


@app.get("/progress")
def progress(request: Request):
    if not authed(request):
        return JSONResponse({}, status_code=401)
    return dict(downloader.progress)


@app.post("/run/{kind}")
def run(kind: str, request: Request):
    if not authed(request):
        return login_redirect()
    if kind in {"check", "download"}:
        jobs.start(kind)
    return RedirectResponse("/", status_code=303)


@app.post("/ignore")
def ignore(request: Request, key: str = Form(...), undo: str = Form("")):
    if not authed(request):
        return login_redirect()
    ignored = set(state.load().get("ignored", []))
    (ignored.discard if undo else ignored.add)(key)
    s = state.update(ignored=sorted(ignored))
    # Drop the song from the shown report straight away; the next check recomputes it.
    report = s.get("last_report")
    if report and not undo:
        for side in ("only_spotify", "only_youtube"):
            report[side] = [t for t in report[side] if t["key"] != key]
        state.update(last_report=report)
    return RedirectResponse("/", status_code=303)


@app.get("/zips/{name}")
def get_zip(name: str, request: Request):
    if not authed(request):
        return login_redirect()
    for p in downloader.list_zips():
        if p.name == name:
            return FileResponse(p, media_type="application/zip", filename=p.name)
    return HTMLResponse("Not found", status_code=404)


@app.get("/spotify/login")
def spotify_login(request: Request):
    if not authed(request):
        return login_redirect()
    url, nonce = spotify.login_url()
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie("sp_state", nonce, max_age=600, httponly=True, samesite="lax",
                    secure=config.PUBLIC_URL.startswith("https"))
    return resp


@app.get("/spotify/callback")
def spotify_callback(request: Request, code: str = "", error: str = ""):
    if not authed(request):
        return login_redirect()
    nonce = request.query_params.get("state", "")
    if error or not code or not secrets.compare_digest(nonce, request.cookies.get("sp_state", "")):
        state.update(last_error=f"Spotify sign-in failed: {error or 'state mismatch'}")
        return RedirectResponse("/", status_code=303)
    try:
        spotify.exchange_code(code)
        state.update(last_error=None)
    except spotify.SpotifyError as exc:
        state.update(last_error=str(exc))
    return RedirectResponse("/", status_code=303)
