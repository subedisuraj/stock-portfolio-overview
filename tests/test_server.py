"""The web API on made-up data: what screens get, what changes are allowed, and who may ask."""
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from portfolio import db, views
from portfolio.config import Settings
from portfolio.rebuild import rebuild
from portfolio.server import create_app
from portfolio.sync import run_sync
from tests.fake_snaptrade import FakeSnapTrade

TODAY = date(2026, 12, 29)
APP = {"X-Portfolio": "1"}


@pytest.fixture
def app(tmp_path):
    path = tmp_path / "p.db"
    conn = db.connect(path)
    run_sync(FakeSnapTrade(), conn, TODAY, date(2015, 1, 1))
    rebuild(conn, TODAY)
    conn.close()
    settings = Settings("", "", path, tmp_path / "b", date(2015, 1, 1), tmp_path)
    ran = threading.Event()
    client = TestClient(create_app(settings, lambda: TODAY, ran.set), base_url="http://127.0.0.1:8787")
    client.path, client.ran = path, ran
    return client


def test_every_screen_answers_for_every_range_and_broker(app):
    for r in ("3M", "6M", "YTD", "1Y", "2Y", "5Y"):
        assert app.get("/api/overview", params={"range": r}).status_code == 200
        for b in ("All", "Robinhood", "Fidelity", "E*Trade"):
            assert app.get("/api/sold", params={"range": r, "broker": b}).status_code == 200
            assert app.get("/api/sold/WMT", params={"range": r, "broker": b, "earlier": 1}).status_code == 200
    assert app.get("/api/holdings", params={"broker": "Fidelity"}).status_code == 200
    assert app.get("/api/overview", params={"range": "9Y"}).status_code == 422
    assert app.get("/api/nope").status_code == 404


def test_other_sites_are_refused(app):
    assert app.get("/api/overview", headers={"Host": "evil.example"}).status_code == 400
    assert app.post("/api/sync").status_code == 403
    assert app.put("/api/accounts/acc-rh-1", json={"on": False}).status_code == 403
    assert not app.ran.is_set()


def test_switching_an_account_off_is_remembered(app):
    assert app.put("/api/accounts/acc-rh-1", json={"on": False}, headers=APP).status_code == 200
    state = {a["id"]: a["on"] for a in app.get("/api/overview").json()["accounts"]}
    assert state["acc-rh-1"] is False and state["acc-fid-1"] is True
    assert app.put("/api/accounts/nope", json={"on": False}, headers=APP).status_code == 404


def test_settings_are_checked_and_saved(app):
    good = {"drop_limit_pct": "25", "weight_yellow_pct": "4", "weight_red_pct": "8",
            "rate_tiers": [{"up_to": "50000", "rate": "5.25"}, {"up_to": "100000", "rate": "5"}]}
    assert app.put("/api/settings", json=good, headers=APP).status_code == 200
    s = app.get("/api/settings").json()
    assert (s["drop_limit_pct"], s["weight_red_pct"], s["rate_tiers"][0]["rate"]) == (25, 8, 5.25)
    assert app.get("/api/holdings").json()["yellow"] == 4
    for bad in ({"weight_red_pct": "3"}, {"drop_limit_pct": "abc"}, {"rate_tiers": good["rate_tiers"][::-1]}, {"rate_tiers": []}):
        assert app.put("/api/settings", json=good | bad, headers=APP).status_code == 422
    assert app.get("/api/settings").json()["weight_red_pct"] == 8


def test_sync_now_runs_once_and_not_on_top_of_another(app):
    conn = db.connect(app.path)
    conn.execute("INSERT INTO sync_runs(started_at, day, trigger) VALUES (?, '2026-12-29', 'scheduled')",
                 (datetime.now(timezone.utc).isoformat(),))
    conn.commit()
    assert app.post("/api/sync", headers=APP).json() == {"started": False}
    conn.execute("UPDATE sync_runs SET finished_at=started_at, ok=1")
    conn.commit()
    assert app.post("/api/sync", headers=APP).json() == {"started": True}
    assert app.ran.wait(5)


def test_warnings_for_failed_and_old_syncs(app):
    conn = db.connect(app.path)
    now = datetime.now(timezone.utc)
    assert views.status(conn, now)["warning"] is None
    assert "over a day" in views.status(conn, now + timedelta(days=2))["warning"]
    conn.execute("INSERT INTO sync_runs(started_at, finished_at, day, trigger, ok) VALUES ('x', ?, '2026-12-30', 'manual', 0)", (now.isoformat(),))
    s = views.status(conn, now)
    assert "did not finish" in s["warning"] and s["as_of"]      # still shows the last good time


def test_holdings_sold_since_yesterday_disappear(app):
    conn = db.connect(app.path)
    src = FakeSnapTrade()
    src.pos_data["acc-et-1"] = []
    run_sync(src, conn, date(2026, 12, 30), date(2015, 1, 1))
    assert not [p for p in views.latest_positions(conn) if p["account_id"] == "acc-et-1"]
    src.positions = lambda aid: 1 / 0            # next day the download fails: keep showing the last good day
    run_sync(src, conn, date(2026, 12, 31), date(2015, 1, 1))
    assert [p for p in views.latest_positions(conn) if p["account_id"] == "acc-rh-1"]


@pytest.mark.parametrize("lots, held, want", [
    ([("2026-11-16", 10)], 10, "323 days"),
    ([("2026-11-16", 10), ("2026-11-20", 5)], 15, "323+ days"),
    ([("2025-12-28", 10)], 10, "Long-term"),
    ([("2025-12-29", 10)], 10, "1 day"),
    ([("2025-01-01", 5), ("2026-11-16", 5)], 10, "Some long-term"),
    ([("2025-01-01", 1), ("2026-11-16", 999)], 1000, "323 days"),   # a sliver doesn't change the label
    ([], 11, "Long-term"),                                          # bought before the history starts
    ([("2026-11-16", 225)], D("225.8"), "323+ days"),              # a reinvested dividend with no record yet
])
def test_days_until_long_term(lots, held, want):
    assert views.term_label([(date.fromisoformat(d), D(u)) for d, u in lots], D(held), TODAY, "stock") == want


def test_built_page_is_served_with_safe_headers(app):
    if not (Path(__file__).parents[1] / "web" / "dist" / "index.html").exists():
        pytest.skip("web app not built")
    r = app.get("/")
    assert r.status_code == 200 and "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_alerts_and_the_drop_limit(app):
    a = app.get("/api/alerts").json()
    assert a["limit"] == 20 and a["claude"] is False and a["phone"] is False
    assert app.put("/api/alerts/limit", json={"pct": 30}).status_code == 403
    assert app.put("/api/alerts/limit", json={"pct": 0}, headers=APP).status_code == 422
    assert app.put("/api/alerts/limit", json={"pct": 30}, headers=APP).status_code == 200
    assert app.get("/api/alerts").json()["limit"] == 30


def test_a_csv_file_is_shown_first_and_saved_second(app):
    count = lambda: db.connect(app.path).execute("SELECT count(*) FROM transactions WHERE source='csv'").fetchone()[0]  # noqa: E731
    conn = db.connect(app.path)
    conn.execute("UPDATE transactions SET date='2026-12-01', datetime_utc='2026-12-01' WHERE account_id='acc-et-1'")
    conn.commit()
    text = "TransactionDate,TransactionType,SecurityType,Symbol,Quantity,Amount,Price,Commission,Description\n01/02/24,Bought,EQ,KO,3,-75,25,0,x\n"
    url = "/api/import?account=acc-et-1"
    assert app.post(url, content=text).status_code == 403
    assert app.post(url, content=text, headers=APP).json()["new"] == 1 and count() == 0
    assert app.post(url + "&save=true", content=text, headers=APP).json()["saved"] is True and count() == 1
    assert app.post(url, content=text, headers=APP).json()["on_file"] == 1
    assert app.post(url, content="hello", headers=APP).status_code == 422
    r = app.get("/api/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and "KO" in r.text
