"""SSRF guard tests.

This is the module where a miss is a live vulnerability rather than a data
defect, so the tests are written adversarially: each case is an attack that has
worked against real crawlers.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.acquisition.ssrf import (
    SSRFBlocked,
    assert_safe_url,
    is_blocked_ip,
    resolve_safe_addresses,
    validate_url_shape,
)


class TestBlockedAddresses:
    @pytest.mark.parametrize(
        "ip,expected_reason",
        [
            ("127.0.0.1", "loopback"),
            ("127.1.2.3", "loopback"),
            ("0.0.0.0", "unspecified"),
            ("10.0.0.1", "private"),
            ("172.16.5.4", "private"),
            ("192.168.1.1", "private"),
            # The single most valuable SSRF target in cloud environments.
            ("169.254.169.254", "link-local"),
            ("100.64.0.1", "blocked network"),
            ("224.0.0.1", "multicast"),
            ("240.0.0.1", "reserved"),
            ("::1", "loopback"),
            ("fe80::1", "link-local"),
            ("fc00::1", "private"),
            ("::", "unspecified"),
        ],
    )
    def test_internal_addresses_are_blocked(self, ip, expected_reason):
        reason = is_blocked_ip(ip)
        assert reason is not None, f"{ip} must be blocked"
        assert expected_reason in reason

    @pytest.mark.parametrize(
        "ip",
        [
            "::ffff:127.0.0.1",   # IPv4-mapped loopback
            "::ffff:169.254.169.254",
            "::ffff:10.0.0.1",
        ],
    )
    def test_ipv4_mapped_ipv6_cannot_smuggle_a_private_address(self, ip):
        """Judging the v6 form on its own would bypass every v4 rule."""
        assert is_blocked_ip(ip) is not None

    def test_nat64_range_is_blocked(self):
        """64:ff9b::/96 wraps an arbitrary IPv4 address, including 127.0.0.1."""
        assert is_blocked_ip("64:ff9b::7f00:1") is not None

    @pytest.mark.parametrize("ip", ["93.184.216.34", "8.8.8.8", "2606:2800:220:1:248:1893:25c8:1946"])
    def test_public_addresses_are_allowed(self, ip):
        assert is_blocked_ip(ip) is None

    def test_garbage_is_rejected_not_crashed(self):
        assert is_blocked_ip("not-an-ip") is not None


class TestUrlShape:
    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "file:///etc/passwd",
            "data:text/html,<script>x</script>",
            "gopher://evil.com/",
            "ftp://evil.com/",
            "dict://127.0.0.1:11211/",
        ],
    )
    def test_non_http_schemes_are_rejected(self, url):
        with pytest.raises(SSRFBlocked):
            validate_url_shape(url)

    @pytest.mark.parametrize(
        "url",
        [
            "http://example.com:22/",     # SSH
            "http://example.com:6379/",   # Redis
            "http://example.com:5432/",   # PostgreSQL
            "http://example.com:8080/",   # internal app ports
        ],
    )
    def test_non_web_ports_are_rejected(self, url):
        """Allowing arbitrary ports turns the crawler into a port scanner."""
        with pytest.raises(SSRFBlocked, match="port"):
            validate_url_shape(url)

    @pytest.mark.parametrize("url", ["http://example.com/", "https://example.com:443/x"])
    def test_standard_web_ports_are_accepted(self, url):
        canonical, hostname, port = validate_url_shape(url)
        assert hostname == "example.com"
        assert port in (80, 443)

    @pytest.mark.parametrize(
        "url",
        ["http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/"],
    )
    def test_ip_literals_are_checked_without_dns(self, url):
        with pytest.raises(SSRFBlocked):
            validate_url_shape(url)

    def test_credentials_in_url_are_stripped(self):
        """user:pass@ is a classic parser-confusion vector."""
        canonical, hostname, _ = validate_url_shape("http://user:pw@example.com/x")
        assert hostname == "example.com"
        assert "user" not in canonical and "pw" not in canonical

    def test_overlong_url_is_rejected(self):
        with pytest.raises(SSRFBlocked, match="length"):
            validate_url_shape("https://example.com/" + "a" * 3000)

    @pytest.mark.parametrize("url", ["", None, "   ", "not a url", "http://"])
    def test_malformed_input_is_rejected_cleanly(self, url):
        with pytest.raises(SSRFBlocked):
            validate_url_shape(url)


class TestResolution:
    def _addrinfo(self, *ips):
        import socket as s

        return [
            (
                s.AF_INET6 if ":" in ip else s.AF_INET,
                s.SOCK_STREAM, s.IPPROTO_TCP, "",
                (ip, 443, 0, 0) if ":" in ip else (ip, 443),
            )
            for ip in ips
        ]

    def test_public_resolution_is_allowed(self):
        with patch("socket.getaddrinfo", return_value=self._addrinfo("93.184.216.34")):
            addresses = resolve_safe_addresses("example.com", 443)
        assert addresses == [(2, "93.184.216.34")]

    def test_hostname_resolving_to_loopback_is_blocked(self):
        """The classic bypass: an attacker-controlled name pointing inward."""
        with patch("socket.getaddrinfo", return_value=self._addrinfo("127.0.0.1")):
            with pytest.raises(SSRFBlocked, match="loopback"):
                resolve_safe_addresses("evil.example", 443)

    def test_mixed_public_and_private_resolution_is_refused_entirely(self):
        """A name resolving to both is the DNS-rebinding shape; accepting the
        public address and hoping the connection picks it is not a defence."""
        with patch(
            "socket.getaddrinfo",
            return_value=self._addrinfo("93.184.216.34", "127.0.0.1"),
        ):
            with pytest.raises(SSRFBlocked):
                resolve_safe_addresses("rebind.example", 443)

    def test_metadata_endpoint_via_dns_is_blocked(self):
        with patch("socket.getaddrinfo", return_value=self._addrinfo("169.254.169.254")):
            with pytest.raises(SSRFBlocked, match="link-local"):
                resolve_safe_addresses("metadata.example", 443)

    def test_dns_failure_is_reported_as_blocked_not_crashed(self):
        import socket as s

        with patch("socket.getaddrinfo", side_effect=s.gaierror("NXDOMAIN")):
            with pytest.raises(SSRFBlocked, match="DNS resolution failed"):
                resolve_safe_addresses("nonexistent.example", 443)

    def test_empty_resolution_is_blocked(self):
        with patch("socket.getaddrinfo", return_value=[]):
            with pytest.raises(SSRFBlocked, match="no addresses"):
                resolve_safe_addresses("void.example", 443)


class TestAssertSafeUrl:
    def test_returns_a_pinned_target(self):
        import socket as s

        with patch(
            "socket.getaddrinfo",
            return_value=[(s.AF_INET, s.SOCK_STREAM, s.IPPROTO_TCP, "", ("93.184.216.34", 443))],
        ):
            target = assert_safe_url("https://Example.COM/path?utm_source=x&a=1")

        # The caller must connect to this IP, not re-resolve the name.
        assert target.ip == "93.184.216.34"
        assert target.hostname == "example.com"
        assert target.port == 443
        assert target.scheme == "https"
        # Canonicalisation happens on the way through.
        assert target.url == "https://example.com/path?a=1"

    def test_blocked_url_raises_before_any_connection_is_attempted(self):
        with pytest.raises(SSRFBlocked):
            assert_safe_url("http://169.254.169.254/latest/meta-data/")
