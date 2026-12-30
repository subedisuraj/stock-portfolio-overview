"""What borrowed money cost and earned. The rules are in docs/RULES.md.

A buy is borrowed to the extent that the day's cash could not cover it. That loan is open
until the shares are sold or the balance is back to zero, whichever comes first. Margin
gets the price change up to then, and everything after it counts as your own cash.
"""
from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from portfolio.calc import DUST, ZERO, Book, _dec, range_start

LOAN_DAY = Decimal(100)          # smaller balances don't count as a day with a loan
SAME = Decimal(1)                # balances this close are the same balance
DAY = timedelta(days=1)


@dataclass
class Loan:
    """The borrowed part of one purchase, or of the part of it that was sold together."""
    symbol: str
    opened: date
    closed: date | None          # None while it is still open
    sold: date | None            # when the shares were sold, which can be after the loan ended
    borrowed: Decimal            # share of the purchase, 0 to 1
    units: Decimal
    cost: Decimal                # per share
    end: Decimal                 # price when the loan closed, or the latest price

    @property
    def gain(self) -> Decimal:
        return (self.end - self.cost) * self.units * self.borrowed


@dataclass
class Margin:
    balances: dict[date, Decimal] = field(default_factory=dict)     # end of day, negative is a loan
    loans: list[Loan] = field(default_factory=list)
    no_price: list[tuple[str, date]] = field(default_factory=list)  # (ticker, loan ended) with no close on file


@dataclass
class Results:
    gain: Decimal
    from_sales: Decimal          # the part of realized profit that belongs to margin
    average: Decimal
    most: Decimal
    days: int
    no_price: list[str]          # tickers left out of the gain


def saved_balances(conn: sqlite3.Connection, account_id: str) -> dict[date, Decimal]:
    """What the broker reported each day: the loan as a negative number, otherwise cash."""
    out = {}
    for r in conn.execute("SELECT day, cash, margin_loan FROM balances_daily WHERE account_id=? ORDER BY day", (account_id,)):
        out[date.fromisoformat(r["day"])] = -abs(_dec(r["margin_loan"])) or _dec(r["cash"])
    return out


def daily_balances(moves: dict[date, Decimal], saved: dict[date, Decimal], today: date) -> dict[date, Decimal]:
    """Walk backward from the newest saved balance, and use the older saved ones on their own days.

    A broker's report can be a day behind its trades. That shows when the balance only fits
    without that day's transactions, and then it counts as the balance of the day before.
    """
    if not saved or not moves:
        return {}
    known: dict[date, Decimal] = {}
    earlier: tuple[date, Decimal] | None = None
    for day, balance in sorted(saved.items()):
        at = day
        if earlier and moves.get(day):
            without = earlier[1] + sum((m for d, m in moves.items() if earlier[0] < d < day), ZERO)
            if abs(balance - without) <= SAME:
                at = day - DAY
        known[at] = balance
        earlier = (at, balance)
    last = max(known)
    out, balance = {}, known[last]
    day = last
    while day >= min(moves):
        balance = known.get(day, balance)
        out[day] = balance
        balance -= moves.get(day, ZERO)
        day -= DAY
    balance, day = known[last], last + DAY
    while day <= today:                      # days since the last report
        balance += moves.get(day, ZERO)
        out[day] = balance
        day += DAY
    return out


def borrowed_shares(moves_in: dict[date, Decimal], buys: dict[date, Decimal], balances: dict[date, Decimal]) -> dict[date, Decimal]:
    """For each day with buys, how much of them was borrowed. Cash and that day's receipts are used first."""
    out = {}
    for day, bought in buys.items():
        start = balances.get(day - DAY, ZERO)
        short = bought - max(ZERO, start + moves_in.get(day, ZERO))
        if bought and short > 0:
            out[day] = min(short / bought, Decimal(1))
    return out


class Closes:
    """Past closing prices, adjusted for later splits like the trades are."""

    def __init__(self, conn: sqlite3.Connection, symbols: set[str]):
        self._days: dict[str, list[str]] = defaultdict(list)
        self._price: dict[str, list[Decimal]] = defaultdict(list)
        self._splits = defaultdict(list)
        marks = ",".join("?" * len(symbols))
        for r in conn.execute(f"SELECT symbol, day, close FROM prices_daily WHERE symbol IN ({marks}) ORDER BY day", tuple(symbols)):
            self._days[r["symbol"]].append(r["day"])
            self._price[r["symbol"]].append(_dec(r["close"]))
        for r in conn.execute("SELECT symbol, day, ratio FROM splits"):
            self._splits[r["symbol"]].append((r["day"], _dec(r["ratio"])))

    def on(self, symbol: str, day: date) -> Decimal | None:
        """That day's close, or the last one before it, at most a week old."""
        i = bisect_right(self._days[symbol], day.isoformat()) - 1
        if i < 0 or self._days[symbol][i] < (day - 7 * DAY).isoformat():
            return None
        price = self._price[symbol][i]
        for split_day, ratio in self._splits[symbol]:
            if self._days[symbol][i] < split_day:
                price /= ratio
        return price


def build(conn: sqlite3.Connection, book: Book, account_id: str, today: date, prices: dict[str, Decimal] | None = None) -> Margin:
    moves, receipts, buys = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for r in conn.execute("SELECT date, type, amount FROM transactions WHERE account_id=? AND date<>'' AND date<=?", (account_id, today.isoformat())):
        day, amount = date.fromisoformat(r["date"]), _dec(r["amount"])
        moves[day] += amount
        if amount > 0:
            receipts[day] += amount
        elif r["type"] in ("BUY", "REI"):
            buys[day] -= amount
    out = Margin(daily_balances(moves, saved_balances(conn, account_id), today))
    shares = borrowed_shares(receipts, buys, out.balances)
    if not shares:
        return out
    paid_off = sorted(d for d, b in out.balances.items() if b >= 0)

    def payoff(opened: date) -> date | None:
        i = bisect_right(paid_off, opened)
        return paid_off[i] if i < len(paid_off) else None

    pieces = [(s.symbol, s.opened, s.sold, s.units, s.cost / s.units, s.proceeds / s.units)
              for s in book.lot_sales if s.account_id == account_id and s.cost is not None and s.opened in shares]
    pieces += [(lot.symbol, lot.opened, None, lot.units, lot.unit_cost, None)
               for (acct, _), lots in book.lots.items() if acct == account_id
               for lot in lots if lot.opened in shares and lot.unit_cost is not None and lot.units > DUST]
    closes = Closes(conn, {p[0] for p in pieces})
    for symbol, opened, sold, units, cost, sale_price in pieces:
        ends = payoff(opened)
        if sold and (ends is None or sold <= ends):
            closed, end = sold, sale_price
        else:
            closed = ends
            end = closes.on(symbol, ends) if ends else (prices or {}).get(symbol) or closes.on(symbol, today)
        if end is None:
            out.no_price.append((symbol, closed or today))
            continue
        out.loans.append(Loan(symbol, opened, closed, sold, shares[opened], units, cost, end))
    return out


def results(m: Margin, name: str, today: date) -> Results | None:
    """Gains count on the day the loan ended. Loans still open count up to today."""
    if not m.balances:
        return None
    start = range_start(name, today)
    owed = [-b for d, b in m.balances.items() if start <= d <= today and -b > LOAN_DAY]
    return Results(
        gain=sum((x.gain for x in m.loans if start <= (x.closed or today) <= today), ZERO),
        from_sales=sum((x.gain for x in m.loans if x.sold and start <= x.sold <= today), ZERO),
        average=sum(owed, ZERO) / len(owed) if owed else ZERO,
        most=max(owed, default=ZERO), days=len(owed),
        no_price=sorted({s for s, d in m.no_price if start <= d <= today}))
