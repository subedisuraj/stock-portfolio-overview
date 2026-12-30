from datetime import date

from portfolio import checks, db
from portfolio.backup import backup
from portfolio.plain import money, trade_date
from portfolio.sync import run_sync
from tests.fake_snaptrade import FakeSnapTrade

TODAY = date(2026, 12, 29)
START = date(2015, 1, 1)


def fresh():
    return db.connect(":memory:"), FakeSnapTrade()


def test_trade_date_rules():
    assert trade_date("2026-12-04T01:15:00Z") == "2026-12-03"   # evening Central trade, UTC next day
    assert trade_date("2026-12-04T15:15:00Z") == "2026-12-04"
    assert trade_date("2026-12-15T00:00:00Z") == "2026-12-15"   # date-only record, keep UTC date
    assert trade_date("2026-12-15") == "2026-12-15"
    assert trade_date(None) is None


def test_money_is_decimal_text():
    assert money("10020.750") == "10020.75"
    assert money(0.1) == "0.1"
    assert money(None) is None
    assert money("abc") is None


def test_first_sync_loads_everything():
    conn, src = fresh()
    r = run_sync(src, conn, TODAY, START)
    assert r.ok, r.error
    assert r.accounts_seen == 6 and r.accounts_new == 6
    assert r.tx_new == 8 and r.tx_updated == 0
    assert r.balances_written == 6 and r.positions_written == 7
    # first sync asks from the account's first_transaction_date
    assert ("transactions", "acc-rh-1", "2024-12-30", "2026-12-29") in src.calls
    # raw json saved verbatim, and cleaned fields are decimal text
    row = conn.execute("SELECT * FROM transactions WHERE record_key='t1'").fetchone()
    assert row["date"] == "2026-12-08" and row["symbol"] == "BRLO" and row["units"] == "-40"
    assert '"transaction_id":"t1"' in row["raw_json"]
    # a row with no transaction_id still gets a stable key
    assert conn.execute("SELECT count(*) FROM transactions WHERE record_key LIKE 'h:%'").fetchone()[0] == 1
    snap = conn.execute("SELECT * FROM balances_daily WHERE account_id='acc-rh-1'").fetchone()
    assert snap["total_value"] == "48000" and snap["buying_power"] == "8000" and snap["margin_loan"] == "0"


def test_second_run_adds_nothing_and_rereads_30_days():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    src.calls.clear()
    r2 = run_sync(src, conn, TODAY, START)
    assert r2.ok and r2.adds_nothing, r2.summary()
    assert r2.tx_unchanged == 4  # only the last-30-day rows are re-read
    assert ("transactions", "acc-rh-1", "2026-11-29", "2026-12-29") in src.calls
    assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 8
    assert checks.check_second_run_adds_nothing(conn).status == "PASS"


def test_new_timestamp_and_price_are_stored_but_not_counted_as_changes():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    for b in src.bal_data.values():
        b["data_freshness"]["as_of"] = "2026-12-29T22:42:00Z"
    src.pos_data["acc-rh-1"][0]["price"] = "231.00"
    r = run_sync(src, conn, TODAY, START)
    assert r.adds_nothing, r.summary()
    assert conn.execute("SELECT as_of FROM balances_daily WHERE account_id='acc-rh-1'").fetchone()[0] == "2026-12-29T22:42:00Z"
    assert conn.execute("SELECT price FROM positions_daily WHERE account_id='acc-rh-1' AND symbol='CRUX'").fetchone()[0] == "231"


def test_real_cash_or_share_changes_are_still_counted():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    src.bal_data["acc-rh-1"]["cash"][0]["amount"] = "1.00"
    src.pos_data["acc-rh-1"][0]["units"] = "101"
    r = run_sync(src, conn, TODAY, START)
    assert r.balances_changed == 1 and r.positions_changed == 1
    assert checks.check_second_run_adds_nothing(conn).status == "FAIL"


def test_a_corrected_transaction_is_updated_not_duplicated():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    src.tx_data["acc-rh-1"][0]["price"] = "250.70"
    r = run_sync(src, conn, TODAY, START)
    assert r.tx_updated == 1 and r.tx_new == 0
    assert conn.execute("SELECT price FROM transactions WHERE record_key='t1'").fetchone()[0] == "250.7"
    assert checks.check_second_run_adds_nothing(conn).status == "FAIL"


def test_accounts_match_check():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    assert checks.check_accounts_match(conn, src).status == "PASS"
    src.accounts.append({"id": "acc-new", "kind": "investment", "institution_id": "etrade", "display_name": "IRA"})
    res = checks.check_accounts_match(conn, src)
    assert res.status == "FAIL" and any("MISSING" in e for e in res.evidence)
    assert checks.check_accounts_match(conn, None).status == "SKIPPED"


def test_second_day_snapshot_needs_a_scheduled_run():
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    assert checks.check_second_day_snapshot(conn).status == "WAITING"
    run_sync(src, conn, date(2026, 12, 30), START)  # manual run on day two: not enough
    assert checks.check_second_day_snapshot(conn).status == "WAITING"
    r = run_sync(src, conn, date(2026, 12, 31), START, trigger="scheduled")
    assert r.ok and r.tx_new == 0
    assert checks.check_second_day_snapshot(conn).status == "PASS"
    assert conn.execute("SELECT count(DISTINCT day) FROM balances_daily").fetchone()[0] == 3
    assert checks.check_second_run_adds_nothing(conn).status == "PASS"


def test_a_failed_download_fails_the_run_but_keeps_the_rest():
    conn, src = fresh()

    def boom(aid):
        raise RuntimeError("HTTP 403")

    src.positions = boom
    r = run_sync(src, conn, TODAY, START)
    assert not r.ok and r.positions_written == 0 and any("positions unavailable" in n for n in r.notes)
    assert r.tx_new == 8 and r.balances_written == 6  # what did arrive is kept
    assert conn.execute("SELECT count(*) FROM balances_daily").fetchone()[0] == 6
    run_sync(src, conn, TODAY, START)  # two broken runs in a row must not pass the check
    assert checks.check_second_run_adds_nothing(conn).status == "WAITING"
    assert checks.check_second_day_snapshot(conn).status == "WAITING"


def test_backup_writes_db_and_csv(tmp_path):
    conn, src = fresh()
    run_sync(src, conn, TODAY, START)
    out = backup(conn, tmp_path, TODAY)
    assert out["db"].exists() and out["transactions"].exists()
    import sqlite3
    copy = sqlite3.connect(str(out["db"]))
    assert copy.execute("SELECT count(*) FROM transactions").fetchone()[0] == 8
    text = out["transactions"].read_text(encoding="utf-8")
    assert text.startswith("record_key,account_id,date") and "BRLO" in text


def test_api_errors_are_recorded_without_the_body():
    from portfolio.sync import safe_error

    class Boom(Exception):
        status = 401
        reason = "Unauthorized"
        body = {"detail": "Invalid clientId provided - secret-id"}

    text = safe_error(Boom("Invalid clientId provided - secret-id"))
    assert "secret-id" not in text and "401" in text and ".env" in text


def test_sync_failure_is_recorded_and_not_raised():
    conn, src = fresh()

    def boom():
        raise RuntimeError("network down")

    src.list_accounts = boom
    r = run_sync(src, conn, TODAY, START)
    assert not r.ok and "network down" in r.error
    assert conn.execute("SELECT ok, error FROM sync_runs").fetchone()[0] == 0
