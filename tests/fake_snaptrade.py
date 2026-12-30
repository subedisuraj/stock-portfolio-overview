"""A stand-in for SnapTrade with the real response shapes (made-up numbers)."""
from __future__ import annotations

import copy
from datetime import date


def _acct(aid, inst, name, kind="investment", number="1234", cm="margin", value="1000.50"):
    return {
        "id": aid, "kind": kind, "connection_id": f"conn-{inst}", "institution_id": inst,
        "display_name": name, "masked_account_number": number, "raw_type": "Individual",
        "cash_or_margin": cm, "status": "open", "is_paper": False,
        "net_value": {"amount": value, "currency": "USD"},
        "sync_status": {"transactions": {"initial_sync_completed": True, "last_successful_sync": "2026-12-29T06:00:00Z",
                                         "first_transaction_date": "2024-12-30"}},
    }


ACCOUNTS = [
    _acct("acc-rh-1", "robinhood", "Individual", value="48000.00"),
    _acct("acc-rh-2", "robinhood", "Individual", number="5678", cm="cash", value="300.00"),
    _acct("acc-rh-chk", "robinhood", "Checking", kind="deposit", number="0001", cm="unknown", value="0"),
    _acct("acc-fid-1", "fidelity", "Individual", cm="cash", value="14000.00"),
    _acct("acc-et-1", "etrade", "Individual", cm="cash", value="5000.00"),
    _acct("acc-espp", "fidelity", "ESPP", kind="stock_plan", number="9999", cm="unknown", value="5400.00"),
]


def _tx(tid, when, typ, sym, units, price, amount, desc="", kind="stock"):
    inst = None if sym is None else {"kind": kind, "id": f"i-{sym}", "symbol": sym, "raw_symbol": sym, "currency": "USD"}
    return {"transaction_id": tid, "type": typ, "date": when, "description": desc, "instrument": inst,
            "priced_in": {"kind": "cash", "code": "USD"}, "amount": amount, "price": price, "units": units,
            "fee": "0", "fx_rate": None}


TRANSACTIONS = {
    "acc-rh-1": [
        _tx("t1", "2026-12-09T01:15:00Z", "SELL", "BRLO", "-40", "250.50", "10020.00"),  # Dec 8 Central
        _tx("t2", "2026-11-18T15:30:00Z", "BUY", "ACME", "20", "500.00", "-10000.00"),
        _tx("t3", "2026-12-01T12:00:00Z", "FEE", None, "0", None, "-25.00", "margin used"),
        _tx("t4", "2026-01-05T14:00:00Z", "BUY", "CRUX", "100", "200.00", "-20000.00"),
    ],
    "acc-rh-2": [],
    "acc-fid-1": [
        _tx("f1", "2026-12-11T00:00:00Z", "SELL", "ACME", "-30", "600.00", "18000.00"),
        _tx("f2", "2026-10-01T00:00:00Z", "DIVIDEND", "FJRD", "0", None, "12.00"),
        _tx(None, "2026-10-02T00:00:00Z", "ADJUSTMENT", None, "0", None, "0.01", "no id row"),
    ],
    "acc-et-1": [_tx("e1", "2026-12-11T00:00:00Z", "SELL", "ACME", "-20", "650.00", "13000.00")],
    "acc-rh-chk": [],
    "acc-espp": [],
}


def _pos(sym, units, price, cost, kind="stock"):
    return {"instrument": {"kind": kind, "id": f"i-{sym}", "symbol": sym, "raw_symbol": sym, "currency": "USD"},
            "units": units, "price": price, "cost_basis": cost, "currency": "USD", "cash_equivalent": False}


POSITIONS = {
    "acc-rh-1": [_pos("CRUX", "100", "230.00", "200.00"), _pos("DUNE", "50", "450.00", "400.00")],
    "acc-rh-2": [_pos("WIDE", "1", "300.00", "280.00")],
    "acc-fid-1": [_pos("SPAXX", "5000", "1.00", "1.00", kind="mutual_fund"), _pos("GLNT", "100", "90.00", "95.00")],
    "acc-et-1": [_pos("BRK.B", "10", "480.00", "490.00")],
    "acc-rh-chk": [],
    "acc-espp": [_pos("DUNE", "12", "450.00", None, kind="equity_award")],
}


def _bal(aid, cash, bp, loan, total, cm="margin"):
    return {"account_id": aid, "cash_or_margin": cm, "net_value": {"amount": total, "currency": "USD"},
            "cash": [{"currency": "USD", "amount": cash}],
            "buying_power": [{"currency": "USD", "amount": bp, "basis": "margin"}] if cm == "margin" else [{"currency": "USD", "amount": bp, "basis": "settled"}],
            "margin": {"loan_balances": [{"currency": "USD", "amount": loan}]} if cm == "margin" else None,
            "data_freshness": {"as_of": "2026-12-29T06:00:00Z"}}


BALANCES = {
    "acc-rh-1": _bal("acc-rh-1", "2500.00", "8000.00", "0", "48000.00"),
    "acc-rh-2": _bal("acc-rh-2", "0.00", "0.00", None, "300.00", cm="cash"),
    "acc-fid-1": _bal("acc-fid-1", "5000.00", "5000.00", None, "14000.00", cm="cash"),
    "acc-et-1": _bal("acc-et-1", "200.00", "200.00", None, "5000.00", cm="cash"),
    "acc-rh-chk": _bal("acc-rh-chk", "0", "0", None, "0", cm="unknown"),
    "acc-espp": _bal("acc-espp", "0", "0", None, "5400.00", cm="unknown"),
}


class FakeSnapTrade:
    def __init__(self):
        self.accounts = copy.deepcopy(ACCOUNTS)
        self.tx_data = copy.deepcopy(TRANSACTIONS)
        self.pos_data = copy.deepcopy(POSITIONS)
        self.bal_data = copy.deepcopy(BALANCES)
        self.calls: list[tuple] = []

    def list_accounts(self):
        self.calls.append(("accounts",))
        return copy.deepcopy(self.accounts)

    def balances(self, account_id):
        self.calls.append(("balances", account_id))
        return copy.deepcopy(self.bal_data[account_id])

    def positions(self, account_id):
        self.calls.append(("positions", account_id))
        return {"results": copy.deepcopy(self.pos_data[account_id]), "data_freshness": {"as_of": "2026-12-29T06:00:00Z"}}

    def transactions(self, account_id, start: date, end: date):
        self.calls.append(("transactions", account_id, start.isoformat(), end.isoformat()))
        rows = []
        for t in self.tx_data[account_id]:
            d = date.fromisoformat(t["date"][:10])
            if start <= d <= end:
                rows.append(copy.deepcopy(t))
        rows.sort(key=lambda t: t["date"], reverse=True)
        return rows
