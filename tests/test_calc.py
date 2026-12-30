"""Calculation rules on small made-up histories."""
from datetime import date
from decimal import Decimal as D

from portfolio import calc, db
from portfolio.plain import trade_date
from portfolio.rebuild import rebuild

TODAY = date(2026, 12, 29)
RH = "ebf91a5b-0920-4266-9e36-f6cfe8c40946"
ET = "82377296-f588-4b17-8d16-663adf33c21f"


def make(rows):
    """rows: (account, day, type, symbol, units, amount[, kind])"""
    conn = db.connect(":memory:")
    for aid, broker in (("rh", RH), ("rh2", RH), ("et", ET)):
        conn.execute("INSERT INTO accounts(id, broker, first_seen, last_seen, raw_json) VALUES (?,?,'','','{}')", (aid, broker))
    for i, (aid, day, typ, sym, units, amount, *kind) in enumerate(rows):
        conn.execute(
            """INSERT INTO transactions(record_key, account_id, date, datetime_utc, type, symbol, instrument_kind, units, price,
               amount, source, first_seen, last_seen, raw_json) VALUES (?,?,?,?,?,?,?,?,'0',?,'snaptrade','','','{}')""",
            (f"k{i}", aid, day, f"{day}T15:00:{i:02d}Z", typ, sym, kind[0] if kind else "stock", str(units), str(amount)),
        )
    return conn, rebuild(conn, TODAY)


def test_date_only_records_keep_their_date():
    assert trade_date("2026-09-09T04:00:00Z") == "2026-09-09"   # Fidelity, summer
    assert trade_date("2026-12-28T05:00:00Z") == "2026-12-28"   # Fidelity, winter
    assert trade_date("2026-12-04T05:30:00Z") == "2026-12-03"   # a real late-evening time


def test_ranges_include_the_limit():
    assert calc.range_start("3M", TODAY) == date(2026, 9, 28)
    assert calc.range_start("YTD", TODAY) == date(2026, 1, 1)
    _, book = make([("rh", "2026-01-05", "BUY", "A", 2, -20), ("rh", "2026-09-28", "SELL", "A", -1, 15),
                    ("rh", "2026-09-27", "SELL", "A", -1, 15)])
    assert len(calc.sales_in(book, "3M", TODAY)) == 1


def test_fifo_is_per_account_and_splits_short_from_long():
    _, book = make([
        ("rh", "2025-01-10", "BUY", "A", 10, -100), ("rh", "2026-06-01", "BUY", "A", 10, -200),
        ("rh2", "2025-01-01", "BUY", "A", 10, -10), ("rh", "2026-07-01", "SELL", "A", -15, 450),
    ])
    r = calc.realized(book, "YTD", TODAY)
    assert (r.long, r.short) == (D(200), D(50))
    assert book.lots[("rh", "A")][0].units == 5 and book.lots[("rh2", "A")][0].units == 10


def test_exactly_one_year_is_short_term():
    assert not calc.is_long_term(date(2025, 6, 1), date(2026, 6, 1))
    assert calc.is_long_term(date(2025, 6, 1), date(2026, 6, 2))
    assert not calc.is_long_term(date(2024, 2, 29), date(2025, 3, 1))


def test_unknown_cost_is_never_zero_cost():
    _, book = make([("rh", "2026-02-01", "BUY", "A", 5, -50), ("rh", "2026-03-01", "SELL", "A", -8, 160),
                    ("rh", "2026-03-02", "SELL", "B", -1, 99)])
    r = calc.realized(book, "YTD", TODAY)
    assert r.total == 0 and r.no_cost_sales == 2
    assert all(row.profit is None for row in calc.sold_rows(book, "YTD", TODAY, {}))


def test_loan_rows_and_reinvested_dividends_make_lots():
    _, book = make([("rh", "2026-02-01", "LOAN", "ACME", 2, 800), ("rh", "2026-02-02", "REI", "ACME", 1, -400),
                    ("rh", "2026-03-01", "SELL", "ACME", -3, 1500)])
    assert calc.realized(book, "YTD", TODAY).total == 300


def test_options_crypto_and_cash_funds_are_left_out():
    _, book = make([("rh", "2026-02-01", "SELL", "BTC", -1, 5, "crypto"), ("rh", "2026-02-01", "SELL", "SPAXX", -9, 9, "mutualfund"),
                    ("rh", "2026-02-01", "SELL", "X  26", -1, 5, "option")])
    assert book.trades == []


def test_fills_of_one_day_are_one_trade_and_sold_numbers():
    _, book = make([("rh", "2026-02-01", "BUY", "A", 10, -100), ("rh", "2026-03-01", "SELL", "A", -1, 20),
                    ("rh", "2026-05-01", "SELL", "A", -2, 40), ("rh", "2026-05-01", "SELL", "A", -2, 60)])
    row, = calc.sold_rows(book, "YTD", TODAY, {"A": D(30)})
    assert row.sales == 2 and row.last.units == 4 and row.last.price == 25 and row.profit == 70
    assert row.change_pct() == D("0.2") and row.change_dollars() == -20
    assert row.first.units == 1 and row.change_dollars("first") == -10
    assert [net for _, net in calc.ticker_history(book, "A", "YTD", TODAY)] == [70, 10, 0]


def test_reinvested_dividends_count_as_cost_but_are_not_listed():
    _, book = make([("rh", "2026-02-01", "BUY", "A", 1, -10), ("rh", "2026-03-01", "REI", "A", 1, -4), ("rh", "2026-04-01", "SELL", "A", -2, 20)])
    events = calc.ticker_history(book, "A", "YTD", TODAY)
    assert [t.side for t, _ in events] == ["S", "B"] and events[0][1] == 6


def test_sold_rows_merge_brokers_and_use_the_latest_sale():
    _, book = make([("rh", "2026-02-01", "BUY", "A", 1, -10), ("et", "2026-02-01", "BUY", "A", 1, -10),
                    ("rh", "2026-03-01", "SELL", "A", -1, 20), ("et", "2026-04-01", "SELL", "A", -1, 30)])
    row, = calc.sold_rows(book, "YTD", TODAY, {})
    assert row.last.broker == "E*Trade" and row.profit == 30 and row.change_dollars() is None
    assert calc.sold_rows(book, "YTD", TODAY, {}, "Robinhood")[0].profit == 10


def test_splits_and_renames():
    conn, _ = make([("rh", "2026-02-01", "BUY", "CCIV", 1, -100), ("rh", "2026-05-01", "SELL", "LCID", -4, 200)])
    conn.execute("INSERT INTO splits VALUES ('LCID','2026-03-01','4')")
    book = rebuild(conn, TODAY)
    assert calc.realized(book, "YTD", TODAY).total == 100 and not book.lots


def test_rebuild_twice_gives_the_same_tables():
    conn, _ = make([("rh", "2026-02-01", "BUY", "A", 2, -20), ("rh", "2026-05-01", "SELL", "A", -1, 20)])
    def dump():
        return [tuple(r) for t in ("lots", "lot_sales") for r in conn.execute(f"SELECT * FROM {t}")]
    before = dump()
    rebuild(conn, TODAY)
    assert dump() == before and len(before) == 2
