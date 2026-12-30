"""The step-1 "Done when" checks, each with the evidence it was judged on.

1. The second run adds nothing.
2. Every account matches SnapTrade's account list.
3. A second day's snapshot appears by itself (a scheduled run on a later day).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from portfolio.snaptrade_api import SnapTradeSource


@dataclass
class CheckResult:
    name: str
    status: str  # PASS, FAIL, WAITING, SKIPPED
    evidence: list[str] = field(default_factory=list)

    def render(self) -> str:
        head = f"[{self.status}] {self.name}"
        return "\n".join([head] + [f"    {e}" for e in self.evidence])


def check_second_run_adds_nothing(conn: sqlite3.Connection) -> CheckResult:
    runs = conn.execute(
        "SELECT * FROM sync_runs WHERE ok=1 ORDER BY id DESC LIMIT 2"
    ).fetchall()
    name = "Second run adds nothing"
    if len(runs) < 2:
        return CheckResult(name, "WAITING", [f"only {len(runs)} successful run(s) so far; need two"])
    latest, previous = runs[0], runs[1]
    ev = [
        f"run {previous['id']} ({previous['day']}): tx new {previous['tx_new']}, updated {previous['tx_updated']}",
        f"run {latest['id']} ({latest['day']}): accounts new {latest['accounts_new']}, tx new {latest['tx_new']}, "
        f"tx updated {latest['tx_updated']}, tx unchanged {latest['tx_unchanged']}, "
        f"positions changed {latest['positions_changed']}, snapshots changed {latest['balances_changed']}",
    ]
    same_day = latest["day"] == previous["day"]
    quiet = (
        latest["accounts_new"] == 0 and latest["tx_new"] == 0 and latest["tx_updated"] == 0
        and latest["positions_changed"] == 0 and latest["balances_changed"] == 0
    )
    if not same_day:
        # On a new day, new snapshot rows are expected. Judge on transactions and accounts only.
        quiet = latest["accounts_new"] == 0 and latest["tx_new"] == 0 and latest["tx_updated"] == 0
        ev.append("runs are on different days, so new snapshot rows are expected and not counted against it")
    return CheckResult(name, "PASS" if quiet else "FAIL", ev)


def check_accounts_match(conn: sqlite3.Connection, source: SnapTradeSource | None) -> CheckResult:
    name = "Every account matches SnapTrade's account list"
    if source is None:
        return CheckResult(name, "SKIPPED", ["no SnapTrade keys in .env, so the live list could not be fetched"])
    live = {a["id"]: a for a in source.list_accounts()}
    last_run = conn.execute("SELECT started_at FROM sync_runs WHERE ok=1 ORDER BY id DESC LIMIT 1").fetchone()
    if last_run is None:
        return CheckResult(name, "WAITING", ["no successful sync yet"])
    stored = {r["id"]: r for r in conn.execute("SELECT * FROM accounts WHERE last_seen >= ?", (last_run["started_at"],))}
    missing = sorted(set(live) - set(stored))
    extra = sorted(set(stored) - set(live))
    ev = [f"SnapTrade lists {len(live)} account(s); database has {len(stored)} seen in the last run"]
    for aid in live:
        a = live[aid]
        s = stored.get(aid)
        label = f"{a.get('institution_id') or '?'} {a.get('display_name') or ''} ({a.get('masked_account_number') or ''})"
        if s is None:
            ev.append(f"  MISSING in database: {label}")
        else:
            same_kind = (s["kind"] or "") == str(a.get("kind") or "").lower()
            ev.append(f"  ok: {label}" + ("" if same_kind else "  (kind differs)"))
    for aid in extra:
        ev.append(f"  EXTRA in database, not at SnapTrade: {stored[aid]['broker']} {stored[aid]['name']}")
    return CheckResult(name, "PASS" if not missing and not extra else "FAIL", ev)


def check_second_day_snapshot(conn: sqlite3.Connection) -> CheckResult:
    name = "A second day's snapshot appears by itself"
    days = [r["day"] for r in conn.execute("SELECT DISTINCT day FROM balances_daily ORDER BY day")]
    ev = [f"snapshot days so far: {', '.join(days) if days else 'none'}"]
    if len(days) < 2:
        return CheckResult(name, "WAITING", ev + ["need a snapshot on a second calendar day"])
    scheduled = conn.execute(
        "SELECT day, started_at FROM sync_runs WHERE ok=1 AND trigger='scheduled' AND day > ? ORDER BY id DESC LIMIT 1",
        (days[0],),
    ).fetchone()
    if scheduled is None:
        return CheckResult(
            name, "WAITING", ev + ["a later day exists, but no run on it was started by Task Scheduler (trigger=scheduled)"]
        )
    ev.append(f"scheduled run on {scheduled['day']} at {scheduled['started_at']} wrote that day's snapshot")
    return CheckResult(name, "PASS", ev)


def run_all(conn: sqlite3.Connection, source: SnapTradeSource | None) -> list[CheckResult]:
    return [
        check_second_run_adds_nothing(conn),
        check_accounts_match(conn, source),
        check_second_day_snapshot(conn),
    ]
