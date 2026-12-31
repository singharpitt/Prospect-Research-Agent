"""A number is read under the company's own country, or not at all."""

from app.extraction.contact import _match_numbers_in, parse_phone


def test_a_known_country_is_not_second_guessed():
    # Valid in Italy and in France, and neither is a phone number here.
    assert _match_numbers_in("GST Registration Date 01-07-2017", ["IN"], "t") == []
    assert _match_numbers_in("GST Registration Date 01-07-2017", [], "t") == []
    assert parse_phone("07 53 98 32 66", hint_regions=["IN"]) is None
    assert parse_phone("98391 12233", hint_regions=["IN"]).e164 == "+919839112233"
    assert parse_phone("+33 1 42 68 53 00", hint_regions=["IN"]).country_code == "FR"
