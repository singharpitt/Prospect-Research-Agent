"""The optional outbound proxy pool."""

from __future__ import annotations

from app.acquisition.proxy import ProxyPool, pool_from_setting


def test_empty_pool_is_falsy_and_yields_none():
    pool = ProxyPool([])
    assert not pool
    assert pool.next() is None
    assert len(pool) == 0


def test_round_robin():
    pool = ProxyPool(["http://a:1", "http://b:2", "http://c:3"])
    assert [pool.next() for _ in range(7)] == [
        "http://a:1", "http://b:2", "http://c:3",
        "http://a:1", "http://b:2", "http://c:3", "http://a:1",
    ]


def test_from_setting_trims_and_drops_blanks():
    pool = pool_from_setting(" http://a:1 , , http://b:2 ,")
    assert len(pool) == 2
    assert pool.next() == "http://a:1"
    assert pool.next() == "http://b:2"
