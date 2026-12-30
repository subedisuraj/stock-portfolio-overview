"""Thin, read-only wrapper over the SnapTrade SDK for a Personal key.

Every method returns plain JSON exactly as SnapTrade sent it. Nothing here
logs keys, balances or raw responses.
"""
from __future__ import annotations

import json
import logging
import random
import time
from datetime import date, timedelta
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)

PAGE_LIMIT = 1000
MAX_RETRIES = 6


class SnapTradeSource(Protocol):
    """What the sync needs. Real client and the test fake both provide it."""

    def list_accounts(self) -> list[dict]: ...
    def balances(self, account_id: str) -> dict: ...
    def positions(self, account_id: str) -> dict: ...
    def transactions(self, account_id: str, start: date, end: date) -> list[dict]: ...


def _raw_json(resp) -> Any:
    """The body as SnapTrade sent it, bypassing the SDK's strict schema parsing."""
    http = getattr(resp, "response", None)
    data = getattr(http, "data", None)
    if data:
        return json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
    from portfolio.plain import to_plain  # fallback, should rarely run

    return to_plain(resp.body)


class SnapTradeClient:
    def __init__(self, client_id: str, consumer_key: str, sleep: Callable[[float], None] = time.sleep):
        from snaptrade_client import SnapTrade, SnapTradeAuth

        self._sdk = SnapTrade(auth=SnapTradeAuth.personal_api_key(consumer_key=consumer_key, client_id=client_id))
        self._sleep = sleep

    # -- retry on 429 and transient errors --------------------------------
    def _call(self, what: str, fn: Callable[[], Any]) -> Any:
        from snaptrade_client.exceptions import ApiException

        delay = 2.0
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                return _raw_json(fn())
            except ApiException as e:
                status = getattr(e, "status", None)
                if status == 429 or (status is not None and status >= 500):
                    wait = _retry_after(getattr(e, "headers", None)) or delay
                    wait = min(wait, 120) + random.uniform(0, 1)
                    log.warning("%s: HTTP %s, waiting %.0fs (try %d/%d)", what, status, wait, attempt, MAX_RETRIES)
                    self._sleep(wait)
                    delay = min(delay * 2, 60)
                    continue
                raise
        raise RuntimeError(f"{what}: gave up after {MAX_RETRIES} tries")

    # -- endpoints ----------------------------------------------------------
    def list_accounts(self) -> list[dict]:
        body = self._call("list accounts", lambda: self._sdk.account_information.list_all_user_accounts())
        if isinstance(body, dict):
            return list(body.get("results") or [])
        return list(body or [])

    def balances(self, account_id: str) -> dict:
        return self._call(
            "balances", lambda: self._sdk.account_information.get_account_balances_v2(account_id=account_id)
        )

    def positions(self, account_id: str) -> dict:
        return self._call(
            "positions", lambda: self._sdk.account_information.get_all_account_positions(account_id=account_id)
        )

    def transactions(self, account_id: str, start: date, end: date) -> list[dict]:
        """All transactions in [start, end], walking pages of PAGE_LIMIT."""
        out: list[dict] = []
        offset = 0
        while True:
            body = self._call(
                "transactions",
                lambda: self._sdk.account_information.get_account_transactions(
                    account_id=account_id, start_date=start, end_date=end, offset=offset, limit=PAGE_LIMIT
                ),
            )
            page = list(body.get("data") or []) if isinstance(body, dict) else list(body or [])
            out.extend(page)
            pagination = body.get("pagination") if isinstance(body, dict) else None
            total = pagination.get("total") if isinstance(pagination, dict) else None
            offset += len(page)
            if not page or len(page) < PAGE_LIMIT or (total is not None and offset >= int(total)):
                break
        return out

    def login_url(self) -> str:
        body = self._call("login", lambda: self._sdk.authentication.login_snap_trade_user())
        return body.get("redirectURI") if isinstance(body, dict) else str(body)


def _retry_after(headers) -> float | None:
    if not headers:
        return None
    for key in ("Retry-After", "X-RateLimit-Account-Reset", "X-RateLimit-Reset"):
        value = None
        try:
            value = headers.get(key)
        except AttributeError:
            pass
        if value:
            try:
                return float(value)
            except ValueError:
                return None
    return None


def window_for_resync(today: date, days: int = 30) -> tuple[date, date]:
    return today - timedelta(days=days), today
