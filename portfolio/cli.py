"""Command line: python -m portfolio <command>."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

from portfolio import backup as backup_mod
from portfolio import calc, checks, db
from portfolio.config import Settings, load_settings, missing_keys_message
from portfolio.plain import today_central
from portfolio.rebuild import rebuild
from portfolio.sync import run_sync


def _setup_logging(settings: Settings) -> None:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers = [logging.StreamHandler(sys.stderr), logging.FileHandler(settings.log_dir / "portfolio.log", encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)
    for noisy in ("urllib3", "httpx", "httpcore", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _client(settings: Settings):
    if not settings.has_snaptrade_keys:
        return None
    from portfolio.snaptrade_api import SnapTradeClient

    return SnapTradeClient(settings.snaptrade_client_id, settings.snaptrade_consumer_key)


def cmd_init_db(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    conn.close()
    print(f"database ready at {settings.db_path}")
    return 0


def cmd_sync(settings: Settings, args) -> int:
    today = date.fromisoformat(args.today) if args.today else today_central()
    return sync_once(settings, today, args.trigger, args.full, not args.no_backup)


def sync_once(settings: Settings, today: date, trigger: str, full: bool = False, with_backup: bool = True) -> int:
    """Sync, recalculate, back up. Used by the command line, Task Scheduler and the app's Sync now button."""
    client = _client(settings)
    if client is None:
        print(missing_keys_message(), file=sys.stderr)
        return 2
    conn = db.connect(settings.db_path)
    report = run_sync(client, conn, today, settings.history_start, trigger=trigger, full=full)
    print(report.summary())
    if trigger == "scheduled":
        update_closes(settings, conn, today)
    rebuilt = _rebuild_after_sync(conn, today)
    if trigger == "scheduled" and report.ok:
        check_alerts(settings, conn, today)
    if (report.ok or report.downloads_failed) and with_backup:
        back_up(settings, conn, today)
    conn.close()
    return 0 if report.ok and rebuilt else 1


def update_closes(settings: Settings, conn, today: date) -> dict | None:
    """Past prices and splits are an extra: a problem here never fails the sync."""
    from portfolio.closes import Tiingo, update

    if not settings.tiingo_api_key:
        return None
    try:
        r = update(conn, Tiingo(settings.tiingo_api_key), today)
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).error("past prices failed: %s", type(e).__name__)
        print(f"past prices failed ({type(e).__name__})", file=sys.stderr)
        return None
    print(f"past prices: {r['done']} tickers updated, {r['left']} left" + (f", stopped: {r['stopped']}" if r["stopped"] else "")
          + (f", not found: {', '.join(r['unknown'])}" if r["unknown"] else ""))
    return r


def check_alerts(settings: Settings, conn, today: date) -> bool:
    """Like past prices, an extra: a problem here never fails the sync."""
    from portfolio import alerts
    from portfolio.quotes import Finnhub

    try:
        model = conn.execute("SELECT value FROM settings WHERE key='claude_model'").fetchone()[0]
        line = alerts.check(conn, today, Finnhub(settings.finnhub_api_key).news if settings.finnhub_api_key else None,
                            alerts.Claude(settings.anthropic_api_key, model) if settings.anthropic_api_key else None, _phone(settings))
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).error("alert check failed: %s", type(e).__name__)
        print(f"alert check failed ({type(e).__name__})", file=sys.stderr)
        return False
    print("alerts: " + line)
    return True


def _phone(settings: Settings):
    from portfolio.alerts import MIN_TOPIC, Ntfy

    if not settings.ntfy_topic:
        return None
    if len(settings.ntfy_topic) < MIN_TOPIC:
        print(f"NTFY_TOPIC in .env is too easy to guess. Use at least {MIN_TOPIC} characters.", file=sys.stderr)
        return None
    return Ntfy(settings.ntfy_topic, settings.ntfy_server)


def cmd_alerts(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    ok = check_alerts(settings, conn, today_central())
    conn.close()
    return 0 if ok else 1


def cmd_test_alert(settings: Settings, args) -> int:
    """The same message as a real one, about a ticker that doesn't exist."""
    from portfolio.alerts import push_text

    phone = _phone(settings)
    if phone is None:
        print("Add NTFY_TOPIC to .env first.", file=sys.stderr)
        return 2
    title, message = push_text([("TEST", "31")])
    if not phone.send(title, message):
        print("The message could not be sent. Check the internet connection and NTFY_TOPIC.", file=sys.stderr)
        return 1
    print("Sent. It should be on the phone now.")
    return 0


def back_up(settings: Settings, conn, today: date) -> dict:
    paths = backup_mod.backup(conn, settings.backup_dir, today)
    print(f"backup written: {paths['db']}")
    if settings.backup_copy_dir:
        try:
            copied = backup_mod.copy_out(settings.backup_dir, settings.backup_copy_dir)
            print("The backup copy folder isn't there right now. The next run will catch up." if copied is None else f"copied {copied} files to the backup copy folder")
        except OSError as e:
            logging.getLogger(__name__).error("backup copy failed: %s", type(e).__name__)
            print(f"backup copy failed ({type(e).__name__}). The next run will try again.", file=sys.stderr)
    return paths


def cmd_prices(settings: Settings, args) -> int:
    if not settings.tiingo_api_key:
        print("Add TIINGO_API_KEY to .env first.", file=sys.stderr)
        return 2
    conn = db.connect(settings.db_path)
    r = update_closes(settings, conn, today_central())
    ok = _rebuild_after_sync(conn, today_central())
    conn.close()
    return 0 if ok and r and r["stopped"] in (None, "hourly limit reached") else 1


def _rebuild_after_sync(conn, today: date) -> bool:
    """A calculation problem must never cost us the day's snapshot, which is already saved."""
    try:
        book = rebuild(conn, today)
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).error("calculations failed: %s", type(e).__name__)
        print(f"calculations failed ({type(e).__name__}); the synced data is saved", file=sys.stderr)
        return False
    print(f"calculations rebuilt: {len(book.trades)} trades, {sum(map(len, book.lots.values()))} open lots")
    return True


def cmd_serve(settings: Settings, args) -> int:
    import uvicorn

    from portfolio.server import WEB_DIR, create_app

    db.connect(settings.db_path).close()        # create any missing tables before the read-only server starts
    if not (WEB_DIR / "index.html").exists():
        print("The web app is not built yet. Run scripts\\build-web.ps1 first.", file=sys.stderr)
        return 2
    from portfolio.auth import MIN_LENGTH

    if settings.app_password and len(settings.app_password) < MIN_LENGTH:
        logging.getLogger(__name__).error("APP_PASSWORD in .env is too short. Use at least %d characters.", MIN_LENGTH)
        return 2
    import socket

    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"The app is already running. Just open http://127.0.0.1:{args.port}")
            print("If that page isn't the app, another program is using this port.")
            return 0
    print(f"Open http://127.0.0.1:{args.port}")
    live = None
    if settings.finnhub_api_key:
        from portfolio import views
        from portfolio.quotes import Finnhub, LiveQuotes

        live = LiveQuotes(Finnhub(settings.finnhub_api_key), settings.db_path, lambda conn: views.live_symbols(conn, today_central()))
        live.start()
    else:
        print("No FINNHUB_API_KEY in .env, so prices are the ones from the last sync.")
    uvicorn.run(create_app(settings, live=live), host="127.0.0.1", port=args.port, access_log=False)
    return 0


def cmd_rebuild(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    ok = _rebuild_after_sync(conn, today_central())
    conn.close()
    return 0 if ok else 1


def cmd_report(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    today = date.fromisoformat(args.today) if args.today else today_central()
    book = calc.build_book(calc.load_fills(conn, today))
    print(f"Realized profit as of {today}")
    print(f"{'range':<7}{'broker':<12}{'total':>12}{'short':>12}{'long':>12}{'div+int':>12}{'no cost':>9}")
    for name in calc.RANGES:
        paid = calc.income(conn, name, today)
        for broker in calc.BROKERS.values():
            r = calc.realized(book, name, today, broker)
            print(f"{name:<7}{broker:<12}{r.total:>12,.0f}{r.short:>12,.0f}{r.long:>12,.0f}"
                  f"{sum(paid.get(broker, {}).values()):>12,.0f}{r.no_cost_sales:>9}")
        print(f"{name:<7}{'All':<12}{calc.realized(book, name, today).total:>12,.0f}")
    print("5Y is incomplete until old CSV files and stock splits are loaded.")
    return 0


def cmd_accounts(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    rows = conn.execute("SELECT broker, name, number, kind, raw_type, cash_or_margin, status, net_value, last_seen FROM accounts ORDER BY broker, name").fetchall()
    if not rows:
        print("no accounts yet; run: python -m portfolio sync")
        return 0
    print(f"{'broker':<14}{'name':<34}{'number':<10}{'kind':<12}{'type':<14}{'c/m':<8}{'status':<10}{'value':>14}  last seen")
    for r in rows:
        print(f"{(r['broker'] or ''):<14}{(r['name'] or '')[:33]:<34}{(r['number'] or ''):<10}{(r['kind'] or ''):<12}"
              f"{(r['raw_type'] or '')[:13]:<14}{(r['cash_or_margin'] or ''):<8}{(r['status'] or ''):<10}{(r['net_value'] or '-'):>14}  {r['last_seen']}")
    return 0


def cmd_status(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    def one(sql, *p):
        return conn.execute(sql, p).fetchone()[0]
    print(f"database: {settings.db_path}")
    print(f"accounts: {one('SELECT count(*) FROM accounts')}")
    print(f"transactions: {one('SELECT count(*) FROM transactions')}  (dates {one('SELECT min(date) FROM transactions')} to {one('SELECT max(date) FROM transactions')})")
    print(f"position rows: {one('SELECT count(*) FROM positions_daily')}")
    print(f"snapshot days: {one('SELECT count(DISTINCT day) FROM balances_daily')}")
    print("recent runs:")
    for r in conn.execute("SELECT id, day, trigger, ok, started_at, tx_new, tx_updated, error FROM sync_runs ORDER BY id DESC LIMIT 8"):
        print(f"  run {r['id']} {r['day']} {r['trigger']:<9} {'ok ' if r['ok'] else 'FAIL'} started {r['started_at']} tx new {r['tx_new']} updated {r['tx_updated']} {r['error'] or ''}")
    return 0


def cmd_backup(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    back_up(settings, conn, today_central())
    return 0


def cmd_restore(settings: Settings, args) -> int:
    source = Path(args.file) if args.file else backup_mod.newest(settings.backup_dir)
    if source is None:
        print("No backup found. Give the file to restore.", file=sys.stderr)
        return 2
    try:
        if args.check:
            return _check_backup(settings, source)
        if not args.yes:
            backup_mod.open_backup(source).close()
            print(f"This replaces the live data with {source}.")
            print("A safety copy of the live data is made first. Run it again with --yes to go ahead.")
            return 0
        kept = backup_mod.restore(source, settings.db_path, settings.backup_dir)
    except backup_mod.BadBackup as e:
        print(e, file=sys.stderr)
        return 2
    conn = db.connect(settings.db_path)
    ok = _rebuild_after_sync(conn, today_central())
    conn.close()
    print(f"restored from {source}" + (f"\nwhat was there before is in {kept}" if kept else ""))
    return 0 if ok else 1


def _check_backup(settings: Settings, source: Path) -> int:
    """Restores into a throwaway database and compares it with the live one. Changes neither."""
    import sqlite3
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        spare, now = Path(tmp) / "restored.db", Path(tmp) / "live.db"
        backup_mod.restore(source, spare, Path(tmp))
        live, copy = db.connect_readonly(settings.db_path), sqlite3.connect(str(now))
        live.backup(copy)
        live.close(), copy.close()
        both = []
        for path in (now, spare):
            conn = db.connect(path)
            both.append(backup_mod.totals(conn, today_central()))
            conn.close()
    different = [k for k in both[0] if both[0][k] != both[1].get(k)]
    print(f"checked {source}")
    print(f"{len(both[0]) - len(different)} of {len(both[0])} totals are the same after a restore")
    if different:
        print("different: " + ", ".join(different))
        print("That is expected if a sync or an import ran after this backup.")
    return 1 if different else 0


def cmd_import(settings: Settings, args) -> int:
    from portfolio import imports

    conn = db.connect(settings.db_path)
    try:
        found = imports.preview(conn, imports.decode(Path(args.file).read_bytes()), args.account)
    except (imports.BadFile, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    s = imports.summary(conn, found)
    print(f"{s['new']} new rows" + (f", {s['first']} to {s['last']}" if s["new"] else ""))
    print(f"{s['on_file']} already on file, {s['covered']} left out because the broker connection covers those days")
    for g in s["groups"]:
        print(f"  {g['account']:<36}{g['type']:<14}{g['count']:>6}")
    for label, rows in (("not read", s["unknown"]), ("account not found", s["no_account"])):
        for r in rows:
            print(f"  {label}: {r['what']} ({r['count']})")
    if not args.save or not s["new"]:
        print("Nothing saved." + (" Add --save to save these rows." if s["new"] else ""))
        return 0
    imports.save(conn, found)
    conn.commit()
    print("saved")
    return 0 if _rebuild_after_sync(conn, today_central()) else 1


def cmd_demo(settings: Settings, args) -> int:
    """The whole app on made-up data. Uses no keys and never touches the real database."""
    import tempfile

    import uvicorn

    from portfolio.demo import build
    from portfolio.server import WEB_DIR, create_app

    if not (WEB_DIR / "index.html").exists():
        print("The web app is not built yet. Run scripts\\build-web.ps1 first.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        made_up = Settings("", "", Path(tmp) / "demo.db", Path(tmp) / "backups", settings.history_start, Path(tmp))
        build(made_up.db_path, today_central())
        print(f"Made-up data. Open http://127.0.0.1:{args.port}")
        uvicorn.run(create_app(made_up, start_sync=lambda: None), host="127.0.0.1", port=args.port, access_log=False)
    return 0


def cmd_check_step1(settings: Settings, args) -> int:
    conn = db.connect(settings.db_path)
    client = _client(settings)
    results = checks.run_all(conn, client)
    print("Step 1 'Done when' checks")
    for r in results:
        print(r.render())
    passed = all(r.status == "PASS" for r in results)
    print("\nRESULT:", "all three pass, step 1 is done" if passed else "not done yet")
    return 0 if passed else 1


def cmd_connect(settings: Settings, args) -> int:
    client = _client(settings)
    if client is None:
        print(missing_keys_message(), file=sys.stderr)
        return 2
    print("Open this address in a browser to connect a brokerage (read-only):")
    print(client.login_url())
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="portfolio", description="Personal, read-only dashboard over Robinhood, Fidelity and E*Trade.")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="create the database and tables").set_defaults(fn=cmd_init_db)
    s = sub.add_parser("sync", help="pull accounts, transactions, positions, balances; write today's snapshot and a backup")
    s.add_argument("--full", action="store_true", help="re-read full history instead of the last 30 days")
    s.add_argument("--trigger", choices=["manual", "scheduled"], default="manual")
    s.add_argument("--today", help="override the Central date (tests only), YYYY-MM-DD")
    s.add_argument("--no-backup", action="store_true")
    s.set_defaults(fn=cmd_sync)
    sub.add_parser("accounts", help="list stored accounts").set_defaults(fn=cmd_accounts)
    sub.add_parser("status", help="counts and recent runs").set_defaults(fn=cmd_status)
    sub.add_parser("rebuild", help="recalculate lots and sales from raw transactions").set_defaults(fn=cmd_rebuild)
    sub.add_parser("prices", help="past closing prices and stock splits from Tiingo, 45 tickers a run").set_defaults(fn=cmd_prices)
    sv = sub.add_parser("serve", help="run the web app on this PC")
    sv.add_argument("--port", type=int, default=8787)
    sv.set_defaults(fn=cmd_serve)
    rp = sub.add_parser("report", help="realized profit and income by broker and range")
    rp.add_argument("--today", help="YYYY-MM-DD, default today")
    rp.set_defaults(fn=cmd_report)
    sub.add_parser("backup", help="write a backup now").set_defaults(fn=cmd_backup)
    rs = sub.add_parser("restore", help="put a backup back in place of the live data")
    rs.add_argument("file", nargs="?", help="a portfolio-<date>.db file, default the newest backup")
    rs.add_argument("--check", action="store_true", help="only compare the totals after a trial restore")
    rs.add_argument("--yes", action="store_true", help="go ahead")
    rs.set_defaults(fn=cmd_restore)
    im = sub.add_parser("import-csv", help="add older history from a Fidelity or E*Trade CSV file. Shows a preview first")
    im.add_argument("file")
    im.add_argument("--account", help="account id, for files that don't name the account (E*Trade)")
    im.add_argument("--save", action="store_true", help="save the new rows")
    im.set_defaults(fn=cmd_import)
    sub.add_parser("alerts", help="check for fallen tickers now").set_defaults(fn=cmd_alerts)
    sub.add_parser("test-alert", help="send a test message to the phone").set_defaults(fn=cmd_test_alert)
    dm = sub.add_parser("demo", help="run the app on made-up data")
    dm.add_argument("--port", type=int, default=8789)
    dm.set_defaults(fn=cmd_demo)
    sub.add_parser("check-step1", help="run the three 'Done when' checks").set_defaults(fn=cmd_check_step1)
    sub.add_parser("connect", help="print the SnapTrade connection link").set_defaults(fn=cmd_connect)
    args = p.parse_args(argv)
    settings = load_settings()
    _setup_logging(settings)
    return args.fn(settings, args)
