"""Calculations from raw transactions: lots, realized profit, Sold tab, holdings gain, income.

Pure functions over the database. Nothing here edits raw transactions, so a
bug fix only needs a rebuild. All money is Decimal.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

D = Decimal
ZERO = D(0)
DUST = D("0.000001")          # share counts smaller than this are rounding leftovers

RANGE_DAYS = {"3M": 92, "6M": 183, "1Y": 365, "2Y": 730, "5Y": 1826}
RANGES = ("3M", "6M", "YTD", "1Y", "2Y", "5Y")

BUY_TYPES = {"BUY", "REI", "LOAN"}   # LOAN is how SnapTrade reports stock awards deposited at Fidelity
SELL_TYPES = {"SELL"}
SKIP_KINDS = {"option", "crypto"}
CASH_FUNDS = {"SPAXX", "FDRXX", "FCASH"}

# SnapTrade's own ids for the brokerages. The account list carries no broker name.
BROKERS = {
    "ebf91a5b-0920-4266-9e36-f6cfe8c40946": "Robinhood",
    "b2ab13d8-da9f-48c0-8fb1-48331ba5deeb": "Fidelity",
    "82377296-f588-4b17-8d16-663adf33c21f": "E*Trade",
}


def range_start(name: str, today: date) -> date:
    """First day included in a range. A trade exactly on the limit counts."""
    if name == "YTD":
        return date(today.year, 1, 1)
    return today - timedelta(days=RANGE_DAYS[name])


def one_year_after(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # February 29
        return date(d.year + 1, 3, 1)


def is_long_term(bought: date, sold: date) -> bool:
    """Held for more than one year."""
    return sold > one_year_after(bought)


@dataclass
class Fill:
    key: str
    account_id: str
    broker: str
    day: date
    side: str                 # B or S
    symbol: str
    units: Decimal            # always positive
    amount: Decimal | None    # cost of a buy or proceeds of a sale, after fees. None when unknown
    source_type: str
    order: tuple = ()


@dataclass
class Lot:
    account_id: str
    symbol: str
    opened: date
    units: Decimal            # still held
    unit_cost: Decimal | None
    key: str


@dataclass
class LotSale:
    """One sale matched to one lot. lot_key and cost are None when no buy is on file."""
    sale_key: str
    account_id: str
    broker: str
    symbol: str
    sold: date
    opened: date | None
    units: Decimal
    proceeds: Decimal
    cost: Decimal | None
    lot_key: str | None

    @property
    def long_term(self) -> bool:
        return self.opened is not None and is_long_term(self.opened, self.sold)


@dataclass
class Trade:
    """All fills of one ticker, account, day and side, at the average price."""
    broker: str
    account_id: str
    day: date
    side: str
    symbol: str
    units: Decimal = ZERO
    amount: Decimal = ZERO
    short: Decimal = ZERO
    long: Decimal = ZERO
    cost_known: bool = True
    only_reinvested: bool = True      # nothing but reinvested dividends that day

    @property
    def price(self) -> Decimal:
        return self.amount / self.units

    @property
    def profit(self) -> Decimal | None:
        if self.side != "S" or not self.cost_known:
            return None
        return self.short + self.long


@dataclass
class Book:
    lots: dict[tuple[str, str], list[Lot]] = field(default_factory=dict)
    lot_sales: list[LotSale] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)


def _dec(text) -> Decimal:
    return D(text) if text not in (None, "") else ZERO


def broker_name(raw: str | None) -> str:
    return BROKERS.get(raw or "", raw or "Unknown")


def load_fills(conn: sqlite3.Connection, today: date) -> list[Fill]:
    aliases = {r["alias"]: r["symbol"] for r in conn.execute("SELECT alias, symbol FROM symbol_aliases")}
    splits: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for r in conn.execute("SELECT symbol, day, ratio FROM splits"):
        splits[r["symbol"]].append((date.fromisoformat(r["day"]), D(r["ratio"])))
    fills = []
    for r in conn.execute(
        """SELECT t.*, a.broker FROM transactions t JOIN accounts a ON a.id = t.account_id
           WHERE t.date <> '' AND t.date <= ?""", (today.isoformat(),)
    ):
        side = "B" if r["type"] in BUY_TYPES else "S" if r["type"] in SELL_TYPES else None
        symbol = r["symbol"] or r["raw_symbol"]
        if side is None or not symbol or r["instrument_kind"] in SKIP_KINDS or symbol in CASH_FUNDS:
            continue
        units = abs(_dec(r["units"]))
        if units <= DUST:
            continue
        day = date.fromisoformat(r["date"])
        symbol = aliases.get(symbol, symbol)
        for split_day, ratio in splits.get(symbol, ()):
            if day < split_day:
                units *= ratio
        amount = abs(_dec(r["amount"])) or abs(_dec(r["units"]) * _dec(r["price"]))
        fills.append(Fill(
            key=r["record_key"], account_id=r["account_id"], broker=broker_name(r["broker"]), day=day, side=side,
            symbol=symbol, units=units, amount=amount or None, source_type=r["type"],
            order=(day, r["datetime_utc"] or "", side == "S", r["record_key"]),
        ))
    fills.sort(key=lambda f: f.order)
    return fills


def build_book(fills: list[Fill]) -> Book:
    """First in, first out, separately for each account."""
    open_lots: dict[tuple[str, str], deque[Lot]] = defaultdict(deque)
    book = Book()
    trades: dict[tuple, Trade] = {}
    for f in fills:
        tkey = (f.account_id, f.symbol, f.day, f.side)
        t = trades.get(tkey)
        if t is None:
            t = trades[tkey] = Trade(f.broker, f.account_id, f.day, f.side, f.symbol)
        t.units += f.units
        t.only_reinvested &= f.source_type == "REI"
        t.amount += f.amount or ZERO
        queue = open_lots[(f.account_id, f.symbol)]
        if f.side == "B":
            unit_cost = f.amount / f.units if f.amount else None
            queue.append(Lot(f.account_id, f.symbol, f.day, f.units, unit_cost, f.key))
            continue
        left, unit_price = f.units, (f.amount or ZERO) / f.units
        while left > DUST:
            lot = queue[0] if queue else None
            take = min(left, lot.units) if lot else left
            cost = lot.unit_cost * take if lot and lot.unit_cost is not None else None
            sale = LotSale(f.key, f.account_id, f.broker, f.symbol, f.day, lot.opened if lot else None, take,
                           unit_price * take, cost, lot.key if lot else None)
            book.lot_sales.append(sale)
            if cost is None:
                t.cost_known = False
            elif sale.long_term:
                t.long += sale.proceeds - cost
            else:
                t.short += sale.proceeds - cost
            left -= take
            if lot:
                lot.units -= take
                if lot.units <= DUST:
                    queue.popleft()
    book.lots = {k: list(q) for k, q in open_lots.items() if q}
    book.trades = sorted(trades.values(), key=lambda t: (t.day, t.side == "S"))
    return book


# -- realized profit -------------------------------------------------------------

@dataclass
class Realized:
    short: Decimal = ZERO
    long: Decimal = ZERO
    no_cost_sales: int = 0

    @property
    def total(self) -> Decimal:
        return self.short + self.long


def sales_in(book: Book, name: str, today: date, broker: str | None = None) -> list[Trade]:
    start = range_start(name, today)
    return [t for t in book.trades if t.side == "S" and start <= t.day <= today and broker in (None, t.broker)]


def realized(book: Book, name: str, today: date, broker: str | None = None) -> Realized:
    out = Realized()
    for t in sales_in(book, name, today, broker):
        if t.cost_known:
            out.short += t.short
            out.long += t.long
    start = range_start(name, today)
    out.no_cost_sales = len({(s.account_id, s.sale_key) for s in book.lot_sales
                             if s.cost is None and start <= s.sold <= today and broker in (None, s.broker)})
    return out


# -- Sold tab ----------------------------------------------------------------------

@dataclass
class SoldRow:
    symbol: str
    last: Trade
    first: Trade
    sales: int
    profit: Decimal | None     # None means "No cost"
    price_now: Decimal | None

    def change_pct(self, which: str = "last") -> Decimal | None:
        t = getattr(self, which)
        return None if self.price_now is None or not t.amount else self.price_now / t.price - 1

    def change_dollars(self, which: str = "last") -> Decimal | None:
        """Negative means profit missed by selling early."""
        t = getattr(self, which)
        return None if self.price_now is None else (t.price - self.price_now) * t.units


def from_first_buy(book: Book, start: date, today: date, broker: str | None = None) -> list[Trade]:
    """Trades since start, each ticker starting at its first buy there. Earlier sales are left out: their buy is older than that.

    Counted separately for each account, so all brokers together equal the brokers added up.
    A reinvested dividend doesn't count as a first buy, because it isn't listed.
    """
    bought, out = set(), []
    for t in book.trades:                       # oldest first, and a day's buys before its sales
        if not start <= t.day <= today or broker not in (None, t.broker) or t.only_reinvested:
            continue
        if t.side == "B":
            bought.add((t.account_id, t.symbol))
        if (t.account_id, t.symbol) in bought:
            out.append(t)
    return out


def sold_rows(book: Book, name: str, today: date, prices: dict[str, Decimal], broker: str | None = None) -> list[SoldRow]:
    by_symbol: dict[str, list[Trade]] = defaultdict(list)
    for t in from_first_buy(book, range_start(name, today), today, broker):
        if t.side != "S":
            continue
        by_symbol[t.symbol].append(t)
    rows = []
    for symbol, sales in by_symbol.items():
        known = [t.profit for t in sales if t.cost_known]
        rows.append(SoldRow(symbol, sales[-1], sales[0], len(sales), sum(known, ZERO) if known else None, prices.get(symbol)))
    rows.sort(key=lambda r: r.symbol)
    rows.sort(key=lambda r: r.last.day, reverse=True)
    return rows


def ticker_history(book: Book, symbol: str, name: str, today: date, broker: str | None = None,
                   earlier: int = 0) -> tuple[list[tuple[Trade, Decimal]], bool]:
    """([(trade, net so far)], newest first, and whether there is more). Net starts at zero with the first buy shown.

    Each step of earlier goes back another year, skipping years that add nothing. It always starts at a buy.
    Reinvested dividends still count toward cost, but as trades they are only clutter, so they are not listed.
    """
    mine = Book(trades=[t for t in book.trades if t.symbol == symbol])
    start, oldest = range_start(name, today), min((t.day for t in mine.trades), default=today)
    shown, more = from_first_buy(mine, start, today, broker), False
    while start > oldest:
        start -= timedelta(days=365)
        longer = from_first_buy(mine, start, today, broker)
        if len(longer) == len(shown):
            continue
        if earlier <= 0:
            more = True
            break
        shown, earlier = longer, earlier - 1
    net, out = ZERO, []
    for t in shown:
        net += t.profit or ZERO
        out.append((t, net))
    return out[::-1], more


# -- income ----------------------------------------------------------------------------

def income(conn: sqlite3.Connection, name: str, today: date) -> dict[str, dict[str, Decimal]]:
    """Dividends and interest per broker. Fund capital gains payouts (ADJUSTMENT) are not included."""
    out: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"DIVIDEND": ZERO, "INTEREST": ZERO})
    for r in conn.execute(
        """SELECT a.broker, t.type, t.amount FROM transactions t JOIN accounts a ON a.id = t.account_id
           WHERE t.type IN ('DIVIDEND', 'INTEREST') AND t.date BETWEEN ? AND ?""",
        (range_start(name, today).isoformat(), today.isoformat()),
    ):
        out[broker_name(r["broker"])][r["type"]] += _dec(r["amount"])
    return {k: dict(v) for k, v in out.items()}
