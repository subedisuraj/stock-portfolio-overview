"""Possible wash sales: a sale at a loss with a buy of the same ticker within 30 days before or after.

Looks across every account at every broker. It only points them out. Whether one counts is for a tax preparer.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from portfolio.calc import DUST, ZERO, Book, Fill

WINDOW = timedelta(days=30)


@dataclass
class Wash:
    account_id: str
    symbol: str
    sold: date
    loss: Decimal                              # negative
    buys: list[Fill]


def possible(book: Book, fills: list[Fill], start: date, end: date, tax_free: set[str]) -> list[Wash]:
    """Sales from start to end, newest first. tax_free accounts (an IRA or HSA) have no losses to deduct, but their buys count."""
    bought: dict[str, list[Fill]] = defaultdict(list)
    for f in fills:
        if f.side == "B":
            bought[f.symbol].append(f)
    used: dict[tuple[str, str], list[tuple[date, Decimal]]] = defaultdict(list)
    for s in book.lot_sales:
        if s.lot_key:
            used[(s.account_id, s.lot_key)].append((s.sold, s.units))

    def left_after(f: Fill, day: date) -> Decimal:
        return f.units - sum((units for sold, units in used[(f.account_id, f.key)] if sold <= day), ZERO)

    out = []
    for t in book.trades:
        if t.side != "S" or not start <= t.day <= end or t.account_id in tax_free or not t.cost_known or t.profit >= 0:
            continue
        # A buy before the sale only counts if some of its shares were still held afterwards. That leaves out
        # the buy that created the shares being sold.
        near = [f for f in bought[t.symbol] if abs(f.day - t.day) <= WINDOW and (f.day > t.day or left_after(f, t.day) > DUST)]
        if near:
            out.append(Wash(t.account_id, t.symbol, t.day, t.profit, near))
    return sorted(out, key=lambda w: (w.sold, w.loss), reverse=True)
