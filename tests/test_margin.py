"""Margin on small made-up examples."""
from datetime import date
from decimal import Decimal as D

from portfolio import calc, db, margin

RH = "ebf91a5b-0920-4266-9e36-f6cfe8c40946"
END = date(2026, 12, 29)


def world(rows, cash, closes=(), saved=(), splits=()):
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO accounts(id, broker, first_seen, last_seen, raw_json) VALUES ('m', ?, '', '', '')", (RH,))
    for i, (day, typ, symbol, units, amount) in enumerate(rows):
        conn.execute("INSERT INTO transactions(record_key, account_id, date, datetime_utc, type, symbol, instrument_kind, units, price, amount, source, "
                     "first_seen, last_seen, raw_json) VALUES (?, 'm', ?, ?, ?, ?, 'stock', ?, '0', ?, 't', '', '', '')",
                     (str(i), day, day, typ, symbol, str(units), str(amount)))
    for day, amount in [*saved, (END.isoformat(), cash)]:
        conn.execute("INSERT INTO balances_daily(account_id, day, cash, written_at, raw_json) VALUES ('m', ?, ?, '', '')", (day, str(amount)))
    conn.executemany("INSERT INTO prices_daily VALUES (?,?,?,'t')", closes)
    conn.executemany("INSERT INTO splits VALUES (?,?,?)", splits)
    book = calc.build_book(calc.load_fills(conn, END))
    return book, margin.build(conn, book, "m", END)


LOAN_ENDS = [("2026-03-02", "BUY", "A", 200, -20000), ("2026-05-01", "DEPOSIT", None, 0, 20000), ("2026-08-03", "SELL", "A", -200, 22000)]


def test_a_loan_that_ends_before_the_sale_splits_the_gain():
    book, m = world(LOAN_ENDS, 22000, [("A", "2026-05-01", "105")])
    r = margin.results(m, "YTD", END)
    assert r.gain == 1000 and calc.realized(book, "YTD", END).total - r.from_sales == 1000
    assert (r.average, r.most, r.days) == (20000, 20000, 60)      # March 2 through April 30


def test_gain_counts_when_the_loan_ended_not_when_the_shares_were_sold():
    book, m = world(LOAN_ENDS, 22000, [("A", "2026-05-01", "105")])
    r = margin.results(m, "6M", END)
    assert r.gain == 0 and r.from_sales == 1000 and r.days == 0 and r.average == 0


def test_mixed_day_uses_cash_first():
    _, m = world([("2026-09-01", "DEPOSIT", None, 0, 40), ("2026-10-06", "BUY", "A", 5, -50), ("2026-10-06", "BUY", "B", 5, -50),
                  ("2026-10-06", "DIVIDEND", "A", 0, 10), ("2026-10-09", "SELL", "A", -5, 100), ("2026-10-09", "SELL", "B", -5, 40)], 90)
    assert {x.borrowed for x in m.loans} == {D("0.5")} and sorted(x.gain for x in m.loans) == [-5, 25]


def test_open_loan_counts_up_to_the_latest_price_and_a_missing_price_is_reported():
    rows = [("2026-12-01", "BUY", "A", 10, -1000), ("2026-12-01", "BUY", "B", 10, -1000)]
    _, m = world(rows, -2000, [("A", "2026-12-28", "110")])
    r = margin.results(m, "YTD", END)
    assert r.gain == 100 and r.from_sales == 0 and r.no_price == ["B"]


def test_payoff_price_is_adjusted_for_a_later_split():
    _, m = world(LOAN_ENDS[:2], 0, [("A", "2026-05-01", "105")], splits=[("A", "2026-06-01", "2")])
    assert m.loans[0].units == 400 and margin.results(m, "YTD", END).gain == 1000


def test_saved_balances_win_and_a_late_report_is_moved_back_a_day():
    d = date.fromisoformat
    moves = {d("2026-12-01"): D(100), d("2026-12-10"): D(-500), d("2026-12-20"): D(50)}
    # the 10th's report doesn't include that day's -500 yet, so it is really the 9th's balance
    b = margin.daily_balances(moves, {d("2026-12-05"): D(1000), d("2026-12-10"): D(1000)}, d("2026-12-21"))
    assert b[d("2026-12-09")] == 1000 and b[d("2026-12-10")] == 500 and b[d("2026-12-21")] == 550 and b[d("2026-12-01")] == 1000
    b = margin.daily_balances(moves, {d("2026-12-05"): D(900), d("2026-12-12"): D(500)}, d("2026-12-12"))
    assert b[d("2026-12-05")] == 900 and b[d("2026-12-06")] == 1000


def test_no_borrowing_and_no_data():
    book, m = world([("2026-03-02", "DEPOSIT", None, 0, 500), ("2026-03-02", "BUY", "A", 1, -100)], 400)
    r = margin.results(m, "YTD", END)
    assert m.loans == [] and (r.gain, r.average, r.days) == (0, 0, 0)
    assert margin.results(margin.Margin(), "YTD", END) is None
