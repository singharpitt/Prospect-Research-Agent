"""Brief configuration validation -- the gate every Brief passes before storage."""

from __future__ import annotations

import pytest

from app.core.brief import (
    ALL,
    BriefValidationError,
    level_is_all,
    validate_brief_config,
    validate_field_strictness,
    validate_geography,
    validate_wanted_fields,
)


class TestGeography:
    def test_country_is_required_and_validated(self):
        with pytest.raises(BriefValidationError):
            validate_geography({"regions": ["all"]})
        with pytest.raises(BriefValidationError):
            validate_geography({"country": "notacountry"})

    def test_country_is_normalised(self):
        assert validate_geography({"country": "in"})["country"] == "IN"

    def test_missing_levels_default_to_all(self):
        geo = validate_geography({"country": "IN"})
        assert geo["regions"] == [ALL]
        assert geo["cities"] == [ALL]

    def test_all_collapses_a_mixed_level(self):
        geo = validate_geography(
            {"country": "IN", "cities": ["Pune", "all", "Mumbai"]}
        )
        assert geo["cities"] == [ALL]

    def test_concrete_cities_are_normalised_and_deduped(self):
        geo = validate_geography(
            {"country": "IN", "cities": ["Mumbai", "mumbai", " Pune "]}
        )
        assert geo["cities"] == ["mumbai", "pune"]
        assert level_is_all(geo["cities"]) is False


class TestWantedFields:
    def test_unknown_field_is_refused(self):
        with pytest.raises(BriefValidationError):
            validate_wanted_fields(["company_email", "mothers_maiden_name"])

    def test_empty_is_refused(self):
        with pytest.raises(BriefValidationError):
            validate_wanted_fields([])

    def test_valid_fields_pass(self):
        assert validate_wanted_fields(["company_email", "LINKEDIN_URL"]) == [
            "company_email", "linkedin_url"
        ]


class TestStrictness:
    def test_absent_fields_default_to_keep_blank(self):
        out = validate_field_strictness(None, ["company_email", "phone"])
        assert out == {"company_email": "keep_blank", "phone": "keep_blank"}

    def test_a_field_not_wanted_is_refused(self):
        with pytest.raises(BriefValidationError):
            validate_field_strictness({"address": "keep_blank"}, ["company_email"])

    def test_unknown_mode_is_refused(self):
        with pytest.raises(BriefValidationError):
            validate_field_strictness({"company_email": "sometimes"}, ["company_email"])

    def test_explicit_reject_is_kept(self):
        out = validate_field_strictness(
            {"person_email": "reject_if_missing"},
            ["person_email", "phone"],
        )
        assert out["person_email"] == "reject_if_missing"
        assert out["phone"] == "keep_blank"


class TestWholeConfig:
    def test_a_minimal_brief_validates(self):
        cfg = validate_brief_config(
            geography={"country": "IN"},
            target_roles=["Founder", "founder", "Head of Marketing"],
            wanted_fields=["company_email", "linkedin_url"],
        )
        assert cfg["geography"]["country"] == "IN"
        assert cfg["target_roles"] == ["founder", "head of marketing"]
        assert cfg["company_filters"]["size_band"] is None
        assert cfg["company_limit"] == 50
        assert cfg["budget_cap"] == 0.0

    def test_bad_limit_and_budget_are_refused(self):
        with pytest.raises(BriefValidationError):
            validate_brief_config(
                geography={"country": "IN"}, target_roles=[],
                wanted_fields=["phone"], company_limit=0,
            )
        with pytest.raises(BriefValidationError):
            validate_brief_config(
                geography={"country": "IN"}, target_roles=[],
                wanted_fields=["phone"], budget_cap=-5,
            )
