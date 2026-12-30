"""Small helpers: plain JSON, decimal text, Central-time trade dates."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from portfolio.config import TIMEZONE

CENTRAL = ZoneInfo(TIMEZONE)
EASTERN = ZoneInfo("America/New_York")


def to_plain(value):
    """Turn SDK schema objects (frozendict, Decimal, dates) into plain JSON types."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_plain(v) for v in value]
    return str(value)


def canonical_json(value) -> str:
    """Stable text form used both for storage and for change detection."""
    return json.dumps(to_plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def money(value) -> str | None:
    """Decimal text, never float. None stays None."""
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def parse_datetime(text) -> datetime | None:
    if not text:
        return None
    if isinstance(text, datetime):
        dt = text
    else:
        s = str(text).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            try:
                return datetime.combine(date.fromisoformat(s[:10]), datetime.min.time())
            except ValueError:
                return None
    return dt


def trade_date(text) -> str | None:
    """Trade date for the cleaned columns.

    SnapTrade gives UTC timestamps. Robinhood stamps real trade times, so an
    evening trade in Central time is already the next day in UTC; those are
    converted to Central before the date is taken. A timestamp that is exactly
    midnight UTC (Robinhood dividends) or midnight Eastern (Fidelity) is a
    date-only record, and converting it to Central would move it to the
    previous day, so the date is taken in the zone where it is midnight.
    """
    dt = parse_datetime(text)
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.date().isoformat()
    utc = dt.astimezone(timezone.utc)
    if (utc.hour, utc.minute, utc.second) == (0, 0, 0):
        return utc.date().isoformat()
    eastern = utc.astimezone(EASTERN)
    if (eastern.hour, eastern.minute, eastern.second) == (0, 0, 0):
        return eastern.date().isoformat()
    return utc.astimezone(CENTRAL).date().isoformat()


def stable_hash(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(("" if p is None else str(p)).encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_central() -> date:
    return datetime.now(CENTRAL).date()
