"""SSRF protection for outbound fetches.

Threat model
------------
The crawler follows URLs it did not author: job-board API responses, links
found in fetched HTML, redirect targets, and domains asserted by third-party
sources. Any of those can point inward -- at the container's own API, at the
database, at the Docker network, or at a cloud metadata endpoint that hands out
credentials. This module is the single chokepoint that decides whether a URL
may be contacted at all.

Design
------
Validation is **name-and-address based, and pinned**:

1. The URL is parsed and its scheme, port and shape checked.
2. The hostname is resolved to concrete IP addresses.
3. *Every* returned address must be publicly routable. One bad address fails
   the whole request -- a host that resolves to both a public and a private
   address is exactly the DNS-rebinding shape being defended against.
4. The caller connects to a **specific validated IP**, not by re-resolving the
   name. Without pinning there is a window between check and connect in which
   a short-TTL record can flip to 127.0.0.1.

Redirects are not followed automatically anywhere in this codebase; each hop is
re-validated through the same path.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.core.normalize import canonical_url, normalize_hostname

ALLOWED_SCHEMES = frozenset({"http", "https"})
# Only the standard web ports. A URL pointing at :6379 or :5432 has no
# legitimate reason to appear in prospect data, and allowing it would turn the
# crawler into a port scanner for internal services.
ALLOWED_PORTS = frozenset({80, 443})

MAX_HOSTNAME_LENGTH = 253
MAX_URL_LENGTH = 2048

# Networks that are never legitimate crawl targets. `ipaddress`'s own
# properties cover most of this, but several ranges it reports as "global"
# are still dangerous, so they are listed explicitly.
_EXTRA_BLOCKED_V4 = [
    ipaddress.ip_network("169.254.0.0/16"),   # link-local, incl. cloud metadata
    ipaddress.ip_network("100.64.0.0/10"),    # CGNAT — carrier-internal
    ipaddress.ip_network("192.0.0.0/24"),     # IETF protocol assignments
    ipaddress.ip_network("192.0.2.0/24"),     # TEST-NET-1
    ipaddress.ip_network("198.18.0.0/15"),    # benchmarking
    ipaddress.ip_network("198.51.100.0/24"),  # TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),   # TEST-NET-3
    ipaddress.ip_network("240.0.0.0/4"),      # reserved
]
_EXTRA_BLOCKED_V6 = [
    ipaddress.ip_network("fc00::/7"),         # unique local
    ipaddress.ip_network("fe80::/10"),        # link-local
    ipaddress.ip_network("2001:db8::/32"),    # documentation
    ipaddress.ip_network("::/128"),           # unspecified
    # 64:ff9b::/96 is NOT here. It is the NAT64 well-known prefix, and it wraps
    # an IPv4 address in its low 32 bits — so it is judged on that address
    # below, exactly as ::ffff:, 6to4 and Teredo already are. Blocking the
    # prefix outright looked conservative and was not: a DNS64 resolver
    # synthesises these for ordinary IPv4-only hosts, and on this deployment
    # that made 73 of 122 known hosts unreachable — stripe.com, figma.com and
    # the Greenhouse API among them. A NAT64 address wrapping a *private* v4 is
    # still blocked, which is the case the prefix was here to stop.
    ipaddress.ip_network("64:ff9b:1::/48"),   # NAT64 local-use (RFC 8215)
]


#: The NAT64 well-known prefix (RFC 6052). Addresses inside it are translations
#: of an IPv4 address held in the low 32 bits, and are judged on that address.
_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")


class SSRFBlocked(Exception):
    """Raised when a URL must not be contacted. Never retried."""

    def __init__(self, reason: str, url: str = "") -> None:
        self.reason = reason
        self.url = url
        super().__init__(f"{reason}" + (f" [{url}]" if url else ""))


@dataclass(frozen=True)
class ResolvedTarget:
    """A URL that passed validation, with the address to actually connect to."""

    url: str
    scheme: str
    hostname: str
    port: int
    ip: str
    family: int

    @property
    def is_ipv6(self) -> bool:
        return self.family == socket.AF_INET6


def is_blocked_ip(ip: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    """Return a reason string if the address must not be contacted, else None."""
    try:
        addr = ipaddress.ip_address(ip) if isinstance(ip, str) else ip
    except ValueError:
        return "unparseable IP address"

    # An IPv4-mapped IPv6 address (::ffff:127.0.0.1) must be judged on the
    # embedded IPv4 address, or every v4 rule is trivially bypassed.
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return is_blocked_ip(addr.ipv4_mapped)
        if getattr(addr, "sixtofour", None) is not None:
            return is_blocked_ip(addr.sixtofour)
        if getattr(addr, "teredo", None) is not None:
            # Teredo embeds both a server and a client IPv4 address.
            for embedded in addr.teredo:
                if (reason := is_blocked_ip(embedded)) is not None:
                    return reason
        if addr in _NAT64_WELL_KNOWN:
            # RFC 6052: the low 32 bits are the IPv4 address being translated.
            # Judge that, so a NAT64 address for a public host is allowed and
            # one wrapping 127.0.0.1 or 10.0.0.1 is still refused.
            embedded_v4 = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
            return is_blocked_ip(embedded_v4)

    # Ordered most-specific first. `is_private` is the broadest of these and
    # subsumes several others in CPython, so checking it early would report
    # "private address" for 0.0.0.0 and make a block report useless for
    # diagnosis. The set of blocked addresses is identical either way.
    if addr.is_unspecified:
        return "unspecified address"
    if addr.is_loopback:
        return "loopback address"
    if addr.is_link_local:
        return "link-local address"
    if addr.is_multicast:
        return "multicast address"
    if addr.is_reserved:
        return "reserved address"
    if addr.is_private:
        return "private address"

    extra = _EXTRA_BLOCKED_V4 if addr.version == 4 else _EXTRA_BLOCKED_V6
    for network in extra:
        if addr in network:
            return f"blocked network {network}"

    return None


def validate_url_shape(url: str) -> tuple[str, str, int]:
    """Check a URL without resolving DNS.

    Returns ``(canonical_url, hostname, port)``. Raises :class:`SSRFBlocked`
    for anything malformed or out of policy. Kept separate from resolution so
    obviously bad URLs are rejected without an outbound DNS query.
    """
    if not url or not isinstance(url, str):
        raise SSRFBlocked("empty or non-string URL")
    if len(url) > MAX_URL_LENGTH:
        raise SSRFBlocked("URL exceeds maximum length", url[:200])

    # canonical_url already rejects non-HTTP schemes such as javascript:,
    # file: and data:, and strips credentials and fragments.
    canonical = canonical_url(url)
    if not canonical:
        raise SSRFBlocked("URL is malformed or uses a disallowed scheme", url[:200])

    parts = urlsplit(canonical)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFBlocked(f"scheme '{scheme}' is not allowed", canonical)

    hostname = normalize_hostname(parts.hostname or "")
    if not hostname:
        raise SSRFBlocked("URL has no usable hostname", canonical)
    if len(hostname) > MAX_HOSTNAME_LENGTH:
        raise SSRFBlocked("hostname exceeds maximum length", canonical)

    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError:
        raise SSRFBlocked("invalid port", canonical) from None
    if port not in ALLOWED_PORTS:
        raise SSRFBlocked(f"port {port} is not allowed", canonical)

    # An IP literal skips DNS entirely, so check it here.
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if (reason := is_blocked_ip(literal)) is not None:
            raise SSRFBlocked(f"IP literal rejected: {reason}", canonical)

    return canonical, hostname, port


def resolve_safe_addresses(hostname: str, port: int) -> list[tuple[int, str]]:
    """Resolve a hostname and require **every** address to be public.

    Returning early on the first safe address would leave the rebinding hole
    open: a name resolving to both 93.184.216.34 and 127.0.0.1 must be refused
    outright, because which one a later connection picks is not ours to
    control.
    """
    try:
        infos = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SSRFBlocked(f"DNS resolution failed: {exc}", hostname) from exc
    except UnicodeError as exc:
        raise SSRFBlocked(f"hostname could not be encoded: {exc}", hostname) from exc

    if not infos:
        raise SSRFBlocked("hostname resolved to no addresses", hostname)

    addresses: list[tuple[int, str]] = []
    for family, _type, _proto, _canon, sockaddr in infos:
        ip = sockaddr[0]
        if (reason := is_blocked_ip(ip)) is not None:
            raise SSRFBlocked(f"{hostname} resolves to {ip}: {reason}", hostname)
        entry = (family, ip)
        if entry not in addresses:
            addresses.append(entry)

    return addresses


def assert_safe_url(url: str) -> ResolvedTarget:
    """Full validation. The only sanctioned way to turn a URL into a fetch.

    Returns the target to connect to, including a pinned IP address. Callers
    must connect to ``target.ip`` rather than re-resolving ``target.hostname``.
    """
    canonical, hostname, port = validate_url_shape(url)
    addresses = resolve_safe_addresses(hostname, port)
    family, ip = addresses[0]
    return ResolvedTarget(
        url=canonical,
        scheme=urlsplit(canonical).scheme,
        hostname=hostname,
        port=port,
        ip=ip,
        family=family,
    )
