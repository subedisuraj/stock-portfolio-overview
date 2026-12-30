"""The password: what stays closed without it, waiting after wrong tries, and locking when unused."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from portfolio import auth, db, server
from portfolio.config import Settings

APP = {"X-Portfolio": "1"}
HOST = "pc.example.ts.net"
GOOD = "correct horse"


def make(tmp_path, password=GOOD, base=f"https://{HOST}:8787"):
    db.connect(tmp_path / "p.db").close()
    s = Settings("", "", tmp_path / "p.db", tmp_path / "b", date(2015, 1, 1), tmp_path, app_password=password, phone_host=HOST)
    return TestClient(server.create_app(s, lambda: date(2026, 12, 29), lambda: None), base_url=base)


@pytest.fixture
def phone(tmp_path):
    return make(tmp_path)


def login(client, password=GOOD):
    return client.post("/api/login", json={"password": password}, headers=APP)


def test_every_address_but_the_sign_in_page_is_closed(phone):
    for r in phone.app.routes:
        path = r.path.replace("{account_id}", "x").replace("{symbol}", "x").replace("{rest:path}", "x")
        if path in server.OPEN_PATHS or path == "/assets":
            continue
        for method in getattr(r, "methods", {"GET"}):
            assert phone.request(method, path, headers=APP).status_code == 401, (method, path)
    for odd in ("//api/overview", "/API/overview", "/api/login/", "/api/login/../overview", "/assets", "/%61pi/overview"):
        assert phone.get(odd, follow_redirects=False).status_code == 401, odd


def test_signing_in_opens_it_and_the_cookie_is_locked_down(phone):
    assert login(phone, "wrong").status_code == 403 and phone.get("/api/holdings").status_code == 401
    r = login(phone)
    cookie = r.headers["set-cookie"].lower()
    assert r.status_code == 200 and all(x in cookie for x in ("httponly", "secure", "samesite=strict", "max-age=900"))
    assert phone.get("/api/holdings").status_code == 200 and GOOD not in cookie
    assert phone.post("/api/logout", headers=APP).status_code == 200
    assert phone.get("/api/holdings").status_code == 401


def test_other_sites_cannot_sign_in_and_the_internet_is_refused(phone):
    assert phone.post("/api/login", json={"password": GOOD}).status_code == 403
    login(phone)
    assert phone.get("/api/holdings", headers={"Tailscale-Funnel-Request": "?1"}).status_code == 403
    assert phone.get("/", headers={"Tailscale-Funnel-Request": "?1"}).status_code == 403
    assert phone.get("/api/holdings", headers={"Host": "other.example"}).status_code == 400


def test_without_a_password_only_this_pc_gets_in(tmp_path):
    assert make(tmp_path, "").get("/api/holdings").status_code == 400
    assert make(tmp_path, "", "http://127.0.0.1:8787").get("/api/holdings").status_code == 200


def test_locks_after_15_unused_minutes_and_stays_open_while_used(tmp_path):
    now = [1000.0]
    a = auth.Auth(GOOD, tmp_path / "k", lambda: now[0])
    t = a.token()
    now[0] += 899
    assert a.valid(t)
    renewed = a.token()
    now[0] += 2
    assert not a.valid(t) and a.valid(renewed)


def test_forged_and_old_password_cookies_fail(tmp_path):
    a = auth.Auth(GOOD, tmp_path / "k")
    until, sig = a.token().split(".")
    for bad in (None, "", ".", until, f"{int(until) + 999}.{sig}", f"{until}.", f"{until}.é", f"²{until}.{sig}"):
        assert not a.valid(bad), bad
    assert auth.Auth(GOOD, tmp_path / "k").valid(f"{until}.{sig}")            # survives a restart
    assert not auth.Auth("another password", tmp_path / "k").valid(f"{until}.{sig}")


def test_wrong_tries_make_you_wait_even_with_the_right_password(tmp_path):
    now = [0.0]
    a = auth.Auth(GOOD, tmp_path / "k", lambda: now[0])
    assert [a.try_password("no") for _ in range(5)] == [(False, 0)] * 4 + [(False, 60)]
    assert a.try_password(GOOD)[0] is False
    now[0] = 61
    assert a.try_password("no") == (False, 120)
    now[0] = 182
    assert a.try_password(GOOD) == (True, 0) and a.try_password("no") == (False, 0)


def test_the_screen_says_how_long_to_wait(phone):
    codes = [login(phone, "no").status_code for _ in range(5)]
    assert codes == [403] * 4 + [429] and "Wait 1 min" in login(phone).json()["detail"]
