"""Older history from a CSV file downloaded at Fidelity or E*Trade.

Nothing is saved until the preview has been looked at. Rows already on file are dropped, and the
raw line is kept with each new record, like the raw JSON of a synced one.
"""
from __future__ import annotations

import csv
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from portfolio.calc import BROKERS, broker_name
from portfolio.plain import canonical_json, money, now_iso, stable_hash

MAX_BYTES = 10_000_000


class BadFile(Exception):
    """The message is shown to the user."""


# Both brokers have changed their column names over the years. The first one found is used.
COLUMNS = {
    "date": ("run date", "activity/trade date", "transactiondate", "transaction date", "trade date", "date"),
    "action": ("action", "transactiontype", "activity type", "transaction type"),
    "account": ("account number",),
    "symbol": ("symbol",),
    "description": ("description",),
    "kind": ("securitytype", "security type"),
    "units": ("quantity", "quantity #"),
    "price": ("price", "price ($)", "price $"),
    "fees": ("fees", "fees ($)"),
    "commission": ("commission", "commission ($)"),
    "amount": ("amount", "amount ($)", "amount $"),
}

# First match wins. The words are how the brokers start or name each action.
ACTIONS = (
    (r"^you bought|^bought|^buy\b|^purchase", "BUY"),
    (r"^you sold|^sold|^sell\b", "SELL"),
    (r"reinvest", "REI"),
    (r"\bcap(ital)? gain", "ADJUSTMENT"),
    (r"foreign tax|tax withheld|^non-resident tax", "TAX"),
    (r"dividend", "DIVIDEND"),
    (r"interest", "INTEREST"),
    (r"shares deposited", "LOAN"),              # stock awards: the name SnapTrade uses for them
    (r"fee\b", "FEE"),
    (r"contribution|funds transfer received|direct deposit|^deposit", "CONTRIBUTION"),
    (r"funds transfer paid|withdrawal|debit card|check paid|direct debit", "WITHDRAWAL"),
)
NEEDS_SHARES = {"BUY", "SELL", "REI", "LOAN"}
SIGN = {"BUY": (1, -1), "REI": (1, -1), "LOAN": (1, 1), "SELL": (-1, 1)}     # units, amount


@dataclass
class Row:
    account_id: str
    day: str
    type: str
    symbol: str | None
    kind: str | None
    units: str | None
    price: str | None
    amount: str | None
    fee: str | None
    description: str
    raw: str
    key: str = ""

    @property
    def same(self) -> tuple:
        """What makes two records the same trade. Brokers round shares and cents differently."""
        return self.account_id, self.day, self.symbol, self.type, _round(self.units, 3), _round(self.amount, 2)


@dataclass
class Preview:
    new: list[Row] = field(default_factory=list)
    on_file: int = 0                              # already saved, by a sync or an earlier import
    covered: int = 0                              # from days the broker connection already covers, but not an exact match
    unknown: Counter = field(default_factory=Counter)      # kinds of rows this app doesn't read
    no_account: Counter = field(default_factory=Counter)   # account numbers that match none of yours


def _round(text: str | None, places: int) -> Decimal:
    return round(abs(Decimal(text or 0)), places)


def _number(text: str) -> str | None:
    t = text.strip().replace("$", "").replace(",", "")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    if t in ("", "--", "-"):
        return None
    try:
        return money(Decimal(t))
    except InvalidOperation:
        return None


def _day(text: str) -> str | None:
    t = text.strip().split(" ")[0]
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%b-%d-%Y"):
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _type(action: str) -> str | None:
    low = action.strip().lower()
    return next((t for pattern, t in ACTIONS if re.search(pattern, low)), None)


def _kind(symbol: str | None, said: str) -> str | None:
    if not symbol:
        return None
    if said.upper().startswith("OPT") or symbol.startswith("-") or re.search(r"\d{6}[CP]\d", symbol) or " " in symbol:
        return "option"
    if re.fullmatch(r"[A-Z]{4}X", symbol):
        return "mutualfund"
    if re.search(r"\d", symbol):                  # a CUSIP: a bond or something without a ticker
        return "other"
    return "stock"


def decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise BadFile("That file is too large.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _table(text: str) -> tuple[dict[str, int], list[list[str]]]:
    """Skips whatever a broker puts above the table."""
    lines = list(csv.reader(text.splitlines()))
    for i, line in enumerate(lines):
        names = [c.strip().lower() for c in line]
        at = {k: next((names.index(n) for n in options if n in names), None) for k, options in COLUMNS.items()}
        if None not in (at["date"], at["action"], at["amount"], at["symbol"]):
            return at, lines[i + 1:]
    raise BadFile("This doesn't look like a Fidelity or E*Trade history file. Download the account history as CSV and try again.")


def preview(conn: sqlite3.Connection, text: str, account_id: str | None = None) -> Preview:
    """account_id is only needed when the file doesn't name the account on each row, as E*Trade's don't."""
    at, lines = _table(text)
    accounts = {r["id"]: r for r in conn.execute("SELECT id, broker, number FROM accounts")}
    if account_id and account_id not in accounts:
        raise BadFile("No such account.")
    aliases = {r["alias"]: r["symbol"] for r in conn.execute("SELECT alias, symbol FROM symbol_aliases")}
    out, rows = Preview(), []
    for line in lines:
        cell = lambda k: line[at[k]].strip() if at[k] is not None and at[k] < len(line) else ""  # noqa: E731, B023
        day, action = _day(cell("date")), cell("action")
        if not day or not action:
            continue                              # blank lines and the small print at the end
        target = _account(accounts, cell("account"), account_id)
        if target is None:
            if not cell("account"):
                raise BadFile("Choose which account this file is for.")
            out.no_account["ends in " + cell("account")[-4:]] += 1
            continue
        typ = _type(action)
        symbol = cell("symbol").upper().replace("/", ".") or None
        units, amount, price = _number(cell("units")), _number(cell("amount")), _number(cell("price"))
        if typ is None or (typ in NEEDS_SHARES and not (symbol and units and Decimal(units))):
            out.unknown[" ".join(action.split()[:3])] += 1
            continue
        if typ in SIGN:
            u, a = SIGN[typ]
            units = money(abs(Decimal(units)) * u)
            amount = money(abs(Decimal(amount)) * a) if amount and Decimal(amount) else None
        fees = sum(Decimal(_number(cell(k)) or 0) for k in ("fees", "commission"))
        symbol = aliases.get(symbol, symbol)
        rows.append(Row(target, day, typ, symbol, _kind(symbol, cell("kind")), units, price, amount, money(fees),
                        cell("description") or action, canonical_json(line)))
    _drop_known(conn, rows, aliases, out)
    return out


def _account(accounts: dict, number: str, chosen: str | None) -> str | None:
    if not number:
        return chosen
    last = re.sub(r"\W", "", number)[-4:]
    hits = [i for i, a in accounts.items() if a["number"] and re.sub(r"\W", "", a["number"])[-4:] == last]
    return hits[0] if len(hits) == 1 else chosen


def _drop_known(conn: sqlite3.Connection, rows: list[Row], aliases: dict, out: Preview) -> None:
    have, first_synced = Counter(), {}
    for r in conn.execute("SELECT * FROM transactions"):
        symbol = r["symbol"] or r["raw_symbol"]
        have[Row(r["account_id"], r["date"], r["type"], aliases.get(symbol, symbol), None, r["units"], None, r["amount"], None, "", "").same] += 1
        if r["source"] != "csv" and r["date"]:
            first_synced[r["account_id"]] = min(r["date"], first_synced.get(r["account_id"], r["date"]))
    repeats = Counter()
    for row in rows:
        if have[row.same]:                        # counted, so two equal trades on one day are both kept
            have[row.same] -= 1
            out.on_file += 1
        elif row.day >= first_synced.get(row.account_id, "9999"):
            out.covered += 1                      # most likely the same trade with other rounding, so adding it could count it twice
        else:
            repeats[row.same] += 1
            row.key = "csv:" + stable_hash(*row.same, repeats[row.same])
            out.new.append(row)


def save(conn: sqlite3.Connection, found: Preview) -> int:
    now = now_iso()
    conn.executemany(
        """INSERT INTO transactions(record_key, account_id, date, datetime_utc, type, symbol, raw_symbol, instrument_kind, units, price,
                                    amount, fee, currency, description, source, first_seen, last_seen, raw_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'USD',?,'csv',?,?,?)""",
        [(r.key, r.account_id, r.day, f"{r.day}T00:00:00Z", r.type, r.symbol, r.symbol, r.kind, r.units, r.price, r.amount, r.fee,
          r.description, now, now, r.raw) for r in found.new])
    return len(found.new)


def summary(conn: sqlite3.Connection, found: Preview) -> dict:
    """The preview as the app and the command line show it."""
    names = {r["id"]: f"{broker_name(r['broker'])} {r['name'] or ''}".strip() for r in conn.execute("SELECT id, broker, name FROM accounts")}
    days = sorted(r.day for r in found.new)
    groups = Counter((r.account_id, r.type) for r in found.new)
    return {
        "new": len(found.new), "on_file": found.on_file, "covered": found.covered,
        "first": days[0] if days else None, "last": days[-1] if days else None,
        "groups": [{"account": names[a], "type": t, "count": n} for (a, t), n in sorted(groups.items(), key=lambda kv: (names[kv[0][0]], -kv[1]))],
        "sample": [{"day": r.day, "type": r.type, "symbol": r.symbol, "units": r.units, "amount": r.amount}
                   for r in sorted((r for r in found.new if r.type in NEEDS_SHARES), key=lambda r: r.day, reverse=True)[:5]],
        "unknown": [{"what": k, "count": n} for k, n in found.unknown.most_common(8)],
        "no_account": [{"what": k, "count": n} for k, n in found.no_account.most_common(8)],
    }


def can_import(raw_broker: str | None) -> bool:
    return BROKERS.get(raw_broker or "") in ("Fidelity", "E*Trade")
