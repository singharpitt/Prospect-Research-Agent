"""The world catalogue, and which searches come next."""

from __future__ import annotations

from collections import Counter

from app.core import world
from app.core.icp import world_profile
from app.core.outreach import is_mobile
from app.core.search import _TAVILY_COUNTRY


def test_the_catalogue_is_complete():
    keys = [i.key for i in world.INDUSTRIES]
    codes = [c.code for c in world.COUNTRIES]
    assert len(set(keys)) == len(keys) and 35 <= len(keys) <= 60
    assert len(set(codes)) == len(codes) and 55 <= len(codes) <= 65
    assert 7 <= len({i.group for i in world.INDUSTRIES}) <= 9
    assert not set(codes) & {"KP", "IR", "SY", "CU", "RU", "BY", "CN"}
    assert all(i.name and i.phrase for i in world.INDUSTRIES)
    for c in world.COUNTRIES:
        assert len(c.code) == 2 and c.code.isupper() and c.calling.isdigit() and c.name
        assert 3 <= len(c.cities) <= 6 and all(c.cities) and len(set(c.cities)) == len(c.cities)
        assert c.endings and all(e.startswith(".") for e in c.endings)
        assert not set(c.endings) & {".co", ".io", ".ai", ".me", ".tv"}


def test_web_endings_and_calling_codes_are_matched_exactly():
    co, gb = world.COUNTRY["CO"], world.COUNTRY["GB"]
    assert world.ending_matches(co, "a.com.co") and not world.ending_matches(co, "a.co")
    assert world.ending_matches(gb, "a.co.uk") and not world.ending_matches(gb, "uk.com")
    assert not world.ending_matches(gb, None)
    assert world.calls_there(gb, [None, "0044 20 7946 0000"])
    assert not world.calls_there(gb, ["020 7946 0000", "+49 30 000000"])


def _done(cells, reachable=0):
    return [(c.industry, c.country, c.city, reachable) for c in cells]


def test_with_no_history_a_day_spreads_out():
    day = world.next_cells([], 22)
    assert len(day) == len(set(day)) == 22 and day == world.next_cells([], 22)
    assert all(c.city == "" for c in day)
    assert len({c.country for c in day}) == 22 and len({c.industry for c in day}) == 22


def test_no_country_or_industry_more_than_twice_unless_little_is_left():
    history = [("furniture", "DE", "", 9)] * 5
    day = world.next_cells(history, 30)
    assert max(Counter(c.country for c in day).values()) <= 2
    assert max(Counter(c.industry for c in day).values()) <= 2
    only_germany = [c.code for c in world.COUNTRIES if c.code != "DE"]
    assert len(world.next_cells([], 10, countries_off=only_germany)) == 10


def test_most_of_the_day_goes_to_what_worked_and_the_rest_to_the_least_searched():
    industries = [i.key for i in world.INDUSTRIES]
    countries = [c.code for c in world.COUNTRIES]
    # Everything searched once in the first 12 countries; one pair did well.
    history = [
        (i, c, "", 10 if (i, c) == ("solar", "NZ") else 0)
        for i in industries for c in countries[:20] if c != "NZ"
    ] + [("solar", "NZ", "", 10)] * 3
    day = world.next_cells(history, 10)
    best, rest = day[:7], day[7:]
    assert sum(c.industry == "solar" for c in best) == 2
    assert sum(c.country == "NZ" for c in best) == 2
    assert all(c.country not in countries[:20] and c.country != "NZ" for c in rest)


def test_cities_come_after_every_country_has_been_searched_whole():
    off_i = [i.key for i in world.INDUSTRIES if i.key != "furniture"]
    off_c = [c.code for c in world.COUNTRIES if c.code not in ("IN", "US")]
    history, seen = [], []
    for _ in range(3):
        cells = world.next_cells(history, 2, industries_off=off_i, countries_off=off_c)
        history += _done(cells)
        seen.append({(c.country, c.city) for c in cells})
    assert seen == [
        {("IN", ""), ("US", "")},
        {("IN", "Delhi"), ("US", "New York")},
        {("IN", "Mumbai"), ("US", "Los Angeles")},
    ]


def test_switched_off_and_finished_cells_are_not_picked():
    day = world.next_cells([], 40, industries_off=["furniture"], countries_off=["IN"])
    assert all(c.industry != "furniture" and c.country != "IN" for c in day)
    assert world.next_cells([], 5, industries_off=[i.key for i in world.INDUSTRIES]) == []
    assert "Delhi, India" in world.query_for(world.Cell("furniture", "IN", "Delhi"))


def test_the_search_service_is_told_every_country():
    assert set(_TAVILY_COUNTRY) == set(world.COUNTRY)
    assert _TAVILY_COUNTRY["CZ"] == "czech republic" and _TAVILY_COUNTRY["KR"] == "south korea"


def test_the_world_profile_allows_every_catalogue_country():
    profile = world_profile()
    assert profile.allowed_countries == list(world.COUNTRY) and profile.require_domain
    assert set(profile.country_weights.values()) == {1.0}


def test_mobiles_are_known_in_any_country():
    # Made-up numbers in each country's mobile and landline ranges.
    for number in ("+919876500000", "+447700900123", "+4915100000000", "+5511900000000",
                   "+2348030000000", "+33600000000", "+971500000000", "+6591230000"):
        assert is_mobile(number), number
    for number in ("+911122000000", "+442079460000", "+493000000000", "+551130000000",
                   "+33100000000", "+12125550100", "9876500000", ""):
        assert not is_mobile(number), number
