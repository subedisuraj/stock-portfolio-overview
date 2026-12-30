"""What each screen shows, as plain dictionaries. Read-only: nothing here writes to the database."""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from portfolio import alerts as drops, calc, margin, quotes as live_quotes, wash
from portfolio.calc import BROKERS, ZERO, _dec, broker_name
from portfolio.quotes import LIVE_KINDS, Quote

BROKER_NAMES = tuple(BROKERS.values())
NO_COST_TYPES = {"401K", "ESPP"}           # use their total values only
NOT_TRADING = {"401K", "ESPP", "HSA", "IRRL", "DIGITALASSET"}
STALE_AFTER = timedelta(hours=36)
Quotes = dict[str, Quote] | None              # None: use the ones saved in the database


def num(d: Decimal | None) -> float | None:
    return None if d is None else float(round(d, 4))


# -- accounts and latest data -------------------------------------------------------

def account_label(a: sqlite3.Row) -> str:
    broker, kind, name = broker_name(a["broker"]), (a["raw_type"] or "").upper(), a["name"] or ""
    special = {"401K": "Fidelity 401(k)", "ESPP": "Stock plan (ESPP)", "HSA": "Fidelity HSA",
               "IRRL": "Fidelity Rollover IRA", "DIGITALASSET": "Robinhood Crypto"}
    if kind in special:
        return special[kind]
    if name.startswith("Cash Management"):
        return "Fidelity Cash Management"
    if broker == "Robinhood" and kind == "INDIVIDUAL":
        return "Robinhood margin" if a["cash_or_margin"] == "margin" else "Robinhood cash"
    if kind in ("INDIVIDUAL", "TODI"):
        return f"{broker} Individual"
    return name


def accounts(conn: sqlite3.Connection, quotes: Quotes = None) -> list[dict]:
    """Every account with a value or a history, largest first.

    The value is the latest saved balance, moved by what live prices did to its holdings since.
    """
    out, moved = [], defaultdict(lambda: ZERO)
    for p in latest_positions(conn, quotes):
        if p["live"] and p["saved_price"]:
            moved[p["account_id"]] += (p["price"] - p["saved_price"]) * p["units"]
    for a in conn.execute("SELECT * FROM accounts"):
        b = conn.execute("SELECT * FROM balances_daily WHERE account_id=? ORDER BY day DESC LIMIT 1", (a["id"],)).fetchone()
        value = _dec(b["total_value"]) if b else _dec(a["net_value"])
        history = conn.execute("SELECT 1 FROM transactions WHERE account_id=? LIMIT 1", (a["id"],)).fetchone()
        if not value and not history:
            continue
        out.append({"row": a, "balance": b, "value": value + moved[a["id"]], "id": a["id"], "name": account_label(a),
                    "broker": broker_name(a["broker"]), "on": bool(a["include_in_net_worth"])})
    out.sort(key=lambda x: -x["value"])
    return out


def latest_positions(conn: sqlite3.Connection, quotes: Quotes = None) -> list[dict]:
    """Holdings from each account's newest saved day.

    An account with no rows on the last good day holds nothing. Older rows are
    only used when the newest sync could not download that account.
    """
    good = conn.execute("SELECT max(day) FROM sync_runs WHERE ok=1").fetchone()[0] or ""
    aliases = {r["alias"]: r["symbol"] for r in conn.execute("SELECT alias, symbol FROM symbol_aliases")}
    quotes = live_quotes.load(conn) if quotes is None else quotes
    out = []
    for r in conn.execute(
        """SELECT p.*, a.broker, a.raw_type FROM positions_daily p JOIN accounts a ON a.id = p.account_id
           WHERE p.day = (SELECT max(day) FROM positions_daily q WHERE q.account_id = p.account_id) AND p.day >= ?""", (good,)
    ):
        symbol = r["symbol"].split("#")[0]     # the sync adds #n when a broker lists one ticker twice
        symbol, saved = aliases.get(symbol, symbol), _dec(r["price"]) or None
        # A coin or fund can share its ticker with a stock, so only stocks and ETFs take a live price.
        q = quotes.get(symbol) if r["instrument_kind"] in LIVE_KINDS else None
        live = q is not None and q.day >= r["day"]      # an older quote loses to what the broker reported since
        out.append({"account_id": r["account_id"], "broker": broker_name(r["broker"]), "raw_type": (r["raw_type"] or "").upper(),
                    "symbol": symbol, "kind": r["instrument_kind"], "units": _dec(r["units"]),
                    "price": q.price if live else saved, "saved_price": saved, "live": live, "cost": None if r["cost_basis"] is None else _dec(r["cost_basis"]),
                    "cash": bool(r["cash_equivalent"])})
    return out


def prices_now(conn: sqlite3.Connection, positions: list[dict], quotes: Quotes = None) -> dict[str, Decimal]:
    """One price per stock: the live one, or for tickers still held, a newer one from the broker."""
    prices = {s: q.price for s, q in (live_quotes.load(conn) if quotes is None else quotes).items()}
    for p in sorted(positions, key=lambda p: p["units"]):   # the largest holding wins
        if p["price"] and p["kind"] != "crypto":
            prices[p["symbol"]] = p["price"]
    return prices


def live_symbols(conn: sqlite3.Connection, today: date) -> list[str]:
    """Tickers that need a live price, most wanted first: what is held, by value, then what was sold, newest first."""
    held = [p for p in latest_positions(conn) if p["kind"] in LIVE_KINDS and p["units"]]
    held.sort(key=lambda p: -abs((p["price"] or ZERO) * p["units"]))
    kinds = {r["symbol"] for r in conn.execute(
        "SELECT DISTINCT coalesce(s.symbol, t.symbol) AS symbol FROM transactions t LEFT JOIN symbol_aliases s ON s.alias = t.symbol "
        "WHERE t.instrument_kind IN ('stock','etf','adr') AND t.symbol IS NOT NULL")}
    sales = calc.sales_in(calc.build_book(calc.load_fills(conn, today)), "5Y", today)
    return list(dict.fromkeys([p["symbol"] for p in held] + [t.symbol for t in reversed(sales) if t.symbol in kinds]))


def has_usable_cost(p: dict) -> bool:
    return not p["cash"] and p["cost"] is not None and p["raw_type"] not in NO_COST_TYPES


def status(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    last = conn.execute("SELECT * FROM sync_runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    good = conn.execute("SELECT finished_at FROM sync_runs WHERE ok=1 ORDER BY id DESC LIMIT 1").fetchone()
    as_of = good["finished_at"] if good else None
    warning = None
    if as_of is None:
        warning = "No data yet. Open Settings and tap Sync now."
    elif not last["ok"]:
        warning = "The last sync did not finish. Some numbers may be out of date."
    elif now - datetime.fromisoformat(as_of) > STALE_AFTER:
        warning = "No sync in over a day. Numbers may be out of date."
    closed = [r["name"] for r in conn.execute("SELECT name FROM accounts WHERE status IS NOT NULL AND lower(status) <> 'open'")]
    if closed and not warning:
        warning = "Check the connection for: " + ", ".join(closed)
    return {"as_of": as_of, "warning": warning}


def app_settings(conn: sqlite3.Connection) -> dict:
    s = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    return {"drop_limit_pct": float(s["drop_limit_pct"]), "weight_yellow_pct": float(s["weight_yellow_pct"]),
            "weight_red_pct": float(s["weight_red_pct"]),
            "rate_tiers": [{"up_to": float(t["up_to"]), "rate": float(t["rate"])} for t in json.loads(s["robinhood_rate_tiers"])]}


# -- Alerts ----------------------------------------------------------------------------

RETIREMENT = ("IRA", "IRRL", "ROTH", "401K", "HSA")        # losses there are never deducted
IRA = ("IRA", "IRRL", "ROTH")


def _is(raw_type: str | None, words: tuple[str, ...]) -> bool:
    return any(w in (raw_type or "").upper() for w in words)


def tax_start(today: date) -> date:
    """This year, and until the end of April last year too, while its tax return is still open."""
    return date(today.year - (today.month <= 4), 1, 1)


def alerts(conn: sqlite3.Connection, today: date) -> dict:
    limit = app_settings(conn)["drop_limit_pct"]
    found, unknown = drops.fallen(conn, today)
    past = drops.last_alerts(conn)
    hits = []
    for f in found:
        if f.drop < limit:
            break
        a = past.get(f.symbol)
        hits.append({"symbol": f.symbol, "drop": num(f.drop), "close": num(f.close), "day": f.day.isoformat(), "high": num(f.high),
                     "high_day": f.high_day.isoformat(),
                     "read": a and {"text": a["claude_read"], "verdict": a["verdict"], "day": a["created_at"][:10]}})
    fills = calc.load_fills(conn, today)
    accts = {a["id"]: a for a in conn.execute("SELECT * FROM accounts")}
    tax_free = {i for i, a in accts.items() if _is(a["raw_type"], RETIREMENT)}
    washes = []
    for w in wash.possible(calc.build_book(fills), fills, tax_start(today), today, tax_free):
        buys = {(f.day, f.account_id): {"broker": f.broker, "day": f.day.isoformat(), "ira": _is(accts[f.account_id]["raw_type"], IRA)}
                for f in w.buys}
        washes.append({"symbol": w.symbol, "broker": broker_name(accts[w.account_id]["broker"]), "day": w.sold.isoformat(), "loss": num(w.loss),
                       "buys": [buys[k] for k in sorted(buys)]})
    return {"status": status(conn), "limit": limit, "hits": hits, "no_prices": unknown, "wash_since": tax_start(today).isoformat(), "washes": washes}


# -- Overview --------------------------------------------------------------------------

def _margin_costs(conn: sqlite3.Connection, start: date, today: date) -> tuple[Decimal, Decimal]:
    """(margin interest, Gold fees). Both arrive as FEE rows and differ only in the description."""
    interest = gold = ZERO
    for r in conn.execute("SELECT amount, description FROM transactions WHERE type='FEE' AND date BETWEEN ? AND ?",
                          (start.isoformat(), today.isoformat())):
        text = (r["description"] or "").lower()
        if "margin used" in text:
            interest += abs(_dec(r["amount"]))
        elif "gold" in text:
            gold += abs(_dec(r["amount"]))
    return interest, gold


def _income_rows(conn: sqlite3.Connection, start: date, today: date, labels: dict[str, str]) -> dict[str, list[dict]]:
    """Fidelity by account, the others by dividends and interest."""
    sums: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in conn.execute(
        """SELECT t.account_id, t.type, t.amount, a.broker FROM transactions t JOIN accounts a ON a.id = t.account_id
           WHERE t.type IN ('DIVIDEND','INTEREST') AND t.date BETWEEN ? AND ?""", (start.isoformat(), today.isoformat())
    ):
        broker = broker_name(r["broker"])
        if broker == "Fidelity":
            key = labels.get(r["account_id"], "Other").removeprefix("Fidelity ").replace("Cash Management", "Cash management")
        else:
            key = "Dividends" if r["type"] == "DIVIDEND" else "Interest"
        sums[broker][key] += _dec(r["amount"])
    return {b: [{"label": k, "value": num(v)} for k, v in sorted(rows.items(), key=lambda kv: -kv[1])] for b, rows in sums.items()}


def overview(conn: sqlite3.Connection, name: str, today: date, quotes: Quotes = None) -> dict:
    accts = accounts(conn, quotes)
    book = calc.build_book(calc.load_fills(conn, today))
    start = calc.range_start(name, today)
    interest, gold = _margin_costs(conn, start, today)
    positions = latest_positions(conn, quotes)
    gains, skipped = defaultdict(lambda: ZERO), []
    for p in positions:
        if not has_usable_cost(p):
            continue
        if p["price"] is None:
            skipped.append(p["symbol"])
        else:
            gains[p["broker"]] += (p["price"] - p["cost"]) * p["units"]
    income = _income_rows(conn, start, today, {a["id"]: a["name"] for a in accts})
    brokers = []
    for b in BROKER_NAMES:
        r = calc.realized(book, name, today, b)
        # Cash you can trade with sits in each broker's main trading account, not the HSA, IRA or cash management.
        main = next((a for a in accts if a["broker"] == b and (a["row"]["raw_type"] or "").upper() not in NOT_TRADING
                     and "Cash Management" not in a["name"]), None)
        rows = income.get(b, [])
        brokers.append({
            "name": b, "realized": num(r.total), "short": num(r.short), "long": num(r.long), "no_cost_sales": r.no_cost_sales,
            "unrealized": num(gains[b]), "income": num(sum((D_(x["value"]) for x in rows), ZERO)), "income_rows": rows,
            "cash": num(_dec(main["balance"]["cash"])) if main and main["balance"] else None,
        })
    margin_acct = next((a for a in accts if a["name"] == "Robinhood margin"), None)
    bal = margin_acct["balance"] if margin_acct else None
    loans = None
    if margin_acct:
        built = margin.build(conn, book, margin_acct["id"], today, prices_now(conn, positions, quotes))
        loans = margin.results(built, name, today)
    tiers = app_settings(conn)["rate_tiers"]
    history = defaultdict(dict)
    for r in conn.execute("SELECT day, account_id, total_value FROM balances_daily WHERE day BETWEEN ? AND ? ORDER BY day",
                          (start.isoformat(), today.isoformat())):
        history[r["day"]][r["account_id"]] = num(_dec(r["total_value"]))
    if any(p["live"] for p in positions):       # the line ends at the total shown above it
        history[today.isoformat()] = {a["id"]: num(a["value"]) for a in accts}
    return {
        "range": name, "status": status(conn),
        "accounts": [{"id": a["id"], "name": a["name"], "broker": a["broker"], "value": num(a["value"]), "on": a["on"]} for a in accts],
        "history": [{"day": d, "values": v} for d, v in history.items()],
        "brokers": brokers, "skipped_no_price": sorted(set(skipped)),
        "margin": {
            "interest": num(interest), "gold": num(gold),
            "rate_tiers": tiers,
            # A missing loan balance from the broker means no loan is open, unless cash is negative.
            "borrowed_now": num(_dec(bal["margin_loan"]) or max(ZERO, -_dec(bal["cash"]))) if bal else None,
            "buying_power": num(_dec(bal["buying_power"])) if bal and bal["buying_power"] else None,
            "results": loans and {
                "own_cash": num(calc.realized(book, name, today, "Robinhood").total - loans.from_sales),
                "gain": num(loans.gain), "average": num(loans.average), "most": num(loans.most), "days": loans.days,
                "no_price": loans.no_price,
            },
        },
    }


def D_(x) -> Decimal:
    return Decimal(str(x))


# -- Sold --------------------------------------------------------------------------------

def _trade(t: calc.Trade) -> dict:
    return {"broker": t.broker, "day": t.day.isoformat(), "units": num(t.units), "price": num(t.price)}


def sold(conn: sqlite3.Connection, name: str, today: date, broker: str | None, quotes: Quotes = None) -> dict:
    book = calc.build_book(calc.load_fills(conn, today))
    prices = prices_now(conn, latest_positions(conn, quotes), quotes)
    split_checked = {r["symbol"] for r in conn.execute("SELECT symbol FROM price_checks")}
    rows, sales = [], calc.sold_rows(book, name, today, prices, broker)
    total = sum((r.profit for r in sales if r.profit is not None), ZERO)
    for r in sales:
        rows.append({"symbol": r.symbol, "sales": r.sales, "profit": num(r.profit), "price_now": num(r.price_now), **{
            which: {**_trade(getattr(r, which)), "change_pct": num(r.change_pct(which)), "change": num(r.change_dollars(which))}
            for which in ("last", "first")}})
    return {"range": name, "status": status(conn), "total": num(total), "rows": rows,
            "left_out": num(calc.realized(book, name, today, broker).total - total),
            "splits_unchecked": sorted(r["symbol"] for r in rows if r["price_now"] is not None and r["symbol"] not in split_checked)}


def history(conn: sqlite3.Connection, symbol: str, name: str, today: date, broker: str | None, earlier: int = 0) -> dict:
    book = calc.build_book(calc.load_fills(conn, today))
    events, more = calc.ticker_history(book, symbol, name, today, broker, earlier)
    sales = [t for t, _ in events if t.side == "S"]
    known = [t.profit for t in sales if t.profit is not None]
    return {"symbol": symbol, "earlier": earlier, "more": more, "sales": len(sales), "profit": num(sum(known, ZERO)) if known else None,
            "events": [{**_trade(t), "side": t.side, "profit": num(t.profit), "net": num(net)} for t, net in events]}


# -- Holdings ------------------------------------------------------------------------------

SMALL = Decimal("0.01")     # under 1% of a holding doesn't change its label


def term_label(lots: list[tuple[date, Decimal]], held: Decimal, today: date, kind: str | None) -> str:
    """Days until long-term. lots is (day bought, units still held)."""
    if kind == "crypto":
        return "No purchase dates"      # SnapTrade sends no crypto purchases
    waiting: dict[int, Decimal] = defaultdict(lambda: ZERO)
    long = ZERO
    for opened, units in lots:
        days = (calc.one_year_after(opened) - today).days + 1
        if days <= 0:
            long += units
        else:
            waiting[days] += units
    missing = held - sum((u for _, u in lots), ZERO)
    newest_not_in_yet = ZERO < missing <= held * SMALL       # a reinvested dividend that has no record yet
    if missing > held * SMALL:
        long += missing                                      # bought before the broker's history starts, over a year ago
    if not waiting or sum(waiting.values()) <= held * SMALL:
        return "Long-term"
    if long > held * SMALL:
        return "Some long-term"
    soonest = min((d for d, u in waiting.items() if u > held * SMALL), default=min(waiting))
    more = newest_not_in_yet or max(waiting) > soonest
    return f"{soonest}{'+' if more else ''} {'day' if soonest == 1 and not more else 'days'}"


def holdings(conn: sqlite3.Connection, today: date, broker: str | None, quotes: Quotes = None) -> dict:
    book = calc.build_book(calc.load_fills(conn, today))
    portfolio = sum((a["value"] for a in accounts(conn, quotes)), ZERO)
    everywhere, groups, skipped = defaultdict(lambda: ZERO), defaultdict(list), set()
    for p in latest_positions(conn, quotes):
        if not has_usable_cost(p):
            continue
        if p["price"] is None:
            skipped.add(p["symbol"])
            continue
        everywhere[p["symbol"]] += p["price"] * p["units"]
        if broker in (None, p["broker"]):
            groups[p["symbol"]].append(p)
    rows = []
    for symbol, ps in groups.items():
        lots = [(l.opened, l.units) for a in {p["account_id"] for p in ps} for l in book.lots.get((a, symbol), [])]
        held = sum((p["units"] for p in ps), ZERO)
        rows.append({
            "symbol": symbol, "term": term_label(lots, held, today, ps[0]["kind"]),
            "value": num(sum((p["price"] * p["units"] for p in ps), ZERO)),
            "gain": num(sum(((p["price"] - p["cost"]) * p["units"] for p in ps), ZERO)),
            "weight": num(everywhere[symbol] / portfolio * 100) if portfolio else None,
        })
    rows.sort(key=lambda r: -r["value"])
    s = app_settings(conn)
    return {"status": status(conn), "rows": rows, "yellow": s["weight_yellow_pct"], "red": s["weight_red_pct"],
            "skipped_no_price": sorted(skipped)}
