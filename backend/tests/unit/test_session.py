"""The signed session cookie: it must accept only what this key signed, and
only while it is young enough.
"""

from __future__ import annotations

import time

from app.api.session import issue_session, session_is_valid

KEY = "a-signing-key"


def test_a_freshly_issued_session_validates():
    value = issue_session(KEY)
    assert session_is_valid(KEY, value, max_age=3600) is True


def test_a_different_key_does_not_validate():
    value = issue_session(KEY)
    assert session_is_valid("other-key", value, max_age=3600) is False


def test_a_tampered_signature_fails():
    value = issue_session(KEY)
    issued, sig = value.rsplit(".", 1)
    forged = f"{issued}.{'0' * len(sig)}"
    assert session_is_valid(KEY, forged, max_age=3600) is False


def test_a_rewritten_issue_time_fails_because_the_signature_covers_it():
    # Keep the real signature but claim a different issue time -- the signature
    # is over the issue time, so the pair no longer matches.
    value = issue_session(KEY)
    issued, sig = value.rsplit(".", 1)
    forged_time = int(issued) + 5000
    assert session_is_valid(KEY, f"{forged_time}.{sig}", max_age=3600) is False


def test_an_expired_session_fails():
    old = issue_session(KEY, issued_at=int(time.time()) - 10_000)
    assert session_is_valid(KEY, old, max_age=3600) is False


def test_empties_never_validate():
    assert session_is_valid("", issue_session(KEY), max_age=3600) is False
    assert session_is_valid(KEY, None, max_age=3600) is False
    assert session_is_valid(KEY, "garbage", max_age=3600) is False
