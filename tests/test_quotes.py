"""Live prices and past closes with a fake market: nothing here goes on the network."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

import httpx
import pytest

from portfolio import closes, db, views
from portfolio.quotes import CALL_GAP, NEW_YORK, LiveQuotes, Quote, Refused, SlowDown, clock_open, last_close
from portfolio.rebuild import rebuild
from portfolio.sync import run_sync
from tests.fake_snaptrade import FakeSnapTrade

TODAY = date(2026, 12, 29)


def ny(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).astimezone(timezone.utc)


class Market:
    def __init__(self):
        self.calls, self.open, self.fail, self.unknown = [], True, None, set()

    def quote(self, symbol):
        self.calls.append(symbol)
        if self.fail:
            raise self.fail
        return None if symbol in self.unknown else Quote(D("10"), self.at)

    def market_open(self):
        return self.open


@pytest.fixture
def live(tmp_path):
    db.connect(tmp_path / "p.db").close()
    m = Market()
    q = LiveQuotes(m, tmp_path / "p.db", lambda conn: ["A", "B", "C"], lambda: q.time)
    q.time = m.at = ny("2026-12-29T11:00")
    q.market = m

    def run(seconds, touch=True):
        end = q.time + timedelta(seconds=seconds)
        while q.time < end:
            if touch:
                q.touch()
            m.at = q.time
            q.time += timedelta(seconds=q.step())
    q.run = run
    return q


def test_market_hours_and_last_close():
    assert clock_open(ny("2026-12-29T09:30")) and not clock_open(ny("2026-12-29T16:00")) and not clock_open(ny("2026-12-26T12:00"))
    assert last_close(ny("2026-12-28T08:00")) == ny("2026-12-25T16:05")      # Monday morning looks back to Friday
    assert last_close(ny("2026-12-29T16:04")) == ny("2026-12-28T16:05")
    assert clock_open(ny("2026-07-01T09:30"))                                 # summer time


def test_open_market_refreshes_all_and_stays_under_the_limit(live):
    live.run(60)
    assert 48 >= len(live.market.calls) >= 9 and set(live.market.calls) == {"A", "B", "C"}
    assert 60 / CALL_GAP < 60 and live.state()["open"] and live.state()["waiting"] == 0


def test_streamed_tickers_are_only_asked_for_once(live):
    live._streaming = True
    live.run(120)
    assert sorted(live.market.calls) == ["A", "B", "C"]


def test_closed_market_asks_once_then_stops(live):
    live.time = ny("2026-12-29T18:00")
    live.run(600)
    assert sorted(live.market.calls) == ["A", "B", "C"] and not live.state()["open"]
    live.time = ny("2026-12-30T18:00")
    live.run(60)
    assert len(live.market.calls) == 6      # one more round after the next close


def test_holiday_counts_as_closed(live):
    live.market.open = False
    live.run(300)
    assert not live.is_open() and len(live.market.calls) == 3


def test_unknown_ticker_is_not_asked_for_again_and_has_no_price(live):
    live.market.unknown = {"B"}
    live.run(120)
    assert live.market.calls.count("B") == 1 and set(live.quotes()) == {"A", "C"}


def test_problems_are_shown_and_slow_the_calls(live):
    live.run(10)
    live.market.fail = SlowDown()
    live.time += timedelta(seconds=20)
    assert live.step() == 60
    live.market.fail = Refused()
    assert live.step() == 300 and "key" in live.error
    live.market.fail = httpx.ConnectError("x")
    assert live.step() == 10 and "not updating" in live.error
    live.market.fail = None
    live.step()
    assert live.error is None


def test_stops_when_the_app_is_closed(live):
    live.touch()
    assert live.in_use()
    live.time += timedelta(seconds=91)
    assert not live.in_use()


def test_prices_survive_a_restart_and_never_go_back_in_time(live):
    live.run(10)
    live.put("A", Quote(D("99"), live.time - timedelta(days=1)))
    assert live.quotes()["A"].price == 10
    live.save()
    again = LiveQuotes(live.market, live.db_path, lambda c: [], lambda: live.time)
    assert again.quotes()["A"].price == 10


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "v.db")
    run_sync(FakeSnapTrade(), c, TODAY, date(2015, 1, 1))
    rebuild(c, TODAY)
    return c


def test_total_holdings_and_sold_follow_live_prices(conn):
    p = next(p for p in views.latest_positions(conn, {}) if p["kind"] == "stock" and p["price"] and p["cost"] is not None)
    up = {p["symbol"]: Quote(p["price"] + 1, ny("2026-12-29T12:00"))}
    held = [x for x in views.latest_positions(conn, {}) if x["symbol"] == p["symbol"] and x["kind"] == "stock"]
    total = lambda q: sum(a["value"] for a in views.accounts(conn, q))  # noqa: E731
    assert total(up) - total({}) == sum((p["price"] + 1 - x["price"]) * x["units"] for x in held)
    old = {p["symbol"]: Quote(D("1"), ny("2026-12-28T12:00"))}         # from before the last sync
    assert total(old) == total({})
    shown = views.overview(conn, "YTD", TODAY, up)
    assert round(sum(a["value"] for a in shown["accounts"]), 2) == round(float(total(up)), 2) == round(sum(shown["history"][-1]["values"].values()), 2)
    sold = views.sold(conn, "YTD", TODAY, None, {"ACME": Quote(D("700"), ny("2026-12-29T12:00")), "BRLO": Quote(D("1"), ny("2026-12-29T12:00"))})
    assert all(r["price_now"] is not None for r in sold["rows"])


def test_a_coin_never_takes_a_stock_price(conn):
    conn.execute("UPDATE positions_daily SET instrument_kind='crypto'")
    q = {p["symbol"]: Quote(D("1"), ny("2026-12-29T12:00")) for p in views.latest_positions(conn, {})}
    assert not any(p["live"] for p in views.latest_positions(conn, q))
    conn.execute("DELETE FROM transactions")
    assert views.live_symbols(conn, TODAY) == []


class Past:
    def __init__(self, stop_after=99):
        self.asked, self.stop_after = [], stop_after

    def daily(self, symbol, start):
        if len(self.asked) >= self.stop_after:
            raise httpx.HTTPStatusError("", request=httpx.Request("GET", "http://x"), response=httpx.Response(429))
        self.asked.append((symbol, start))
        if symbol == "BRLO":
            return None
        return [{"date": "2026-12-28T00:00:00.000Z", "close": 700, "splitFactor": 1.0}, {"date": "2026-12-29T00:00:00.000Z", "close": 350, "splitFactor": 2.0}]


def test_past_prices_resume_after_the_hourly_limit_and_splits_adjust_old_sales(conn):
    conn.execute("UPDATE transactions SET account_id = 'acc-rh-1' WHERE symbol = 'ACME'")      # the sales follow the buy
    price = {"ACME": Quote(D("700"), ny("2026-12-29T12:00"))}
    before = views.sold(conn, "YTD", TODAY, None, price)
    first = closes.update(conn, Past(stop_after=1), TODAY)
    assert first["done"] == 1 and first["left"] and first["stopped"] == "hourly limit reached"
    second = Past()
    r = closes.update(conn, second, TODAY)
    assert r["left"] == 0 and r["unknown"] == ["BRLO"] and len(second.asked) == first["left"]
    assert closes.update(conn, Past(), TODAY)["done"] == 0                     # nothing more today
    tomorrow = Past()
    closes.update(conn, tomorrow, TODAY + timedelta(days=1))
    assert dict(tomorrow.asked)["ACME"] == date(2026, 12, 30)                  # only the days it doesn't have
    after = views.sold(conn, "YTD", TODAY, None, price)
    meta = lambda s: next(x for x in s["rows"] if x["symbol"] == "ACME")["last"]  # noqa: E731
    assert meta(after)["price"] == pytest.approx(meta(before)["price"] / 2, abs=.001)
    assert meta(after)["units"] == meta(before)["units"] * 2 and before["splits_unchecked"] and not after["splits_unchecked"]
