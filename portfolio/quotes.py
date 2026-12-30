"""Live US prices from Finnhub, only while someone has the app open.

Up to 50 tickers stream. The rest are asked for one at a time, slowly enough to stay
under the free plan's 60 calls a minute. When the market is closed each ticker is
fetched once after the close and then left alone.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time as clock, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger("portfolio.quotes")
NEW_YORK = ZoneInfo("America/New_York")
OPENS, CLOSES, SETTLED = clock(9, 30), clock(16, 0), clock(16, 5)
STREAM_LIMIT = 50
CALL_GAP = 1.25                              # seconds, so at most 48 calls a minute
APP_CLOSED_AFTER = timedelta(seconds=90)     # screens ask at least once a minute while open
LIVE_KINDS = {"stock", "etf", "adr"}         # not crypto: coins share tickers with stocks. Funds have no live price.


@dataclass(frozen=True)
class Quote:
    price: Decimal
    at: datetime

    @property
    def day(self) -> str:
        return self.at.astimezone(NEW_YORK).date().isoformat()


def clock_open(now: datetime) -> bool:
    ny = now.astimezone(NEW_YORK)
    return ny.weekday() < 5 and OPENS <= ny.time() < CLOSES


def last_close(now: datetime) -> datetime:
    """The latest weekday 4:05 PM in New York. On a holiday this only costs one extra round of calls."""
    day = now.astimezone(NEW_YORK)
    at = datetime.combine(day.date(), SETTLED, NEW_YORK)
    while at > day or at.weekday() > 4:
        at = datetime.combine(at.date() - timedelta(days=1), SETTLED, NEW_YORK)
    return at.astimezone(timezone.utc)


def session_start(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(NEW_YORK).date(), OPENS, NEW_YORK).astimezone(timezone.utc)


def load(conn: sqlite3.Connection) -> dict[str, Quote]:
    return {r["symbol"]: Quote(Decimal(r["price"]), datetime.fromisoformat(r["as_of"]))
            for r in conn.execute("SELECT * FROM quotes WHERE price IS NOT NULL AND as_of IS NOT NULL")}


class Refused(Exception):
    """Finnhub does not accept the key."""


class SlowDown(Exception):
    """Too many calls."""


class Finnhub:
    def __init__(self, key: str):
        self._key = key
        # The key goes in a header, so it can't end up in a logged address.
        self._http = httpx.Client(base_url="https://finnhub.io/api/v1", headers={"X-Finnhub-Token": key}, timeout=10)

    def _get(self, path: str, **params) -> dict | None:
        r = self._http.get(path, params=params)
        if r.status_code == 401:
            raise Refused
        if r.status_code == 429:
            raise SlowDown
        if r.status_code in (403, 404):      # this ticker is not on the free plan
            return None
        r.raise_for_status()
        return r.json()

    def quote(self, symbol: str) -> Quote | None:
        q = self._get("/quote", symbol=symbol)
        if not q or not q.get("c") or not q.get("t"):    # unknown tickers come back as zeros
            return None
        return Quote(Decimal(str(q["c"])), datetime.fromtimestamp(q["t"], timezone.utc))

    def market_open(self) -> bool:
        return bool((self._get("/stock/market-status", exchange="US") or {}).get("isOpen"))

    def news(self, symbol: str, start: date, end: date) -> list[dict]:
        """Recent headlines, newest first, shortened."""
        rows = self._get("/company-news", symbol=symbol, **{"from": start.isoformat(), "to": end.isoformat()}) or []
        rows.sort(key=lambda n: -(n.get("datetime") or 0))
        return [{"day": datetime.fromtimestamp(n["datetime"], timezone.utc).date().isoformat(), "source": str(n.get("source") or "")[:60],
                 "headline": str(n.get("headline") or "")[:300], "summary": str(n.get("summary") or "")[:600]}
                for n in rows if n.get("datetime") and n.get("headline")]

    def stream(self, wanted: Callable[[], list[str]], on_trade: Callable[[str, Quote], None]) -> None:
        """Runs until wanted() is empty."""
        from websockets.sync.client import connect

        with connect(f"wss://ws.finnhub.io?token={self._key}", open_timeout=10, logger=_silent) as ws:
            have: set[str] = set()
            while want := set(wanted()):
                for s in have - want:
                    ws.send(json.dumps({"type": "unsubscribe", "symbol": s}))
                for s in want - have:
                    ws.send(json.dumps({"type": "subscribe", "symbol": s}))
                have = want
                try:
                    message = json.loads(ws.recv(timeout=2))
                except TimeoutError:
                    continue
                for t in message.get("data") or [] if message.get("type") == "trade" else []:
                    if t["s"] in want and t["p"] > 0:
                        on_trade(t["s"], Quote(Decimal(str(t["p"])), datetime.fromtimestamp(t["t"] / 1000, timezone.utc)))


_silent = logging.getLogger("portfolio.quotes.stream")   # its messages can contain the address with the key
_silent.addHandler(logging.NullHandler())
_silent.propagate = False


class LiveQuotes:
    def __init__(self, source, db_path: Path, symbols: Callable[[sqlite3.Connection], list[str]],
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.source, self.db_path, self._symbols, self.now = source, db_path, symbols, now
        self.symbols: list[str] = []         # most wanted first
        self.fetched: dict[str, datetime] = {}
        self.missing: set[str] = set()
        self.error: str | None = None
        self._quotes: dict[str, Quote] = {}
        self._dirty: set[str] = set()
        self._lock = threading.Lock()
        self._used: datetime | None = None
        self._wake = threading.Event()
        self._listed = self._saved = self._asked_market = datetime.min.replace(tzinfo=timezone.utc)
        self._market_says = True
        self._streaming = False
        with self._db() as conn:
            self._quotes = load(conn)

    # -- what the screens use ---------------------------------------------------------
    def touch(self) -> None:
        self._used = self.now()
        self._wake.set()

    def quotes(self) -> dict[str, Quote]:
        with self._lock:
            return dict(self._quotes)

    def state(self) -> dict:
        at = max((q.at for q in self.quotes().values()), default=None)
        waiting = sum(1 for s in self.symbols if s not in self.fetched)
        waiting = waiting or int(not self.symbols and self.error is None)      # just started: the list isn't ready yet
        return {"as_of": at.isoformat() if at else None, "open": self.is_open(), "waiting": waiting, "error": self.error}

    # -- what to fetch next -----------------------------------------------------------
    def in_use(self) -> bool:
        return self._used is not None and self.now() - self._used < APP_CLOSED_AFTER

    def is_open(self) -> bool:
        return clock_open(self.now()) and self._market_says

    def streamed(self) -> list[str]:
        return [s for s in self.symbols if s not in self.missing][:STREAM_LIMIT]

    def next_due(self) -> str | None:
        never = [s for s in self.symbols if s not in self.fetched]
        if never:
            return never[0]
        now, is_open = self.now(), self.is_open()
        live = set(self.streamed()) if self._streaming else set()

        def due(s: str) -> bool:
            if s in self.missing or not is_open:
                return self.fetched[s] < last_close(now)
            if s in live:                    # the stream keeps it fresh after one starting price
                return self.fetched[s] < session_start(now)
            return now - self.fetched[s] > timedelta(seconds=15)

        return min((s for s in self.symbols if due(s)), key=self.fetched.__getitem__, default=None)

    def put(self, symbol: str, q: Quote) -> None:
        with self._lock:
            old = self._quotes.get(symbol)
            if old is None or q.at >= old.at:
                self._quotes[symbol] = q
                self._dirty.add(symbol)

    # -- background work --------------------------------------------------------------
    def start(self) -> None:
        for work in (self._poll, self._stream):
            threading.Thread(target=work, daemon=True, name=work.__name__).start()

    def step(self) -> float:
        """One piece of work. Returns how many seconds to wait before the next."""
        now = self.now()
        try:
            if now - self._listed > timedelta(minutes=5):
                with self._db() as conn:
                    self.symbols = self._symbols(conn)
                self._listed = now
            if clock_open(now) and now - self._asked_market > timedelta(minutes=5 if self._market_says else 1):
                self._asked_market = now
                self._market_says = self.source.market_open()     # knows about holidays and short days
                return CALL_GAP
            symbol = self.next_due()
            if symbol:
                q = self.source.quote(symbol)
                self.fetched[symbol] = now
                if q:
                    self.missing.discard(symbol)
                    self.put(symbol, q)
                else:
                    self.missing.add(symbol)
                self.error = None
            if now - self._saved > timedelta(seconds=30) or not symbol:
                self.save()
            return CALL_GAP if symbol else 2
        except Refused:
            self.error = "Finnhub did not accept the key in .env, so prices are not live."
            return 300
        except SlowDown:
            return 60
        except (httpx.HTTPError, sqlite3.Error, ValueError) as e:
            log.warning("prices: %s", type(e).__name__)
            self.error = "Live prices are not updating right now."
            return 10

    def save(self) -> None:
        self._saved = self.now()
        with self._lock:
            rows = [(s, str(self._quotes[s].price), self._quotes[s].at.isoformat()) for s in self._dirty]
            self._dirty.clear()
        if not rows:
            return
        try:
            with self._db() as conn:
                conn.executemany("INSERT INTO quotes(symbol, price, as_of) VALUES (?,?,?) "
                                 "ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, as_of=excluded.as_of", rows)
        except sqlite3.OperationalError:     # a sync is writing: try again on the next save
            with self._lock:
                self._dirty.update(r[0] for r in rows)

    def _db(self):
        return _Connection(self.db_path)

    def _poll(self) -> None:
        while True:
            if not self.in_use():
                self.save()
                self._wake.clear()
                self._wake.wait()
            time.sleep(self.step())

    def _stream(self) -> None:
        wait = 5
        while True:
            if not (self.in_use() and self.is_open() and self.symbols):
                time.sleep(2)
                continue
            try:
                self._streaming = True
                self.source.stream(lambda: self.streamed() if self.in_use() and self.is_open() else [], self.put)
                wait = 5
            except Exception as e:           # never log the message: it can contain the address with the key
                log.warning("price stream: %s", type(e).__name__)
                self._streaming = False      # poll everything until it is back
                time.sleep(wait)
                wait = min(wait * 2, 120)
            finally:
                self._streaming = False


class _Connection:
    def __init__(self, path: Path):
        self.path = path

    def __enter__(self) -> sqlite3.Connection:
        self.conn = sqlite3.connect(self.path, timeout=5)
        self.conn.row_factory = sqlite3.Row
        return self.conn

    def __exit__(self, kind, exc, tb) -> None:
        if kind is None:
            self.conn.commit()
        self.conn.close()
