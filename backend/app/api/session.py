"""Signed session cookies for the single-operator login.

No new dependency and no server-side session store: the cookie carries its own
issue time and an HMAC-SHA256 signature over it, keyed by the instance's
signing key. That is enough for one operator -- the cookie cannot be forged
without the key, and it expires on its own age. It is deliberately not a JWT:
there are no claims to carry beyond "this browser logged in", and a bespoke
two-field token is smaller to reason about and to get right.

The cookie is httpOnly (JavaScript cannot read it, blunting XSS theft) and
SameSite=Lax (not sent on cross-site requests, blunting CSRF). ``Secure`` is
configurable because local development is plain http.
"""

from __future__ import annotations

import hashlib
import hmac
import time

COOKIE_NAME = "pra_session"
_VERSION = "v1"


def _sign(key: str, payload: str) -> str:
    return hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()


def issue_session(key: str, *, issued_at: int | None = None) -> str:
    """Mint a signed session value. ``issued_at`` is injectable for tests."""
    issued = int(issued_at if issued_at is not None else time.time())
    payload = f"{_VERSION}|{issued}"
    return f"{issued}.{_sign(key, payload)}"


def session_is_valid(key: str, value: str | None, *, max_age: int) -> bool:
    """True when ``value`` is a signature we issued and is not past ``max_age``.

    A missing key never validates: with no signing secret, a login system is
    not configured, and treating any cookie as valid would be an auth bypass.
    """
    if not key or not value or "." not in value:
        return False
    issued_str, sig = value.rsplit(".", 1)
    try:
        issued = int(issued_str)
    except ValueError:
        return False

    expected = _sign(key, f"{_VERSION}|{issued}")
    if not hmac.compare_digest(sig, expected):
        return False

    age = int(time.time()) - issued
    return 0 <= age <= max_age
