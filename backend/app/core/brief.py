"""Validation and normalisation for a :class:`app.models.brief.Brief`.

The Brief's flexible parts are JSONB, so the schema cannot enforce their shape.
This module is the single place that does, and both the API and the CLI go
through it, so a Brief that round-trips here is one the pipeline can trust.

Geography is the subtle part. It is three nested levels -- country, regions,
cities -- and each level accepts the literal ``"all"`` meaning "no filter at
this level". ``"all"`` at a level is stored as the single-element list
``["all"]`` so the readers have one shape to test, never a mix of an empty list
and a missing key. A country is validated to an ISO-3166 alpha-2 code because
discovery and ICP scoring both key on it; regions and cities are free text,
lower-cased and de-duplicated, because no free gazetteer covers every
sub-division and rejecting an unknown city would be worse than trusting it.
"""

from __future__ import annotations

from app.core.domain_inference import is_plausible_company_domain
from app.core.normalize import normalize_country_code, registrable_domain
from app.models.brief import FieldStrictness, WantedField

ALL = "all"


class BriefValidationError(ValueError):
    """A Brief's configuration is not usable as written."""


def _norm_list(values: object, *, field: str) -> list[str]:
    """Lower-case, strip and de-duplicate a list of labels, order preserved."""
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise BriefValidationError(f"{field} must be a list")
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip().lower()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _geo_level(values: object, *, field: str) -> list[str]:
    """One geography level: ``["all"]`` or a concrete, normalised list.

    ``"all"`` anywhere in the level collapses the whole level to ``["all"]`` --
    "every city, and also Pune" is just "every city", and storing both would
    make the readers decide which wins.
    """
    normalized = _norm_list(values, field=field)
    if not normalized or ALL in normalized:
        return [ALL]
    return normalized


def validate_geography(geography: object) -> dict:
    """Return a normalised ``{country, regions, cities}`` or raise.

    ``country`` is required and must be a real alpha-2 code: a Brief with no
    country would ask the web for every company on earth, which is never what
    an operator means.
    """
    if not isinstance(geography, dict):
        raise BriefValidationError("geography must be an object")

    country = normalize_country_code(geography.get("country"))
    if not country:
        raise BriefValidationError(
            f"geography.country must be a valid country code, got "
            f"{geography.get('country')!r}"
        )

    return {
        "country": country,
        "regions": _geo_level(geography.get("regions"), field="geography.regions"),
        "cities": _geo_level(geography.get("cities"), field="geography.cities"),
    }


def validate_wanted_fields(wanted_fields: object) -> list[str]:
    """Return the requested fields as validated :class:`WantedField` values."""
    normalized = _norm_list(wanted_fields, field="wanted_fields")
    valid = {f.value for f in WantedField}
    unknown = [f for f in normalized if f not in valid]
    if unknown:
        raise BriefValidationError(
            f"unknown wanted_fields {unknown}; valid: {sorted(valid)}"
        )
    if not normalized:
        raise BriefValidationError("a Brief must want at least one field")
    return normalized


def validate_field_strictness(
    strictness: object, wanted_fields: list[str]
) -> dict[str, str]:
    """Return a ``{field: strictness}`` map, defaulting absent fields to blank.

    Only fields the Brief actually wants may carry a strictness, and the value
    must be a known :class:`FieldStrictness`.
    """
    if strictness is None:
        strictness = {}
    if not isinstance(strictness, dict):
        raise BriefValidationError("field_strictness must be an object")

    valid_modes = {m.value for m in FieldStrictness}
    out: dict[str, str] = {}
    for field, mode in strictness.items():
        key = str(field).strip().lower()
        if key not in wanted_fields:
            raise BriefValidationError(
                f"field_strictness names {key!r}, which is not a wanted field"
            )
        mode_value = str(mode).strip().lower()
        if mode_value not in valid_modes:
            raise BriefValidationError(
                f"strictness for {key!r} must be one of {sorted(valid_modes)}"
            )
        out[key] = mode_value

    # Fill the rest with the default so a reader never has to guess.
    for field in wanted_fields:
        out.setdefault(field, FieldStrictness.KEEP_BLANK.value)
    return out


#: Enough for any hand-made list, small enough that a paste of the wrong file is
#: refused rather than crawled.
MAX_WEBSITES = 500


def validate_websites(values: object) -> list[str]:
    """Company websites the operator already has, as registrable domains.

    Every bad entry is named at once. A list is pasted from somewhere, and
    fixing it one rejected line per attempt is how people give up on it.
    """
    out: list[str] = []
    bad: list[str] = []
    for raw in _norm_list(values, field="company_filters.websites"):
        domain = registrable_domain(raw) if "." in raw and " " not in raw else None
        if not domain or not is_plausible_company_domain(domain):
            bad.append(raw)
        elif domain not in out:
            out.append(domain)
    if bad:
        raise BriefValidationError(
            "these are not company websites: " + ", ".join(b[:60] for b in bad[:10])
            + (f" and {len(bad) - 10} more" if len(bad) > 10 else "")
        )
    if len(out) > MAX_WEBSITES:
        raise BriefValidationError(f"at most {MAX_WEBSITES} websites per brief")
    return out


def validate_company_filters(filters: object) -> dict:
    """Return a normalised company-filter block."""
    if filters is None:
        filters = {}
    if not isinstance(filters, dict):
        raise BriefValidationError("company_filters must be an object")

    size_band = filters.get("size_band")
    if size_band is not None:
        size_band = str(size_band).strip()
        if not size_band:
            size_band = None

    return {
        "websites": validate_websites(filters.get("websites")),
        "keywords": _norm_list(filters.get("keywords"), field="company_filters.keywords"),
        "name_excludes": _norm_list(
            filters.get("name_excludes"), field="company_filters.name_excludes"
        ),
        "size_band": size_band,
    }


def validate_brief_config(
    *,
    geography: object,
    target_roles: object,
    wanted_fields: object,
    field_strictness: object = None,
    company_filters: object = None,
    company_limit: int = 50,
    budget_cap: float = 0,
) -> dict:
    """Validate every flexible field at once; raise on the first problem.

    Returns a dict of the normalised values, ready to assign to a Brief.
    """
    if company_limit <= 0:
        raise BriefValidationError("company_limit must be positive")
    if budget_cap is None or float(budget_cap) < 0:
        raise BriefValidationError("budget_cap must be zero or positive")

    wanted = validate_wanted_fields(wanted_fields)
    return {
        "geography": validate_geography(geography),
        "target_roles": _norm_list(target_roles, field="target_roles"),
        "wanted_fields": wanted,
        "field_strictness": validate_field_strictness(field_strictness, wanted),
        "company_filters": validate_company_filters(company_filters),
        "company_limit": int(company_limit),
        "budget_cap": float(budget_cap),
    }


def level_is_all(level: list[str] | None) -> bool:
    """True when a stored geography level means 'no filter'."""
    return not level or level == [ALL]
