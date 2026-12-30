"""Backups: a consistent copy of the database plus CSV exports, and a second copy in Google Drive.

Only finished copies go to the Drive folder. The live database never does, because syncing an open
database can corrupt it.
"""
from __future__ import annotations

import csv
import os
import re
import shutil
import sqlite3
from datetime import date
from pathlib import Path

from portfolio import calc
from portfolio.plain import now_iso
from portfolio.rebuild import rebuild

KEEP_DAILY_COPIES = 30
CSV_TABLES = ("accounts", "transactions", "positions_daily", "balances_daily", "alerts", "sync_runs")
NEEDED = {"accounts", "transactions", "positions_daily", "balances_daily", "settings", "sync_runs"}
COPY_NAME = re.compile(r"portfolio-\d{4}-\d\d-\d\d\.db")
DAY_NAME = re.compile(r"\d{4}-\d\d-\d\d")


def backup(conn: sqlite3.Connection, backup_dir: Path, today: date) -> dict[str, Path]:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = today.isoformat()
    out: dict[str, Path] = {"db": backup_dir / f"portfolio-{stamp}.db"}
    copy_db(conn, out["db"])

    csv_dir = backup_dir / "csv" / stamp
    csv_dir.mkdir(parents=True, exist_ok=True)
    for table in CSV_TABLES:
        path = csv_dir / f"{table}.csv"
        with path.open("w", newline="", encoding="utf-8") as f:
            write_csv(conn, table, f)
        out[table] = path

    _prune(backup_dir)
    return out


def write_csv(conn: sqlite3.Connection, table: str, f) -> None:
    cur = conn.execute(f"SELECT * FROM {table}")
    w = csv.writer(f)
    w.writerow([d[0] for d in cur.description])
    w.writerows(cur.fetchall())


def write_trades(conn: sqlite3.Connection, f) -> None:
    """For a spreadsheet: readable names instead of ids."""
    w = csv.writer(f)
    w.writerow(["Date", "Broker", "Account", "Type", "Ticker", "Shares", "Price", "Amount", "Fee", "Description", "Source"])
    for r in conn.execute("""SELECT t.*, a.broker, a.name FROM transactions t JOIN accounts a ON a.id = t.account_id
                             ORDER BY t.date DESC, t.datetime_utc DESC"""):
        # A description that starts like a formula must stay text in a spreadsheet.
        text = r["description"] or ""
        w.writerow([r["date"], calc.broker_name(r["broker"]), r["name"], r["type"], r["symbol"] or r["raw_symbol"], r["units"], r["price"],
                    r["amount"], r["fee"], "'" + text if text[:1] in "=+-@" and text else text, r["source"]])


def copy_db(conn: sqlite3.Connection, path: Path) -> None:
    """Written under another name first, so a crash never leaves half a backup."""
    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    dest = sqlite3.connect(str(part))
    try:
        conn.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE")       # one plain file, with no -wal beside it
    finally:
        dest.close()
    os.replace(part, path)


def _ours(folder: Path) -> tuple[list[Path], list[Path]]:
    copies = sorted(p for p in folder.glob("portfolio-*.db") if COPY_NAME.fullmatch(p.name))
    days = sorted(p for p in (folder / "csv").glob("*") if p.is_dir() and DAY_NAME.fullmatch(p.name))
    return copies, days


def _prune(folder: Path) -> None:
    copies, days = _ours(folder)
    for old in copies[:-KEEP_DAILY_COPIES]:
        old.unlink(missing_ok=True)
    for old in days[:-KEEP_DAILY_COPIES]:
        for f in old.glob("*.csv"):
            f.unlink(missing_ok=True)
        if not any(old.iterdir()):
            old.rmdir()


def copy_out(backup_dir: Path, drive_dir: Path) -> int | None:
    """Copies what the Drive folder doesn't have yet. None when Drive isn't there: the next run catches up."""
    if not drive_dir.is_dir() and not drive_dir.parent.is_dir():
        return None
    copies, days = _ours(backup_dir)
    done = 0
    for src in [*copies, *(f for d in days for f in sorted(d.glob("*.csv")))]:
        dest = drive_dir / src.relative_to(backup_dir)
        here = src.stat()
        if dest.exists() and dest.stat().st_size == here.st_size and dest.stat().st_mtime >= here.st_mtime - 2:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        shutil.copy2(src, part)
        os.replace(part, dest)
        done += 1
    _prune(drive_dir)
    return done


# -- restore ---------------------------------------------------------------------------

class BadBackup(Exception):
    """The message is shown to the user."""


def open_backup(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise BadBackup(f"There is no file at {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sound = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        sound, tables = False, set()
    if not sound or not NEEDED <= tables:
        conn.close()
        raise BadBackup("That file is damaged or is not a backup from this app.")
    return conn


def newest(folder: Path) -> Path | None:
    copies, _ = _ours(folder)
    return copies[-1] if copies else None


def restore(source: Path, live: Path, backup_dir: Path) -> Path | None:
    """Puts a backup in place of the live database. Returns the safety copy of what was there before."""
    src = open_backup(source)
    try:
        live.parent.mkdir(parents=True, exist_ok=True)
        dest, kept = sqlite3.connect(str(live), timeout=30), None
        try:
            if dest.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                backup_dir.mkdir(parents=True, exist_ok=True)
                kept = backup_dir / f"before-restore-{re.sub(r'[^0-9]', '', now_iso())[:14]}.db"
                copy_db(dest, kept)
            src.backup(dest)
            dest.execute("PRAGMA journal_mode=WAL")
        finally:
            dest.close()
    finally:
        src.close()
    return kept


def totals(conn: sqlite3.Connection, today: date) -> dict[str, str]:
    """Every number that has to be the same after a restore, worked out again from the raw records."""
    from portfolio import views

    book = rebuild(conn, today)
    out = {f"{t} saved": str(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]) for t in CSV_TABLES}
    out["total value"] = f"{sum(a['value'] for a in views.accounts(conn, {})):.2f}"
    out["unrealized"] = f"{sum(r['gain'] for r in views.holdings(conn, today, None, {})['rows']):.2f}"
    for name in calc.RANGES:
        for b in calc.BROKERS.values():
            out[f"{b} realized {name}"] = f"{calc.realized(book, name, today, b).total:.2f}"
        out[f"income {name}"] = f"{sum(sum(v.values()) for v in calc.income(conn, name, today).values()):.2f}"
    return out
