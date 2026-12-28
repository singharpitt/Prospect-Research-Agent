"""An optional outbound proxy pool for spreading crawl load.

Purpose and limits, stated plainly: this exists to spread *politely-rate-limited*
crawling of sites that permit it across several egress addresses, so one host's
own rate limit is respected without a single IP carrying all of it. It is NOT
for evading blocks or bans — the crawler still honours robots.txt, per-host
delays and 429/403 the same way with or without a proxy.

It is **off by default** (``http_proxy_enabled=False``), so the default egress
path is unchanged. Enabling it has a security trade-off: the SSRF guard
validates and (per hop) re-validates every URL before the request, but a proxy
re-resolves the hostname itself, so the resolved-IP pin the direct path relies
on no longer holds end to end. Only enable it with proxies you trust and for
public targets.
"""

from __future__ import annotations

import threading


class ProxyPool:
    """A thread-safe round-robin over a fixed list of proxy URLs."""

    def __init__(self, proxies: list[str]) -> None:
        self._proxies = [p.strip() for p in proxies if p and p.strip()]
        self._index = 0
        self._lock = threading.Lock()

    def __bool__(self) -> bool:
        return bool(self._proxies)

    def __len__(self) -> int:
        return len(self._proxies)

    def next(self) -> str | None:
        """The next proxy URL, round-robin, or None when the pool is empty."""
        if not self._proxies:
            return None
        with self._lock:
            proxy = self._proxies[self._index % len(self._proxies)]
            self._index += 1
            return proxy


def pool_from_setting(value: str) -> ProxyPool:
    """Build a pool from a comma-separated setting string."""
    return ProxyPool([p for p in (value or "").split(",")])
