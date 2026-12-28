"""Security: the SSRF guard that fronts every outbound fetch.

These assert the guard's *own* decisions against hostile-shaped URLs. They do
no network I/O: IP classification and URL-shape validation are pure, and the
one DNS-backed check is driven through a stubbed resolver so the behaviour —
not the resolver — is what is tested.
"""

from __future__ import annotations

import pytest

from app.acquisition import ssrf
from app.acquisition.ssrf import SSRFBlocked, is_blocked_ip, validate_url_shape

pytestmark = pytest.mark.security


class TestBlockedIPs:
    @pytest.mark.parametrize(
        "ip",
        [
            "127.0.0.1",        # loopback
            "0.0.0.0",          # unspecified
            "10.0.0.1",         # private
            "172.16.0.1",       # private
            "192.168.1.1",      # private
            "169.254.169.254",  # link-local (cloud metadata)
            "::1",              # v6 loopback
            "fe80::1",          # v6 link-local
            "::ffff:127.0.0.1",  # v4-mapped loopback
            "not-an-ip",
        ],
    )
    def test_internal_addresses_are_blocked(self, ip):
        assert is_blocked_ip(ip) is not None

    @pytest.mark.parametrize("ip", ["93.184.216.34", "1.1.1.1", "2606:2800:220:1::1"])
    def test_public_addresses_pass(self, ip):
        assert is_blocked_ip(ip) is None


class TestUrlShape:
    @pytest.mark.parametrize(
        "url",
        [
            "file:///etc/passwd",
            "gopher://evil/",
            "ftp://host/x",
            "javascript:alert(1)",
            "http://127.0.0.1/",       # IP literal, internal
            "http://169.254.169.254/", # metadata IP literal
            "",
        ],
    )
    def test_dangerous_urls_are_refused(self, url):
        with pytest.raises(SSRFBlocked):
            validate_url_shape(url)

    def test_ordinary_http_url_is_accepted(self):
        canonical, host, port = validate_url_shape("https://example.com/path")
        assert host == "example.com"
        assert canonical.startswith("https://")


class TestDnsRebindDefence:
    def test_any_internal_address_in_the_set_rejects(self, monkeypatch):
        # A name that resolves to BOTH a public and an internal address must be
        # refused outright — the connection must not get to pick.
        def fake_getaddrinfo(host, port, *a, **k):
            import socket
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
            ]

        monkeypatch.setattr(ssrf.socket, "getaddrinfo", fake_getaddrinfo)
        with pytest.raises(SSRFBlocked):
            ssrf.resolve_safe_addresses("rebind.example", 443)

    def test_all_public_addresses_pass(self, monkeypatch):
        def fake_getaddrinfo(host, port, *a, **k):
            import socket
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            ]

        monkeypatch.setattr(ssrf.socket, "getaddrinfo", fake_getaddrinfo)
        addresses = ssrf.resolve_safe_addresses("ok.example", 443)
        assert addresses == [(ssrf.socket.AF_INET, "93.184.216.34")]
