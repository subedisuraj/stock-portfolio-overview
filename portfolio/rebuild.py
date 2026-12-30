"""Rebuild everything calculated from raw transactions. Safe to run at any time."""
from __future__ import annotations

import sqlite3
from datetime import date

from portfolio import calc
from portfolio.plain import trade_date

# Renames and broker spellings found in the data. Shares look orphaned without them.
KNOWN_ALIASES = {
    "BRKB": ("BRK.B", "Fidelity's spelling"),
    "SYMC": ("GEN", "renamed"),
    "CCIV": ("LCID", "renamed"),
    "IPOE": ("SOFI", "renamed"),
    "BITF": ("KEEL", "renamed"),
}

TABLES = """
DROP TABLE IF EXISTS lot_sales;
DROP TABLE IF EXISTS lots;
CREATE TABLE lots (
    account_id TEXT NOT NULL, symbol TEXT NOT NULL, open_record_key TEXT NOT NULL,
    open_date TEXT NOT NULL, units TEXT NOT NULL, unit_cost TEXT,    -- units still held; no cost = unknown
    PRIMARY KEY (account_id, open_record_key)
);
CREATE TABLE lot_sales (
    id INTEGER PRIMARY KEY, account_id TEXT NOT NULL, symbol TEXT NOT NULL,
    sale_record_key TEXT NOT NULL, open_record_key TEXT,             -- no open record = no buy on file
    sale_date TEXT NOT NULL, open_date TEXT, units TEXT NOT NULL, proceeds TEXT NOT NULL, cost TEXT, long_term INTEGER
);
"""


def seed_aliases(conn: sqlite3.Connection) -> None:
    for alias, (symbol, note) in KNOWN_ALIASES.items():
        conn.execute("INSERT OR IGNORE INTO symbol_aliases(alias, symbol, note) VALUES (?,?,?)", (alias, symbol, note))


def refresh_trade_dates(conn: sqlite3.Connection) -> int:
    """Re-derive the cleaned date from the timestamp as received, in case the date rule was improved."""
    fixed = 0
    for r in conn.execute("SELECT account_id, record_key, date, datetime_utc FROM transactions").fetchall():
        day = trade_date(r["datetime_utc"]) or ""
        if day != r["date"]:
            conn.execute("UPDATE transactions SET date=? WHERE account_id=? AND record_key=?",
                         (day, r["account_id"], r["record_key"]))
            fixed += 1
    return fixed


def rebuild(conn: sqlite3.Connection, today: date) -> calc.Book:
    seed_aliases(conn)
    refresh_trade_dates(conn)
    book = calc.build_book(calc.load_fills(conn, today))
    conn.commit()
    script = ["BEGIN;", TABLES]
    conn.executescript("\n".join(script))      # one transaction, so a failure keeps the old results
    try:
        conn.executemany(
            "INSERT INTO lots VALUES (?,?,?,?,?,?)",
            [(l.account_id, l.symbol, l.key, l.opened.isoformat(), str(l.units), None if l.unit_cost is None else str(l.unit_cost))
             for lots in book.lots.values() for l in lots],
        )
        conn.executemany(
            """INSERT INTO lot_sales(account_id, symbol, sale_record_key, open_record_key, sale_date, open_date, units,
                                     proceeds, cost, long_term) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            [(s.account_id, s.symbol, s.sale_key, s.lot_key, s.sold.isoformat(), s.opened.isoformat() if s.opened else None,
              str(s.units), str(s.proceeds), None if s.cost is None else str(s.cost), int(s.long_term)) for s in book.lot_sales],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return book
