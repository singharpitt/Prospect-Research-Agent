"""Website problems: only what the page's own code proves."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.acquisition.http import FetchError
from app.core import site_check
from app.core.outreach import place_finding

GOOD = ('<html><head><meta name="viewport" content="x"><meta name="description" content="Candles">'
        '</head><body><p>© 2019 - 2027 Acme</p>{}</body></html>')


def _kinds(html):
    return [f.kind for f in site_check.inspect(html, "https://acme.example/", 2027)]


def test_a_sound_page_has_no_problem():
    assert _kinds(GOOD.format('<img alt="A candle">' * 8)) == []


@pytest.mark.parametrize(("html", "kind"), [
    (GOOD.replace("2027", "2024"), "old_year"),
    (GOOD.replace('name="viewport"', 'name="x"'), "phone_layout"),
    (GOOD.replace("Candles", " "), "no_description"),
    (GOOD.format('<img alt=""><img>' * 4), "image_text"),
    (GOOD.format("Write to info@yourstore.com"), "sample_text"),
])
def test_each_problem_is_named_alone(html, kind):
    assert _kinds(html) == [kind]


def test_last_year_and_text_inside_scripts_are_not_problems():
    assert _kinds(GOOD.replace("2027", "2026")) == []
    assert _kinds(GOOD.format("<script>'info@yourstore.com lorem ipsum'</script>")) == []


def _site(statuses, asked):
    body = GOOD.format("".join(f'<a href="{p}">x</a>' for p in statuses)
                       + '<a href="/cart">c</a><a href="https://other.example/x">o</a><a href="/">h</a>')

    def get(_session, url, max_age):
        asked.append(url)
        path = url.removeprefix("https://acme.example")
        status = 200 if path == "/" else statuses[path]
        if status == 403:
            raise FetchError("refused", status=403)
        return SimpleNamespace(ok=status == 200, status_code=status, text=body,
                               final_url="https://acme.example/")
    return get


def test_a_live_check_reports_missing_pages_only():
    asked = []
    found = site_check.live(None, SimpleNamespace(primary_domain="acme.example"), 2027,
                            get=_site({"/a": 200, "/gone": 404}, asked))
    assert [(f.kind, f.url) for f in found] == [("broken_link", "https://acme.example/gone")]
    assert len(asked) == 3, "no basket, no other site, no second home page"


def test_a_live_check_stops_when_the_site_refuses_and_is_bounded():
    asked = []
    org = SimpleNamespace(primary_domain="acme.example")
    assert site_check.live(None, org, 2027, get=_site({"/a": 403, "/gone": 404}, asked)) == []
    assert len(asked) == 2
    asked.clear()
    site_check.live(None, org, 2027, get=_site({f"/p{i}": 200 for i in range(30)}, asked))
    assert len(asked) == 1 + site_check.MAX_LINKS


def test_a_problem_is_placed_once():
    assert place_finding("Hello\n\n{finding}\n\nBye", "It is broken.") == "Hello\n\nIt is broken.\n\nBye"
    assert place_finding("Hello\n\nBye", "It is broken.") == "Hello\n\nIt is broken.\n\nBye"
    assert place_finding("Hello\n\nBye", None) == "Hello\n\nBye"
