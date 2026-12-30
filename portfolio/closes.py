"""Past closing prices and stock splits from Tiingo, a batch at a time.

The free plan allows 50 requests an hour and one request covers one ticker, so each run
takes the tickers that have waited longest. Closes are stored as traded that day, not
adjusted. Splits go in their own table, which the calculations apply to older trades.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date, timedelta
from decimal import Decimal

import httpx

log = logging.getLogger("portfolio.closes")
BATCH = 45


class Tiingo:
    def __init__(self, key: str):
        self._http = httpx.Client(base_url="https://api.tiingo.com", headers={"Authorization": f"Token {key}"}, timeout=30)

    def daily(self, symbol: str, start: date) -> list[dict] | None:
        """None when Tiingo doesn't know the ticker."""
        r = self._http.get(f"/tiingo/daily/{symbol.replace('.', '-')}/prices",
                           params={"startDate": start.isoformat(), "columns": "date,close,splitFactor"})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()


def wanted(conn: sqlite3.Connection, today: date) -> list[tuple[str, date]]:
    """(ticker, first day needed) for every stock or ETF traded in the last 5 years, longest waiting first.

    A ticker needs closes from its first trade, and at least the past year for the 52-week high. When older
    trades are imported, or the year isn't complete, its closes are downloaded again from further back.
    """
    rows = conn.execute(
        """SELECT coalesce(s.symbol, t.symbol) AS symbol, min(t.date) AS first, max(t.date) AS last, c.checked_day, c.last_day, c.first_asked
           FROM transactions t LEFT JOIN symbol_aliases s ON s.alias = t.symbol
           LEFT JOIN price_checks c ON c.symbol = coalesce(s.symbol, t.symbol)
           WHERE t.type IN ('BUY','SELL','REI','LOAN') AND t.instrument_kind IN ('stock','etf','adr') AND t.symbol IS NOT NULL AND t.date <> ''
           GROUP BY 1 HAVING max(t.date) >= ? ORDER BY max(t.date) DESC""", ((today - timedelta(days=5 * 366)).isoformat(),))
    out, year_ago = [], (today - timedelta(days=366)).isoformat()
    for r in rows:
        need = min(r["first"], year_ago)
        if r["first_asked"] is None or need < r["first_asked"]:
            out.append((r["checked_day"] or "", r["symbol"], need))
        elif r["checked_day"] < today.isoformat():
            start = (date.fromisoformat(r["last_day"]) + timedelta(days=1)).isoformat() if r["last_day"] else need
            out.append((r["checked_day"], r["symbol"], start))
    out.sort(key=lambda x: x[0])
    return [(symbol, date.fromisoformat(start)) for _, symbol, start in out]


def update(conn: sqlite3.Connection, source, today: date, limit: int = BATCH) -> dict:
    """Commits after each ticker, so stopping early loses nothing."""
    todo = wanted(conn, today)
    done, unknown, stopped = 0, [], None
    for symbol, start in todo[:limit]:
        try:
            rows = source.daily(symbol, min(start, today))
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            stopped = "hourly limit reached" if code == 429 else "key refused" if code in (401, 403) else f"error {code}"
            break
        except httpx.HTTPError as e:
            stopped = type(e).__name__
            break
        if rows is None:
            unknown.append(symbol)
        rows = rows or []
        conn.executemany("INSERT OR REPLACE INTO prices_daily(symbol, day, close, source) VALUES (?,?,?,'tiingo')",
                         [(symbol, r["date"][:10], str(r["close"])) for r in rows])
        conn.executemany("INSERT OR REPLACE INTO splits(symbol, day, ratio) VALUES (?,?,?)",
                         [(symbol, r["date"][:10], str(Decimal(str(r["splitFactor"])))) for r in rows if r["splitFactor"] not in (0, 1)])
        conn.execute("""INSERT INTO price_checks(symbol, checked_day, last_day, first_asked) VALUES (?,?,?,?) ON CONFLICT(symbol) DO UPDATE
                        SET checked_day=excluded.checked_day, last_day=coalesce(excluded.last_day, last_day),
                            first_asked=min(coalesce(first_asked, excluded.first_asked), excluded.first_asked)""",
                     (symbol, today.isoformat(), max((r["date"][:10] for r in rows), default=None), min(start, today).isoformat()))
        conn.commit()
        done += 1
    return {"done": done, "left": len(todo) - done, "unknown": unknown, "stopped": stopped}
