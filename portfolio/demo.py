"""A made-up portfolio, for trying the app without any keys. The tickers are real, but every price, trade and amount is invented."""
from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from portfolio import db
from portfolio.calc import BROKERS
from portfolio.rebuild import rebuild

ID = {name: key for key, name in BROKERS.items()}
DAYS = 800

# ticker: (kind, what it cost so many days ago). Prices in between are filled in.
PRICES = {
    "WMT": ("stock", {800: 62, 400: 88, 200: 110, 60: 131, 0: 138}),
    "NKE": ("stock", {800: 40, 300: 71, 190: 96, 60: 60, 0: 52}),
    "JPM": ("stock", {800: 150, 420: 210, 260: 188, 100: 240, 0: 262}),
    "KO": ("stock", {800: 24, 350: 31, 120: 45, 30: 38, 0: 41}),
    "TGT": ("stock", {800: 90, 330: 128, 150: 84, 0: 47}),
    "SBUX": ("stock", {800: 33, 200: 52, 70: 44, 25: 39, 0: 48}),
    "HD": ("stock", {800: 210, 365: 260, 90: 335, 0: 318}),
    "F": ("stock", {800: 18, 240: 22, 0: 27}),
    "VTI": ("etf", {800: 300, 400: 352, 180: 380, 45: 402, 0: 415}),
    "VTSAX": ("mutualfund", {800: 48, 0: 66}),
}
DIVIDEND = {"WMT": 0.42, "HD": 0.95, "VTI": 1.35}      # per share, every quarter

# id: (broker, name, type as SnapTrade names it, cash or margin, [(days ago, what, ticker, shares or dollars)])
ACCOUNTS = {
    "demo-rh-margin": ("Robinhood", "Individual", "INDIVIDUAL", "margin", [
        (790, "CONTRIBUTION", None, 18000), (780, "BUY", "WMT", 120), (770, "BUY", "NKE", 150), (430, "CONTRIBUTION", None, 6000),
        (410, "BUY", "HD", 20), (300, "BUY", "NKE", 160), (296, "BUY", "JPM", 70), (205, "SELL", "NKE", 180), (160, "BUY", "SBUX", 260),
        (118, "SELL", "JPM", 40), (98, "SELL", "NKE", 130), (88, "SELL", "HD", 20), (28, "SELL", "SBUX", 260), (12, "BUY", "SBUX", 100),
        (9, "BUY", "VTI", 12)]),
    "demo-rh-cash": ("Robinhood", "Individual", "INDIVIDUAL", "cash", [(500, "CONTRIBUTION", None, 1500), (495, "BUY", "F", 60)]),
    "demo-fid": ("Fidelity", "Individual", "TODI", "cash", [
        (795, "CONTRIBUTION", None, 42000), (785, "BUY", "VTI", 60), (640, "BUY", "HD", 30), (420, "BUY", "TGT", 90), (240, "BUY", "WMT", 50),
        (150, "SELL", "TGT", 90), (92, "SELL", "HD", 18), (55, "BUY", "NKE", 60), (40, "SELL", "VTI", 15), (33, "SELL", "NKE", 60),
        (20, "BUY", "NKE", 40)]),
    "demo-et": ("E*Trade", "Individual", "INDIVIDUAL", "cash", [
        (760, "CONTRIBUTION", None, 21000), (750, "BUY", "KO", 300), (520, "BUY", "JPM", 25), (125, "SELL", "KO", 200), (70, "BUY", "HD", 15),
        (30, "BUY", "F", 200)]),
    "demo-ira": ("Fidelity", "Rollover IRA", "IRRL", "cash", [(700, "CONTRIBUTION", None, 15000), (690, "BUY", "VTSAX", 280), (15, "BUY", "SBUX", 10)]),
    "demo-hsa": ("Fidelity", "Health Savings Account", "HSA", "cash", [(720, "CONTRIBUTION", None, 5200), (700, "BUY", "VTSAX", 95)]),
}
TOTAL_ONLY = {"demo-401k": ("401(k)", "401K", 58200.0), "demo-espp": ("Stock plan", "ESPP", 3100.0)}       # no trades, only a value
# Sample text on purpose: the companies are real, so nothing here may read like a fact about them.
READS = [
    ("TGT", 6, "avoid", "Sample text, not about the real company. Claude's read says here why the price fell, going by recent news, and whether the "
                        "business still looks sound."),
    ("NKE", 3, "possible buy", "Sample text, not about the real company. A possible buy means the drop looks large next to the news. Only these are "
                               "sent to your phone."),
]


def _closes(symbol: str, today: date) -> dict[date, Decimal]:
    points = sorted(PRICES[symbol][1].items(), reverse=True)
    rng, wobble, out = random.Random(symbol), 0.0, {}
    for ago in range(DAYS, -1, -1):
        day = today - timedelta(days=ago)
        if day.weekday() > 4:
            continue
        (a, pa), (b, pb) = next((p, q) for p, q in zip(points, points[1:]) if p[0] >= ago >= q[0])
        wobble = wobble * 0.93 + rng.gauss(0, 0.009)
        price = math.exp(math.log(pa) + (math.log(pb) - math.log(pa)) * (a - ago) / (a - b) + wobble * min(1, ago / 5))
        out[day] = Decimal(f"{price:.2f}")
    return out


def build(path: Path, today: date) -> None:
    conn = db.connect(path)
    now = datetime.now(timezone.utc).isoformat()
    closes = {s: _closes(s, today) for s in PRICES}
    first = today - timedelta(days=DAYS)

    def close(symbol: str, day: date) -> Decimal:
        while day not in closes[symbol]:
            day -= timedelta(days=1)
        return closes[symbol][day]

    for symbol, days in closes.items():
        conn.executemany("INSERT INTO prices_daily VALUES (?,?,?,'demo')", [(symbol, d.isoformat(), str(p)) for d, p in days.items()])
        conn.execute("INSERT INTO price_checks(symbol, checked_day, last_day, first_asked) VALUES (?,?,?,?)",
                     (symbol, today.isoformat(), max(days).isoformat(), first.isoformat()))
        conn.execute("INSERT INTO quotes VALUES (?,?,?)", (symbol, str(days[max(days)]), f"{max(days)}T21:00:00+00:00"))

    number = 0
    for aid, (broker, name, raw_type, cash_or_margin, plan) in ACCOUNTS.items():
        _account(conn, aid, ID[broker], name, raw_type, cash_or_margin, now)
        todo = defaultdict(list)
        for ago, what, symbol, size in plan:
            day = today - timedelta(days=ago)
            todo[day - timedelta(days=max(0, day.weekday() - 4))].append((what, symbol, size))
        cash, held, cost, owed = Decimal(0), defaultdict(Decimal), defaultdict(Decimal), Decimal(0)

        def add(day, what, symbol, units, price, amount, text):
            nonlocal cash, number
            number += 1
            cash += amount
            conn.execute(
                """INSERT INTO transactions(record_key, account_id, date, datetime_utc, type, symbol, raw_symbol, instrument_kind, units, price, amount,
                   fee, currency, description, source, first_seen, last_seen, raw_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,'0','USD',?,'demo',?,?,'{}')""",
                (f"demo-{number}", aid, day.isoformat(), f"{day}T00:00:00Z", what, symbol, symbol, PRICES[symbol][0] if symbol else None,
                 str(units), str(price), str(amount), text, now, now))

        for n in range(DAYS + 1):
            day = first + timedelta(days=n)
            for what, symbol, size in todo[day]:
                size = Decimal(size)
                if symbol is None:
                    add(day, what, None, 0, 0, size, "Bank transfer")
                    continue
                price = close(symbol, day)
                if what == "BUY":
                    cost[symbol] += size * price
                    held[symbol] += size
                else:
                    cost[symbol] -= cost[symbol] / held[symbol] * size
                    held[symbol] -= size
                add(day, what, symbol, size if what == "BUY" else -size, price, -size * price if what == "BUY" else size * price, f"{what.title()} {symbol}")
            if day.day == 15 and day.month % 3 == 0:
                for symbol, each in DIVIDEND.items():
                    if held[symbol]:
                        add(day, "DIVIDEND", symbol, 0, 0, round(held[symbol] * Decimal(str(each)), 2), f"Dividend {symbol}")
            if day.day == 28 and cash > 0:
                add(day, "INTEREST", None, 0, 0, round(cash * Decimal("0.003"), 2), "Interest")
            owed += max(Decimal(0), -cash) * Decimal("0.055") / 365
            if cash_or_margin == "margin" and day.day == 20:
                if owed > 1:
                    add(day, "FEE", None, 0, 0, -round(owed, 2), "margin used")
                    owed = Decimal(0)
                if n > 420:
                    add(day, "FEE", None, 0, 0, Decimal(-5), "Robinhood Gold")
            if any(held.values()) or cash:
                total = cash + sum(u * close(s, day) for s, u in held.items())
                _balance(conn, aid, day, cash, total, cash_or_margin, now)
        conn.executemany(
            """INSERT INTO positions_daily(account_id, day, symbol, raw_symbol, instrument_kind, units, price, cost_basis, currency, cash_equivalent,
               raw_json) VALUES (?,?,?,?,?,?,?,?,'USD',0,'{}')""",
            [(aid, today.isoformat(), s, s, PRICES[s][0], str(u), str(close(s, today)), str(round(cost[s] / u, 4))) for s, u in held.items() if u])

    for aid, (name, raw_type, value) in TOTAL_ONLY.items():
        _account(conn, aid, ID["Fidelity"], name, raw_type, "cash", now)
        for n in range(DAYS + 1):
            grown = value * (0.72 + 0.28 * n / DAYS + 0.012 * math.sin(n / 19) * (n < DAYS))
            _balance(conn, aid, first + timedelta(days=n), Decimal(0), Decimal(f"{grown:.2f}"), "cash", now)

    for symbol, ago, verdict, text in READS:
        day = today - timedelta(days=ago)
        high = max(p for d, p in closes[symbol].items() if day - timedelta(days=365) <= d <= day)
        price = close(symbol, day)
        conn.execute("INSERT INTO alerts(symbol, trigger, claude_read, verdict, created_at) VALUES (?,?,?,?,?)",
                     (symbol, json.dumps({"drop": f"{(1 - price / high) * 100:.1f}", "close": str(price), "day": day.isoformat()}), text, verdict, day.isoformat()))
    conn.execute("INSERT INTO sync_runs(started_at, finished_at, day, trigger, ok, notes) VALUES (?,?,?,'scheduled',1,'made-up data')", (now, now, today.isoformat()))
    conn.commit()
    rebuild(conn, today)
    conn.close()


def _account(conn, aid: str, broker: str, name: str, raw_type: str, cash_or_margin: str, now: str) -> None:
    conn.execute("""INSERT INTO accounts(id, broker, name, number, kind, raw_type, cash_or_margin, status, currency, first_seen, last_seen, raw_json)
                    VALUES (?,?,?,'0000','investment',?,?,'open','USD',?,?,'{}')""", (aid, broker, name, raw_type, cash_or_margin, now, now))


def _balance(conn, aid: str, day: date, cash: Decimal, total: Decimal, cash_or_margin: str, now: str) -> None:
    conn.execute("""INSERT INTO balances_daily(account_id, day, cash, buying_power, margin_loan, total_value, cash_or_margin, written_at, raw_json)
                    VALUES (?,?,?,?,?,?,?,?,'{}')""",
                 (aid, day.isoformat(), str(max(cash, Decimal(0))), str(round(cash + total * Decimal("0.8"), 2)) if cash_or_margin == "margin" else str(max(cash, Decimal(0))),
                  str(max(-cash, Decimal(0))), str(total), cash_or_margin, now))
