"""SQLite schema and connection. Money is stored as decimal text."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,                -- SnapTrade account id
    connection_id TEXT,
    broker TEXT,                        -- institution id as SnapTrade names it
    name TEXT,
    number TEXT,
    kind TEXT,                          -- investment, deposit, stock_plan, ...
    raw_type TEXT,
    cash_or_margin TEXT,
    status TEXT,
    net_value TEXT,                     -- decimal text, from the account list
    currency TEXT,
    include_in_net_worth INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    record_key TEXT NOT NULL,           -- SnapTrade transaction_id, or a hash when it is missing
    account_id TEXT NOT NULL,
    date TEXT NOT NULL,                 -- trade date, Central time rule in plain.trade_date
    datetime_utc TEXT,                  -- as received
    type TEXT,
    symbol TEXT,
    raw_symbol TEXT,
    instrument_kind TEXT,
    units TEXT,
    price TEXT,
    amount TEXT,
    fee TEXT,
    currency TEXT,
    description TEXT,
    source TEXT NOT NULL,               -- snaptrade or csv
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (account_id, record_key)
);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS ix_tx_symbol ON transactions(symbol);

CREATE TABLE IF NOT EXISTS positions_daily (
    account_id TEXT NOT NULL,
    day TEXT NOT NULL,
    symbol TEXT NOT NULL,
    raw_symbol TEXT,
    instrument_kind TEXT,
    units TEXT,
    price TEXT,
    cost_basis TEXT,
    currency TEXT,
    cash_equivalent INTEGER,
    as_of TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (account_id, day, symbol)
);

CREATE TABLE IF NOT EXISTS balances_daily (     -- the daily value snapshot
    account_id TEXT NOT NULL,
    day TEXT NOT NULL,
    cash TEXT,
    buying_power TEXT,
    buying_power_basis TEXT,
    margin_loan TEXT,
    total_value TEXT,
    cash_or_margin TEXT,
    as_of TEXT,
    written_at TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (account_id, day)
);

CREATE TABLE IF NOT EXISTS prices_daily (symbol TEXT, day TEXT, close TEXT, source TEXT, PRIMARY KEY (symbol, day));
CREATE TABLE IF NOT EXISTS price_checks (symbol TEXT PRIMARY KEY, checked_day TEXT NOT NULL, last_day TEXT, first_asked TEXT);   -- Tiingo progress
CREATE TABLE IF NOT EXISTS quotes (symbol TEXT PRIMARY KEY, price TEXT, as_of TEXT);
CREATE TABLE IF NOT EXISTS symbol_aliases (alias TEXT PRIMARY KEY, symbol TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS splits (symbol TEXT, day TEXT, ratio TEXT, PRIMARY KEY (symbol, day));
-- lots and lot_sales are calculated: see rebuild.py
CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY, symbol TEXT, trigger TEXT, claude_read TEXT, verdict TEXT, created_at TEXT, sent_at TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    day TEXT NOT NULL,                  -- Central date the run was for
    trigger TEXT NOT NULL,              -- manual or scheduled
    ok INTEGER,
    accounts_seen INTEGER,
    accounts_new INTEGER,
    tx_new INTEGER,
    tx_updated INTEGER,
    tx_unchanged INTEGER,
    positions_written INTEGER,
    positions_changed INTEGER,
    balances_written INTEGER,
    balances_changed INTEGER,
    error TEXT,
    notes TEXT
);
"""

DEFAULT_SETTINGS = {
    "drop_limit_pct": "20",
    "weight_yellow_pct": "5",
    "weight_red_pct": "10",
    "robinhood_rate_tiers": '[{"up_to":"50000","rate":"5.50"},{"up_to":"100000","rate":"5.30"},{"up_to":"1000000","rate":"5.00"}]',
    "claude_model": "claude-sonnet-5-6",
}


def connect_readonly(db_path: Path | str) -> sqlite3.Connection:
    """For the web server. Never waits for, or blocks, a sync."""
    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _upgrade(conn: sqlite3.Connection) -> None:
    """Adds what a database from an earlier version doesn't have yet."""
    if "first_asked" not in {r["name"] for r in conn.execute("PRAGMA table_info(price_checks)")}:
        conn.execute("ALTER TABLE price_checks ADD COLUMN first_asked TEXT")
        conn.execute("UPDATE price_checks SET first_asked=(SELECT min(day) FROM prices_daily p WHERE p.symbol=price_checks.symbol)")


def connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), detect_types=0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    _upgrade(conn)
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    return conn
