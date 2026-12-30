"""CSV import and export, the backup copy, and restoring. All rows are made up."""
import csv
import io
import shutil
import sqlite3
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from portfolio import backup, calc, db, demo, imports
from portfolio.cli import main

TODAY = date(2026, 12, 29)
FIDELITY = """

Brokerage

Run Date,Action,Symbol,Description,Type,Quantity,Price ($),Commission ($),Fees ($),Accrued Interest ($),Amount ($),Cash Balance ($),Settlement Date
03/04/2024, YOU BOUGHT ACME CORP (ACME) (Cash),ACME,ACME CORP,Cash,10,80,,,,-800,1200,03/06/2024
03/04/2024, YOU BOUGHT ACME CORP (ACME) (Cash),ACME,ACME CORP,Cash,10,80,,,,-800,400,03/06/2024
05/10/2024, YOU SOLD ACME CORP (ACME) (Cash),ACME,ACME CORP,Cash,-5,90,,0.02,,449.98,849.98,05/14/2024
06/03/2024, DIVIDEND RECEIVED ACME CORP (ACME) (Cash),ACME,ACME CORP,Cash,0,,,,,6.30,856.28,
06/03/2024, REINVESTMENT ACME CORP (ACME) (Cash),ACME,ACME CORP,Cash,0.07,90,,,,-6.30,849.98,
07/01/2024, SOMETHING NEW,ACME,ACME CORP,Cash,0,,,,,1,850.98,

"The data and information in this spreadsheet is provided to you solely for your use, 1/2/2025"
"""
ETRADE = """For Account:,#####0000

TransactionDate,TransactionType,SecurityType,Symbol,Quantity,Amount,Price,Commission,Description
02/01/24,Bought,EQ,DUNE,100,-2500.00,25.00,0,DUNE INC
02/20/24,Sold,EQ,DUNE,-40,"1,199.90",30.00,0,DUNE INC
"""


@pytest.fixture
def demo_db(tmp_path):
    path = tmp_path / "live.db"
    demo.build(path, TODAY)
    return path


def test_import_shows_a_preview_and_a_second_import_adds_nothing(demo_db):
    conn = db.connect(demo_db)
    before = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    found = imports.preview(conn, FIDELITY, "demo-fid")
    assert [(r.type, r.units, r.amount) for r in found.new] == [
        ("BUY", "10", "-800"), ("BUY", "10", "-800"), ("SELL", "-5", "449.98"), ("DIVIDEND", "0", "6.3"), ("REI", "0.07", "-6.3")]
    assert found.unknown == {"SOMETHING NEW": 1}
    assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == before       # nothing saved yet
    assert imports.save(conn, found) == 5
    again = imports.preview(conn, FIDELITY, "demo-fid")
    assert again.new == [] and again.on_file == 5
    sale = next(t for t in calc.build_book(calc.load_fills(conn, TODAY)).trades if t.symbol == "ACME" and t.side == "S" and t.account_id == "demo-fid")
    assert sale.profit == D("49.98")


def test_rows_the_broker_connection_already_has_are_left_out(demo_db):
    conn = db.connect(demo_db)
    old = conn.execute("SELECT * FROM transactions WHERE account_id='demo-et' AND type='BUY' ORDER BY date").fetchone()
    day = date.fromisoformat(old["date"])
    line = lambda d, units, amount: f"{d:%m/%d/%y},Bought,EQ,DUNE,{units},{amount},1,0,x\n"  # noqa: E731
    text = ETRADE + line(day, old["units"], old["amount"]) + line(day + timedelta(days=3), "7", "-70")
    found = imports.preview(conn, text, "demo-et")
    assert [r.day for r in found.new] == ["2024-02-01", "2024-02-20"] and (found.on_file, found.covered) == (1, 1)
    assert found.new[1].amount == "1199.9"


def test_files_that_cannot_be_read_say_why(demo_db):
    conn = db.connect(demo_db)
    with pytest.raises(imports.BadFile, match="Choose which account"):
        imports.preview(conn, ETRADE)
    with pytest.raises(imports.BadFile, match="doesn't look like"):
        imports.preview(conn, "a,b\n1,2\n", "demo-et")


def test_rows_go_to_the_account_named_in_the_file(demo_db):
    conn = db.connect(demo_db)
    conn.execute("UPDATE accounts SET number='***4321' WHERE id='demo-fid'")
    text = "Run Date,Account Number,Action,Symbol,Quantity,Price,Amount\n01/02/2024,X00004321,YOU BOUGHT,ACME,1,60,-60\n01/02/2024,Z00009999,YOU BOUGHT,ACME,1,60,-60\n"
    found = imports.preview(conn, text)
    assert [r.account_id for r in found.new] == ["demo-fid"] and found.no_account == {"ends in 9999": 1}


def test_a_restore_gives_the_same_totals(demo_db, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(demo_db))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("BACKUP_COPY_DIR", "")
    conn = db.connect(demo_db)
    want = backup.totals(conn, TODAY)
    saved = backup.backup(conn, tmp_path / "backups", TODAY)["db"]
    assert main(["restore", "--check"]) == 0 and "totals are the same" in capsys.readouterr().out
    conn.execute("DELETE FROM transactions WHERE account_id='demo-fid'")
    conn.execute("DELETE FROM balances_daily WHERE account_id='demo-et'")
    conn.commit()
    assert backup.totals(conn, TODAY) != want
    conn.close()
    assert main(["restore", "--check"]) == 1
    assert main(["restore"]) == 0 and "--yes" in capsys.readouterr().out                    # only says what it would do
    assert main(["restore", str(saved), "--yes"]) == 0
    assert backup.totals(db.connect(demo_db), TODAY) == want
    assert len(list((tmp_path / "backups").glob("before-restore-*.db"))) == 1               # what was there is kept


def test_a_damaged_backup_is_refused_before_anything_changes(demo_db, tmp_path):
    bad = tmp_path / "portfolio-2026-01-01.db"
    bad.write_bytes(b"not a database")
    empty = tmp_path / "portfolio-2026-01-02.db"
    sqlite3.connect(str(empty)).execute("CREATE TABLE x (y)").connection.close()
    for path in (bad, empty, tmp_path / "missing.db"):
        with pytest.raises(backup.BadBackup):
            backup.restore(path, demo_db, tmp_path / "b")
    assert not (tmp_path / "b").exists()


def test_the_drive_copy_waits_for_the_drive_and_then_catches_up(demo_db, tmp_path):
    conn, local, drive = db.connect(demo_db), tmp_path / "local", tmp_path / "G" / "My Drive" / "Portfolio"
    backup.backup(conn, local, TODAY - timedelta(days=1))
    assert backup.copy_out(local, drive) is None and not drive.exists()                     # nobody is signed in to Drive
    drive.parent.mkdir(parents=True)
    backup.backup(conn, local, TODAY)
    assert backup.copy_out(local, drive) == 2 * (1 + len(backup.CSV_TABLES))
    assert sorted(p.name for p in drive.glob("*.db")) == ["portfolio-2026-12-28.db", "portfolio-2026-12-29.db"]
    assert backup.copy_out(local, drive) == 0
    assert backup.totals(_copy(drive / "portfolio-2026-12-29.db", tmp_path), TODAY) == backup.totals(conn, TODAY)


def _copy(path, tmp_path):
    return db.connect(shutil.copy(path, tmp_path / "copy.db"))


def test_only_the_last_30_days_are_kept_and_nothing_else_is_touched(demo_db, tmp_path):
    conn, folder = db.connect(demo_db), tmp_path / "b"
    (folder / "csv" / "mine").mkdir(parents=True)
    (folder / "portfolio-notes.db").write_text("mine")
    for i in range(backup.KEEP_DAILY_COPIES + 2):
        day = TODAY - timedelta(days=i)
        (folder / f"portfolio-{day}.db").write_text("old")
    backup.backup(conn, folder, TODAY)
    assert len([p for p in folder.glob("portfolio-2*.db")]) == backup.KEEP_DAILY_COPIES
    assert (folder / "portfolio-notes.db").exists() and (folder / "csv" / "mine").exists()


def test_the_export_keeps_descriptions_as_text(demo_db):
    conn = db.connect(demo_db)
    conn.execute("UPDATE transactions SET description='=1+1' WHERE record_key='demo-1'")
    out = io.StringIO()
    backup.write_trades(conn, out)
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert len(rows) == conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    assert "'=1+1" in {r["Description"] for r in rows} and {r["Broker"] for r in rows} == {"Robinhood", "Fidelity", "E*Trade"}
