"""One sync: accounts, transactions, positions, balances, daily snapshot.

Safe to run as often as you like. A second run on the same data changes
nothing, and the report says so in numbers.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from portfolio.plain import canonical_json, money, now_iso, stable_hash, trade_date
from portfolio.snaptrade_api import SnapTradeSource, window_for_resync

log = logging.getLogger(__name__)

ACCOUNT_KINDS_WITH_DATA = {"investment", "stock_plan", "deposit"}


@dataclass
class SyncReport:
    run_id: int = 0
    day: str = ""
    trigger: str = "manual"
    accounts_seen: int = 0
    accounts_new: int = 0
    tx_new: int = 0
    tx_updated: int = 0
    tx_unchanged: int = 0
    positions_written: int = 0
    positions_changed: int = 0
    balances_written: int = 0
    balances_changed: int = 0
    notes: list[str] = field(default_factory=list)
    downloads_failed: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def adds_nothing(self) -> bool:
        return (
            self.ok
            and self.accounts_new == 0
            and self.tx_new == 0
            and self.tx_updated == 0
            and self.positions_changed == 0
            and self.balances_changed == 0
        )

    def summary(self) -> str:
        lines = [
            f"run {self.run_id} for {self.day} ({self.trigger}): {'ok' if self.ok else 'FAILED: ' + str(self.error)}",
            f"  accounts seen {self.accounts_seen}, new {self.accounts_new}",
            f"  transactions new {self.tx_new}, updated {self.tx_updated}, unchanged {self.tx_unchanged}",
            f"  positions written {self.positions_written} (changed {self.positions_changed})",
            f"  snapshots written {self.balances_written} (changed {self.balances_changed})",
        ]
        lines.extend(f"  note: {n}" for n in self.notes)
        return "\n".join(lines)


def run_sync(
    source: SnapTradeSource,
    conn: sqlite3.Connection,
    today: date,
    history_start: date,
    trigger: str = "manual",
    full: bool = False,
) -> SyncReport:
    report = SyncReport(day=today.isoformat(), trigger=trigger)
    started = now_iso()
    cur = conn.execute(
        "INSERT INTO sync_runs(started_at, day, trigger) VALUES (?, ?, ?)", (started, report.day, trigger)
    )
    report.run_id = cur.lastrowid
    conn.commit()
    try:
        accounts = source.list_accounts()
        _upsert_accounts(conn, accounts, report)
        data_accounts = [a for a in accounts if _kind(a) in ACCOUNT_KINDS_WITH_DATA]
        # Interleave endpoints across accounts so no single account bucket is hit in a burst.
        for a in data_accounts:
            _sync_balances(source, conn, a, today, report)
        for a in data_accounts:
            _sync_positions(source, conn, a, today, report)
        for a in data_accounts:
            _sync_transactions(source, conn, a, today, history_start, full, report)
        # Keep whatever did arrive, but never call an incomplete run a success.
        conn.commit()
        if report.downloads_failed:
            report.error = f"incomplete: {report.downloads_failed} download(s) failed, see notes"
            log.error("sync %s", report.error)
    except Exception as e:  # noqa: BLE001 - recorded, then re-raised by caller if wanted
        conn.rollback()
        report.error = safe_error(e)
        log.error("sync failed: %s", report.error)
    conn.execute(
        """UPDATE sync_runs SET finished_at=?, ok=?, accounts_seen=?, accounts_new=?, tx_new=?, tx_updated=?,
           tx_unchanged=?, positions_written=?, positions_changed=?, balances_written=?, balances_changed=?,
           error=?, notes=? WHERE id=?""",
        (
            now_iso(), int(report.ok), report.accounts_seen, report.accounts_new, report.tx_new,
            report.tx_updated, report.tx_unchanged, report.positions_written, report.positions_changed,
            report.balances_written, report.balances_changed, report.error, "\n".join(report.notes), report.run_id,
        ),
    )
    conn.commit()
    return report


def safe_error(e: BaseException) -> str:
    """Error text that never carries keys, balances or response bodies.

    SnapTrade echoes the client id inside some error bodies, so only the HTTP
    status and reason are kept for API errors.
    """
    status = getattr(e, "status", None)
    if status is not None:
        reason = getattr(e, "reason", "") or ""
        hint = " (check the keys in .env)" if status in (401, 403) else ""
        return f"{type(e).__name__}: HTTP {status} {reason}{hint}".strip()
    return f"{type(e).__name__}: {e}"


# -- accounts -----------------------------------------------------------------

def _kind(account: dict) -> str:
    return str(account.get("kind") or "").lower()


def _net_value(account: dict) -> tuple[str | None, str | None]:
    nv = account.get("net_value") or account.get("balance", {}).get("total") if isinstance(account, dict) else None
    if isinstance(nv, dict):
        return money(nv.get("amount")), nv.get("currency")
    return None, None


def _upsert_accounts(conn: sqlite3.Connection, accounts: list[dict], report: SyncReport) -> None:
    now = now_iso()
    report.accounts_seen = len(accounts)
    for a in accounts:
        raw = canonical_json(a)
        value, currency = _net_value(a)
        row = conn.execute("SELECT id FROM accounts WHERE id=?", (a["id"],)).fetchone()
        if row is None:
            report.accounts_new += 1
        conn.execute(
            """INSERT INTO accounts(id, connection_id, broker, name, number, kind, raw_type, cash_or_margin, status,
                                    net_value, currency, first_seen, last_seen, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET connection_id=excluded.connection_id, broker=excluded.broker,
                 name=excluded.name, number=excluded.number, kind=excluded.kind, raw_type=excluded.raw_type,
                 cash_or_margin=excluded.cash_or_margin, status=excluded.status, net_value=excluded.net_value,
                 currency=excluded.currency, last_seen=excluded.last_seen, raw_json=excluded.raw_json""",
            (
                a["id"], a.get("connection_id"), a.get("institution_id") or a.get("institution_name"),
                a.get("display_name") or a.get("name"), a.get("masked_account_number") or a.get("number"),
                _kind(a), a.get("raw_type"), a.get("cash_or_margin"), a.get("status"), value, currency, now, now, raw,
            ),
        )


# -- balances / snapshot --------------------------------------------------------

def _usd_amount(entries, prefer_basis: tuple[str, ...] = ()) -> tuple[str | None, str | None]:
    """Pick the USD entry (or the only one). Returns (amount, basis)."""
    if not isinstance(entries, list) or not entries:
        return None, None
    usd = [e for e in entries if isinstance(e, dict) and str(e.get("currency", "")).upper() in ("USD", "")] or [
        e for e in entries if isinstance(e, dict)
    ]
    for basis in prefer_basis:
        for e in usd:
            if str(e.get("basis", "")).lower() == basis:
                return money(e.get("amount")), e.get("basis")
    e = usd[0]
    return money(e.get("amount")), e.get("basis")


def _without(raw: str, field_name: str) -> str:
    """Raw JSON minus one top-level field, for change detection only.

    SnapTrade restamps data_freshness on every fetch and position prices move
    between fetches. Neither means the second run added anything. The full raw
    JSON is still what gets stored.
    """
    body = json.loads(raw)
    if isinstance(body, dict):
        body.pop(field_name, None)
    return canonical_json(body)


def _sync_balances(source, conn, account: dict, today: date, report: SyncReport) -> None:
    aid = account["id"]
    try:
        body = source.balances(aid)
    except Exception as e:  # noqa: BLE001
        report.notes.append(f"balances unavailable for account {_label(account)}: {safe_error(e)}")
        report.downloads_failed += 1
        return
    cash, _ = _usd_amount(body.get("cash"))
    buying_power, basis = _usd_amount(body.get("buying_power"), prefer_basis=("margin", "settled", "cash"))
    margin = body.get("margin") or {}
    loan, _ = _usd_amount(margin.get("loan_balances") if isinstance(margin, dict) else None)
    nv = body.get("net_value") if isinstance(body.get("net_value"), dict) else None
    total = money(nv.get("amount")) if nv else _net_value(account)[0]
    freshness = body.get("data_freshness") or {}
    as_of = freshness.get("as_of") if isinstance(freshness, dict) else None
    raw = canonical_json(body)
    day = today.isoformat()
    old = conn.execute("SELECT raw_json FROM balances_daily WHERE account_id=? AND day=?", (aid, day)).fetchone()
    if old is None or _without(old["raw_json"], "data_freshness") != _without(raw, "data_freshness"):
        report.balances_changed += 1
    conn.execute(
        """INSERT INTO balances_daily(account_id, day, cash, buying_power, buying_power_basis, margin_loan, total_value,
                                      cash_or_margin, as_of, written_at, raw_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(account_id, day) DO UPDATE SET cash=excluded.cash, buying_power=excluded.buying_power,
             buying_power_basis=excluded.buying_power_basis, margin_loan=excluded.margin_loan,
             total_value=excluded.total_value, cash_or_margin=excluded.cash_or_margin, as_of=excluded.as_of,
             written_at=excluded.written_at, raw_json=excluded.raw_json""",
        (aid, day, cash, buying_power, basis, loan, total, body.get("cash_or_margin"), as_of, now_iso(), raw),
    )
    report.balances_written += 1


# -- positions ------------------------------------------------------------------

def _instrument(obj: dict) -> tuple[str | None, str | None, str | None]:
    inst = obj.get("instrument") if isinstance(obj, dict) else None
    if not isinstance(inst, dict):
        return None, None, None
    kind = inst.get("kind")
    symbol = inst.get("symbol") or inst.get("code")
    if kind == "option" and isinstance(inst.get("underlying"), dict):
        symbol = symbol or inst["underlying"].get("symbol")
    return symbol, inst.get("raw_symbol"), kind


def _sync_positions(source, conn, account: dict, today: date, report: SyncReport) -> None:
    aid = account["id"]
    try:
        body = source.positions(aid)
    except Exception as e:  # noqa: BLE001
        report.notes.append(f"positions unavailable for account {_label(account)}: {safe_error(e)}")
        report.downloads_failed += 1
        return
    results = body.get("results") if isinstance(body, dict) else body
    freshness = body.get("data_freshness") if isinstance(body, dict) else None
    as_of = freshness.get("as_of") if isinstance(freshness, dict) else None
    day = today.isoformat()
    before = {
        r["symbol"]: _without(r["raw_json"], "price")
        for r in conn.execute("SELECT symbol, raw_json FROM positions_daily WHERE account_id=? AND day=?", (aid, day))
    }
    conn.execute("DELETE FROM positions_daily WHERE account_id=? AND day=?", (aid, day))
    after: dict[str, str] = {}
    for p in results or []:
        symbol, raw_symbol, kind = _instrument(p)
        key = symbol or raw_symbol or stable_hash(canonical_json(p.get("instrument")))
        raw = canonical_json(p)
        if key in after:  # same symbol twice (rare); keep both by suffixing
            key = f"{key}#{len(after)}"
        after[key] = _without(raw, "price")
        conn.execute(
            """INSERT INTO positions_daily(account_id, day, symbol, raw_symbol, instrument_kind, units, price,
                                           cost_basis, currency, cash_equivalent, as_of, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                aid, day, key, raw_symbol, kind, money(p.get("units")), money(p.get("price")),
                money(p.get("cost_basis")), p.get("currency"), int(bool(p.get("cash_equivalent"))), as_of, raw,
            ),
        )
        report.positions_written += 1
    if before != after:
        report.positions_changed += 1


# -- transactions -----------------------------------------------------------------

def _record_key(aid: str, t: dict) -> str:
    tid = t.get("transaction_id") or t.get("id")
    if tid:
        return str(tid)
    symbol, raw_symbol, _ = _instrument(t)
    return "h:" + stable_hash(
        aid, t.get("date") or t.get("trade_date"), t.get("type"), symbol or raw_symbol, money(t.get("units")),
        money(t.get("amount")), money(t.get("price")), t.get("description"),
    )


def _sync_transactions(source, conn, account: dict, today: date, history_start: date, full: bool, report) -> None:
    aid = account["id"]
    have_any = conn.execute("SELECT 1 FROM transactions WHERE account_id=? LIMIT 1", (aid,)).fetchone()
    if full or not have_any:
        start = _first_transaction_date(account) or history_start
        end = today
    else:
        start, end = window_for_resync(today)
    try:
        rows = source.transactions(aid, start, end)
    except Exception as e:  # noqa: BLE001
        report.notes.append(f"transactions unavailable for account {_label(account)}: {safe_error(e)}")
        report.downloads_failed += 1
        return
    now = now_iso()
    seen: set[str] = set()
    for t in rows:
        key = _record_key(aid, t)
        if key in seen:
            continue
        seen.add(key)
        raw = canonical_json(t)
        old = conn.execute(
            "SELECT raw_json FROM transactions WHERE account_id=? AND record_key=?", (aid, key)
        ).fetchone()
        if old is not None and old["raw_json"] == raw:
            conn.execute(
                "UPDATE transactions SET last_seen=? WHERE account_id=? AND record_key=?", (now, aid, key)
            )
            report.tx_unchanged += 1
            continue
        symbol, raw_symbol, kind = _instrument(t)
        when = t.get("date") or t.get("trade_date")
        priced_in = t.get("priced_in") or t.get("currency")
        currency = priced_in.get("code") if isinstance(priced_in, dict) else priced_in
        conn.execute(
            """INSERT INTO transactions(record_key, account_id, date, datetime_utc, type, symbol, raw_symbol,
                                        instrument_kind, units, price, amount, fee, currency, description, source,
                                        first_seen, last_seen, raw_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(account_id, record_key) DO UPDATE SET date=excluded.date, datetime_utc=excluded.datetime_utc,
                 type=excluded.type, symbol=excluded.symbol, raw_symbol=excluded.raw_symbol,
                 instrument_kind=excluded.instrument_kind, units=excluded.units, price=excluded.price,
                 amount=excluded.amount, fee=excluded.fee, currency=excluded.currency,
                 description=excluded.description, last_seen=excluded.last_seen, raw_json=excluded.raw_json""",
            (
                key, aid, trade_date(when) or "", when, t.get("type"), symbol, raw_symbol, kind,
                money(t.get("units")), money(t.get("price")), money(t.get("amount")), money(t.get("fee")),
                currency, t.get("description"), "snaptrade", now, now, raw,
            ),
        )
        if old is None:
            report.tx_new += 1
        else:
            report.tx_updated += 1


def _first_transaction_date(account: dict) -> date | None:
    sync = account.get("sync_status") or {}
    tx = sync.get("transactions") if isinstance(sync, dict) else None
    text = tx.get("first_transaction_date") if isinstance(tx, dict) else None
    if not text:
        return None
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _label(account: dict) -> str:
    """Safe label for logs: broker and masked number, never values."""
    return f"{account.get('institution_id') or '?'} {account.get('masked_account_number') or ''}".strip()
