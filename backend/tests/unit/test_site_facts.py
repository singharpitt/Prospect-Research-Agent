"""Names read from a company's own pages. Every name here is invented."""

from __future__ import annotations

import pytest

from app.core.site_facts import limited_name, mentions, owner_first_name, site_name


@pytest.mark.parametrize(("head", "domain", "name"), [
    ("<meta property='og:site_name' content='Soap Yard'>", "soapyard.co.uk", "Soap Yard"),
    ("<title>Handmade soap | Soap Yard</title>", "soapyard.co.uk", "Soap Yard"),
    ("<title>Soap Yard - Natural soap</title>", "soapyard.co.uk", "Soap Yard"),
    ("<meta property='og:site_name' content='My Store'>", "soapyard.co.uk", None),
    ("<title>Home</title>", "soapyard.co.uk", None),
])
def test_site_name(head, domain, name):
    assert site_name(f"<html><head>{head}</head><body></body></html>", domain) == name


def test_only_its_own_limited_company_counts():
    names = ["Soap Yard", "soapyard"]
    assert limited_name("© 2027 Soap Yard Ltd. All rights", names) == "Soap Yard Ltd"
    assert limited_name("Contact Soap Yard Private Limited", names) == "Soap Yard Private Limited"
    assert limited_name("Website by Pixel Barn Ltd", names) is None
    assert limited_name("Limited edition. Sale Limited", names) is None


@pytest.mark.parametrize(("text", "name"), [
    ("Hi, I'm Jane, founder of Soap Yard", "Jane"),
    ("My name is Jane and I am the owner", "Jane"),
    ("Soap Yard was founded by Jane in 2019", "Jane"),
    ("I'm Jane. I love soap", None),
    ("I'm The founder", None),
    ("founded by friends", None),
    ("I'm so proud, founder says", None),
])
def test_owner_first_name(text, name):
    assert owner_first_name(text) == name


def test_places_are_whole_words():
    assert mentions("Made in Leeds", ["leeds"]) and mentions("anything", [])
    assert not mentions("Duke of Kent", ["UK"])
