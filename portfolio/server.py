"""The web server: a small JSON API plus the built web app. Listens on this PC only.

The phone comes in through `tailscale serve`, which passes requests on from the private network.
"""
import io
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from portfolio import backup, db, imports, views
from portfolio.auth import COOKIE, IDLE_SECONDS, Auth
from portfolio.quotes import LiveQuotes
from portfolio.config import PROJECT_ROOT, Settings
from portfolio.plain import today_central
from portfolio.rebuild import rebuild

WEB_DIR = PROJECT_ROOT / "web" / "dist"
Range = Literal["3M", "6M", "YTD", "1Y", "2Y", "5Y"]
Broker = Literal["All", "Robinhood", "Fidelity", "E*Trade"]
SYNC_GIVES_UP = timedelta(minutes=30)
LOCAL = ("127.0.0.1", "localhost")
# What the sign-in page and the home screen icon need. None of it holds any data.
PUBLIC_FILES = ("manifest.webmanifest", "icon-192.png", "icon-512.png", "apple-touch-icon.png")
OPEN_PATHS = {"/", "/api/login", *(f"/{f}" for f in PUBLIC_FILES)}


class Tier(BaseModel):
    up_to: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0, le=100)


class SettingsIn(BaseModel):
    drop_limit_pct: Decimal = Field(gt=0, lt=100)
    weight_yellow_pct: Decimal = Field(gt=0, lt=100)
    weight_red_pct: Decimal = Field(gt=0, le=100)
    rate_tiers: list[Tier] = Field(min_length=1, max_length=10)


class DropLimit(BaseModel):
    pct: Decimal = Field(gt=0, lt=100)


class Included(BaseModel):
    on: bool


class Login(BaseModel):
    password: str = Field(max_length=200)


def create_app(settings: Settings, today: Callable[[], date] = today_central,
               start_sync: Callable[[], None] | None = None, live: LiveQuotes | None = None) -> FastAPI:
    app = FastAPI(title="Portfolio", docs_url=None, redoc_url=None, openapi_url=None)
    # Refuse requests that reach this PC under another site's name.
    # Without a password only this PC gets in, so the phone's address isn't accepted.
    auth = Auth(settings.app_password, settings.db_path.parent / "session.key") if settings.app_password else None
    phone = [settings.phone_host] if auth and settings.phone_host else []
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*LOCAL, *phone])

    def keep_signed_in(request: Request, response) -> None:
        response.set_cookie(COOKIE, auth.token(), max_age=IDLE_SECONDS, httponly=True, samesite="strict",
                            secure=request.url.hostname not in LOCAL)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        path = request.scope["path"]
        signed_in = auth is None or auth.valid(request.cookies.get(COOKIE))
        if "tailscale-funnel-request" in request.headers:      # someone put the app on the public internet
            response = JSONResponse({"detail": "Not available"}, 403)
        elif not signed_in and path not in OPEN_PATHS and not path.startswith("/assets/"):
            response = JSONResponse({"detail": "Sign in first."}, 401)
        else:
            response = await call_next(request)
            if auth and signed_in and path.startswith("/api/") and path not in ("/api/login", "/api/logout"):
                keep_signed_in(request, response)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def reader() -> Iterator[sqlite3.Connection]:
        conn = db.connect_readonly(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def from_app(x_portfolio: Annotated[str | None, Header()] = None) -> None:
        """Changes need a header that other websites cannot add."""
        if x_portfolio != "1":
            raise HTTPException(403, "Not from the app")

    Conn = Annotated[sqlite3.Connection, Depends(reader)]
    pick = lambda broker: None if broker == "All" else broker  # noqa: E731

    def with_prices(screen: Callable, *args) -> dict:
        """Opening or refreshing a screen is what keeps live prices running."""
        if live is None:
            return {**screen(*args), "prices": None}
        live.touch()
        return {**screen(*args, live.quotes()), "prices": live.state()}

    @app.post("/api/login", dependencies=[Depends(from_app)])
    def login(body: Login, request: Request, response: Response):
        if auth:
            right, wait = auth.try_password(body.password)
            if wait:
                raise HTTPException(429, f"Too many wrong tries. Wait {-(-wait // 60)} min and try again.")
            if not right:
                raise HTTPException(403, "Wrong password.")
            keep_signed_in(request, response)
        return {"ok": True}

    @app.post("/api/logout", dependencies=[Depends(from_app)])
    def logout(response: Response):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/overview")
    def overview(conn: Conn, range: Range = "YTD"):
        return with_prices(views.overview, conn, range, today())

    @app.get("/api/sold")
    def sold(conn: Conn, range: Range = "YTD", broker: Broker = "All"):
        return with_prices(views.sold, conn, range, today(), pick(broker))

    @app.get("/api/sold/{symbol}")
    def history(conn: Conn, symbol: str, range: Range = "YTD", broker: Broker = "All", earlier: Annotated[int, Query(ge=0, le=50)] = 0):
        return views.history(conn, symbol, range, today(), pick(broker), earlier)

    @app.get("/api/holdings")
    def holdings(conn: Conn, broker: Broker = "All"):
        return with_prices(views.holdings, conn, today(), pick(broker))

    @app.get("/api/alerts")
    def alerts(conn: Conn):
        return {**views.alerts(conn, today()), "claude": settings.claude_reads, "phone": bool(settings.ntfy_topic)}

    @app.put("/api/alerts/limit", dependencies=[Depends(from_app)])
    def save_limit(body: DropLimit):
        with _writer(settings) as conn:
            conn.execute("UPDATE settings SET value=? WHERE key='drop_limit_pct'", (str(body.pct),))
        return {"ok": True}

    @app.get("/api/export")
    def export(conn: Conn):
        """Every trade and payment on file, as a spreadsheet."""
        out = io.StringIO()
        backup.write_trades(conn, out)
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="trades-{today().isoformat()}.csv"'})

    @app.post("/api/import", dependencies=[Depends(from_app)])
    async def import_csv(request: Request, account: str = "", save: bool = False):
        """The file is sent twice: once for the preview and again to save it. Nothing is kept in between."""
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > imports.MAX_BYTES:
                raise HTTPException(413, "That file is too large.")
        return await run_in_threadpool(_import, settings, data, account or None, save, today())

    @app.get("/api/settings")
    def read_settings(conn: Conn):
        accts = [{"id": a["id"], "name": a["name"], "can_import": imports.can_import(a["row"]["broker"]), "value": views.num(a["value"]), "on": a["on"]} for a in views.accounts(conn, live.quotes() if live else None)]
        return {**views.app_settings(conn), "accounts": accts, "status": views.status(conn), "syncing": _running(conn),
                "password": auth is not None}

    @app.put("/api/settings", dependencies=[Depends(from_app)])
    def save_settings(body: SettingsIn):
        if body.weight_red_pct <= body.weight_yellow_pct:
            raise HTTPException(422, "The red limit must be higher than the yellow limit.")
        ups = [t.up_to for t in body.rate_tiers]
        if ups != sorted(set(ups)):
            raise HTTPException(422, "Each loan size must be larger than the one above it.")
        tiers = json.dumps([{"up_to": str(t.up_to), "rate": str(t.rate)} for t in body.rate_tiers])
        with _writer(settings) as conn:
            for key, value in (("drop_limit_pct", body.drop_limit_pct), ("weight_yellow_pct", body.weight_yellow_pct),
                               ("weight_red_pct", body.weight_red_pct), ("robinhood_rate_tiers", tiers)):
                conn.execute("UPDATE settings SET value=? WHERE key=?", (str(value), key))
        return {"ok": True}

    @app.put("/api/accounts/{account_id}", dependencies=[Depends(from_app)])
    def include_account(account_id: str, body: Included):
        with _writer(settings) as conn:
            done = conn.execute("UPDATE accounts SET include_in_net_worth=? WHERE id=?", (int(body.on), account_id)).rowcount
        if not done:
            raise HTTPException(404, "No such account")
        return {"ok": True}

    starting = threading.Lock()

    @app.post("/api/sync", dependencies=[Depends(from_app)], status_code=202)
    def sync_now(conn: Conn):
        if _running(conn) or not starting.acquire(blocking=False):
            return {"started": False}

        def work():
            try:
                (start_sync or (lambda: _sync(settings)))()
            finally:
                starting.release()

        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    @app.get("/api/sync")
    def sync_state(conn: Conn):
        return {"syncing": starting.locked() or _running(conn), "status": views.status(conn)}

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    def unknown(rest: str):
        raise HTTPException(404, "Not found")

    if (WEB_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")

        for name in PUBLIC_FILES:
            app.add_api_route(f"/{name}", lambda name=name: FileResponse(WEB_DIR / name), include_in_schema=False)

        @app.get("/")
        def page():
            return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})
    return app


class _writer:
    """A short write that waits its turn. A sync can hold the database for up to a minute."""

    def __init__(self, settings: Settings):
        self.path: Path = settings.db_path

    def __enter__(self) -> sqlite3.Connection:
        self.conn = sqlite3.connect(self.path, timeout=5)
        return self.conn

    def __exit__(self, kind, exc, tb) -> None:
        if kind is None:
            self.conn.commit()
        self.conn.close()
        if kind is sqlite3.OperationalError and "locked" in str(exc):
            raise HTTPException(503, "A sync is running. Try again in a minute.") from exc


def _import(settings: Settings, data: bytes, account: str | None, save: bool, day: date) -> dict:
    with _writer(settings) as conn:
        conn.row_factory = sqlite3.Row
        if save and _running(conn):
            raise HTTPException(503, "A sync is running. Try again in a minute.")
        try:
            found = imports.preview(conn, imports.decode(data), account)
        except imports.BadFile as e:
            raise HTTPException(422, str(e)) from None
        shown = imports.summary(conn, found)
        if save and found.new:
            imports.save(conn, found)
            rebuild(conn, day)
        return {**shown, "saved": save and bool(found.new)}


def _running(conn: sqlite3.Connection) -> bool:
    r = conn.execute("SELECT started_at, finished_at FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
    if r is None or r["finished_at"]:
        return False
    return datetime.now(timezone.utc) - datetime.fromisoformat(r["started_at"]) < SYNC_GIVES_UP


def _sync(settings: Settings) -> None:
    from portfolio.cli import sync_once

    sync_once(settings, today_central(), trigger="manual")
