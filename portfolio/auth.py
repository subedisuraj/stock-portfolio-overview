"""The password in front of the app. A signed cookie keeps you in while you use it."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

COOKIE = "portfolio"
IDLE_SECONDS = 15 * 60          # locked after this long without use
MIN_LENGTH = 10
FREE_TRIES = 5                  # wrong passwords before waiting starts
LONGEST_WAIT = 15 * 60


class Auth:
    def __init__(self, password: str, key_file: Path, now: Callable[[], float] = time.time):
        self._password = password.encode()
        self._now = now
        # Mixed with the password, so changing the password signs every device out.
        self._key = hmac.new(_secret(key_file), self._password, hashlib.sha256).digest()
        self._lock = threading.Lock()
        self._wrong = 0
        self._wait_until = 0.0

    def try_password(self, given: str) -> tuple[bool, int]:
        """Returns (right, seconds to wait). Nothing is checked while waiting."""
        with self._lock:
            wait = self._wait_until - self._now()
            if wait > 0:
                return False, int(wait) + 1
            if hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(self._password).digest()):
                self._wrong = 0
                return True, 0
            self._wrong += 1
            if self._wrong < FREE_TRIES:
                return False, 0
            wait = min(60 * 2 ** (self._wrong - FREE_TRIES), LONGEST_WAIT)
            self._wait_until = self._now() + wait
            return False, wait

    def token(self) -> str:
        until = str(int(self._now()) + IDLE_SECONDS)
        return f"{until}.{self._sign(until)}"

    def valid(self, token: str | None) -> bool:
        until, _, signature = (token or "").partition(".")
        if not (until.isascii() and until.isdigit() and signature.isascii()):
            return False
        return hmac.compare_digest(signature, self._sign(until)) and int(until) > self._now()

    def _sign(self, until: str) -> str:
        return hmac.new(self._key, until.encode(), hashlib.sha256).hexdigest()


def _secret(path: Path) -> bytes:
    """Random, made once, kept next to the database and never in a backup."""
    try:
        with open(path, "xb") as f:
            f.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    key = path.read_bytes()
    if len(key) != 32:
        raise RuntimeError(f"{path} is damaged. Delete it and start the app again.")
    return key
