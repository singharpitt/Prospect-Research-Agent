"""Owners named in prose, and page words that are not people."""

import pytest

from app.extraction.people import (
    extract_people, extract_people_with_stats, looks_like_person_name, name_in_title,
)


def _names(text, company="Ganga Castings"):
    people = extract_people(f"<body><p>{text}</p></body>", organization_name=company)
    return [(p.full_name, p.title) for p in people]


@pytest.mark.parametrize(("text", "name", "title"), [
    ("Our company was founded in 1984 by Shri Ram Prasad Gupta. It makes castings.",
     "Ram Prasad Gupta", "Founder"),
    ("Ganga Castings was established by Mr. Anil Kumar in Naini.", "Anil Kumar", "Founder"),
    ("Mr. Anil Kumar is the founder of our firm.", "Anil Kumar", "founder"),
    ("Contact us. Proprietor: Anil Kumar", "Anil Kumar", "Proprietor"),
])
def test_a_founder_named_in_a_sentence_is_found(text, name, title):
    assert (name, title) in _names(text)


@pytest.mark.parametrize("text", [
    "Our company was founded by Late Ram Prasad Gupta.",
    "Bluestar Pumps was founded by Anil Kumar. Bluestar sells pumps.",
    "Our company was founded by Two Friends From Naini Industrial Area Ltd.",
])
def test_the_dead_other_companies_and_non_names_are_not(text):
    assert not [n for n, _ in _names(text) if "Gupta" in n or "Kumar" in n or "Ltd" in n]


@pytest.mark.parametrize("text", [
    "Agent Service", "Facebook Messenger", "CMONoname Security", "Registered Address",
    "I'm Jane", "I’m Jane", "Hi. I’m Jane", "Online Retail Brand", "Legal Notice", "VAT ID No", "FounderShaped By", "Culture Lead",
])
def test_page_words_are_not_people(text):
    assert not looks_like_person_name(text)


@pytest.mark.parametrize("text", [
    "Nina MacTester", "Omar McTester", "Nina Price", "Sarah Baker", "Mohd Tarun Testwala",
    "Mr. Tarun Kumar Testwala", "Tom Mason", "Ayesha DeSilva",
])
def test_real_names_still_pass(text):
    assert looks_like_person_name(text)


@pytest.mark.parametrize("title,expected", [
    ("Asha Verma (Owner)", ("Asha Verma", "Owner")),
    ("ASHA VERMA (CEO)", ("Asha Verma", "CEO")),
    ("Managing Director (Sales)", None),
    ("Owner", None),
    ("Asha Verma (Bhadohi)", None),
])
def test_a_title_can_hold_the_name(title, expected):
    assert name_in_title(title) == expected


def test_the_heading_above_a_name_is_not_the_person():
    html = "<div><h4>Get Directions</h4><p>Asha Verma (Owner)</p></div>"
    people, _ = extract_people_with_stats(
        html, source_url="https://ganga.example/contact", organization_name="Ganga Castings")
    assert [(p.full_name, p.title) for p in people] == [("Asha Verma", "Owner")]


@pytest.mark.parametrize("text,expected", [
    ("Hi, I'm Jane Sampleton and I started our candle shop at my kitchen table.",
     ["Jane Sampleton"]),
    ("My name is Jane Sampleton, owner of Ganga Castings.", ["Jane Sampleton"]),
    ("Jane Sampleton, founder of Ganga Castings, still pours every one.",
     ["Jane Sampleton"]),
    # A customer, and somebody else's founder.
    ("I'm Jane Sampleton and I love our new candle.", []),
    ("Jane Sampleton, founder of Bluestar Pumps, spoke in May.", []),
])
def test_a_shop_owner_speaking_for_themselves(text, expected):
    assert [name for name, _title in _names(text)] == expected
