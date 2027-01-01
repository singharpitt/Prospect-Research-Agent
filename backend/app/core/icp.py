"""ICP scoring: deciding which organizations are worth spending budget on.

Scoring is **configuration, not code** (EDR-005). A profile is a data
structure; changing what the platform targets is a config change, not a
deploy. The bundled default reflects the locked scope -- global, weighted
toward the countries whose public data is actually scrapeable.

Two mechanisms, kept separate on purpose:

*Gates* are pass/fail. An organization failing a gate scores zero and is
rejected outright, regardless of how attractive it looks otherwise. The
domain-resolvable gate is the important one: an organization with no verified
domain cannot become a prospect, so spending crawl budget enriching it is
waste.

*Weights* are graded. They rank the survivors so the scheduler works the best
prospects first rather than whatever arrived first.

Every score carries its reasons. A number with no explanation cannot be tuned,
and an operator asking "why is this a 40?" deserves an answer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.core.world import COUNTRIES
from app.logging_setup import get_logger

log = get_logger(__name__)


#: The domain gate's verdict when a profile accepts companies without a website.
NOT_REQUIRED = "no website, and this scoring does not need one"


@dataclass
class ICPProfile:
    """One target definition. Several may be active at once."""

    key: str
    name: str

    # --- Gates (pass/fail) ---
    #: Empty means "any country". Otherwise an allowlist of ISO-3166 alpha-2.
    allowed_countries: list[str] = field(default_factory=list)
    #: Organizations without a resolvable domain cannot become prospects.
    require_domain: bool = True
    #: Optional hard ceiling. **None by default, and that is deliberate.**
    #: Company size selects a *buyer strategy* — who to look for and how many —
    #: not whether the organization is in scope at all. An earlier version
    #: implemented size as a rejection gate and eliminated 12 of 13 real
    #: companies before buyer discovery could run, which is the exact opposite
    #: of what a prospect platform should do. Set this only if an operator
    #: genuinely wants large organizations excluded outright.
    max_employee_count: int | None = None
    #: Only consulted when `max_employee_count` is set and headcount is unknown.
    max_open_roles_proxy: int | None = None
    #: Name patterns that disqualify outright, e.g. recruitment agencies whose
    #: job boards would otherwise flood an ATS-driven pipeline.
    excluded_name_patterns: list[str] = field(default_factory=list)
    excluded_domains: list[str] = field(default_factory=list)

    # --- Weights (0-100 total) ---
    country_weights: dict[str, float] = field(default_factory=dict)
    weight_country: float = 25.0
    weight_size: float = 20.0
    weight_hiring_signal: float = 25.0
    weight_function_fit: float = 20.0
    weight_completeness: float = 10.0

    #: Preferred size bands, expressed in open roles because that is what an
    #: ATS actually gives us. Employee count is used instead when known.
    #: A preference expressed through scoring, not a boundary. Organizations
    #: outside the band still qualify; they simply rank lower.
    ideal_open_roles: tuple[int, int] = (2, 30)
    ideal_employee_range: tuple[int, int] = (10, 500)

    #: Hiring departments that indicate the buyer functions we care about.
    target_functions: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


# Recruitment and outsourcing firms post enormous volumes of jobs on behalf of
# other companies. Left in, they would dominate an ATS-driven pipeline while
# being the least useful prospects in it.
DEFAULT_EXCLUDED_NAME_PATTERNS = [
    r"\brecruit(ing|ment|ers?)\b",
    r"\bstaffing\b",
    r"\btalent\s+(solutions|partners|acquisition)\b",
    r"\bhead\s?hunt(ing|ers?)\b",
    r"\bemployment\s+agency\b",
    r"\btemp(orary)?\s+agency\b",
    r"\boutsourc(ing|ed)\b",
    r"\bmanpower\b",
    r"\bplacement\s+services\b",
]


DEFAULT_PROFILE = ICPProfile(
    key="global_default",
    name="Global (scraping-capacity weighted)",
    # Countries chosen by whether their public data is genuinely obtainable
    # for free, not by sales territory.
    allowed_countries=[
        "US", "GB", "FR", "AU", "CH", "CA", "IE", "DE", "NL",
        "SE", "NO", "DK", "FI", "BE", "AT", "NZ", "SG", "ES", "IT",
    ],
    country_weights={
        # Tier 1: rich free registries *and* free officer/director data.
        "GB": 1.00, "US": 1.00, "FR": 0.95, "AU": 0.90, "CH": 0.90, "CA": 0.85,
        # Tier 2: reachable, thinner public identity data.
        "IE": 0.80, "NL": 0.75, "DE": 0.70, "SE": 0.70, "DK": 0.70,
        "NO": 0.70, "FI": 0.70, "BE": 0.65, "AT": 0.65, "NZ": 0.65,
        "SG": 0.65, "ES": 0.60, "IT": 0.60,
    },
    require_domain=True,
    # No size ceiling: every band is in scope, with a different buyer strategy.
    max_employee_count=None,
    excluded_name_patterns=DEFAULT_EXCLUDED_NAME_PATTERNS,
    target_functions=[
        "sales", "marketing", "revenue", "growth", "business development",
        "operations", "finance", "engineering", "product", "people", "it",
    ],
)


#: Small makers and traders on a list the operator imported. They post no jobs
#: and often have no website, so neither may count against them: what separates
#: them is how much is known. Stored on the first import, and the
#: operator's to edit from then on.
LOCAL_PROFILE = "local_factories"


def ensure_local_profile(session, country: str) -> ICPProfile:
    """The operator's local-factory scoring, created the first time it is needed."""
    from sqlalchemy import select

    from app.models.icp import IcpProfileRow

    if session.scalar(select(IcpProfileRow.id).where(IcpProfileRow.key == LOCAL_PROFILE)) is None:
        profile = local_profile(country)
        session.add(IcpProfileRow(
            key=profile.key, name=profile.name, definition=profile.as_dict(), is_default=False,
        ))
        session.flush()
    return profile_for(session, LOCAL_PROFILE)


#: Companies the world search found. Stored when the first one is kept.
WORLD_PROFILE = "world_businesses"


def ensure_world_profile(session) -> None:
    """Scoring for the world search, created the first time it is needed."""
    from sqlalchemy import select

    from app.models.icp import IcpProfileRow

    if session.scalar(select(IcpProfileRow.id).where(IcpProfileRow.key == WORLD_PROFILE)) is None:
        profile = world_profile()
        session.add(IcpProfileRow(
            key=profile.key, name=profile.name, definition=profile.as_dict(), is_default=False,
        ))
        session.flush()


def world_profile() -> ICPProfile:
    """Like the local one, for every catalogue country, and a website is required."""
    codes = [c.code for c in COUNTRIES]
    return replace(
        local_profile(codes[0]), key=WORLD_PROFILE, name="World businesses",
        allowed_countries=codes, country_weights=dict.fromkeys(codes, 1.0), require_domain=True,
    )


def local_profile(country: str) -> ICPProfile:
    return ICPProfile(
        key=LOCAL_PROFILE, name="Local factories", allowed_countries=[country],
        country_weights={country: 1.0}, require_domain=False,
        excluded_name_patterns=DEFAULT_EXCLUDED_NAME_PATTERNS,
        weight_country=30.0, weight_size=10.0, weight_hiring_signal=0.0,
        weight_function_fit=0.0, weight_completeness=60.0,
        ideal_employee_range=(5, 500),
    )


_PROFILE_CACHE: dict[str, ICPProfile] | None = None


def load_profiles(path: str | None = None) -> dict[str, ICPProfile]:
    """Load ICP profiles, falling back to the bundled default.

    A malformed or missing file is a configuration problem, not a reason to
    stop scoring -- the default profile keeps the pipeline running and the
    failure is logged loudly.
    """
    global _PROFILE_CACHE
    if _PROFILE_CACHE is not None and path is None:
        return _PROFILE_CACHE

    profiles: dict[str, ICPProfile] = {DEFAULT_PROFILE.key: DEFAULT_PROFILE}

    candidate = Path(path) if path else Path("/app/icp/profiles.json")
    if candidate.exists():
        try:
            raw = json.loads(candidate.read_text())
            for entry in raw.get("profiles", []):
                profile = ICPProfile(**entry)
                profiles[profile.key] = profile
            log.info("icp.profiles_loaded", path=str(candidate), count=len(profiles))
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            log.error(
                "icp.profiles_invalid", path=str(candidate), error=str(exc)[:300],
                note="falling back to the bundled default profile",
            )

    if path is None:
        _PROFILE_CACHE = profiles
    return profiles


def get_profile(key: str = "global_default") -> ICPProfile:
    return load_profiles().get(key, DEFAULT_PROFILE)


def reset_profile_cache() -> None:
    global _PROFILE_CACHE
    _PROFILE_CACHE = None


# --- Database-backed profiles --------------------------------------------
# The default profile and the optional on-disk file stay as fallbacks; the
# database is the editable layer on top, so an operator can tune scoring from
# the UI without a deploy. Writers call refresh_profiles_from_db to repopulate
# the cache, which keeps get_profile's signature unchanged and the scorer
# untouched.

_TUPLE_FIELDS = ("ideal_open_roles", "ideal_employee_range")


def profile_from_definition(definition: dict) -> ICPProfile:
    """Build an ICPProfile from a stored/edited definition, or raise ValueError.

    JSON has no tuples, so the two range fields arrive as lists; they are
    coerced back so the dataclass matches what the code constructs directly.
    Unknown keys raise TypeError from the constructor, which the callers turn
    into a 400 -- a malformed profile is refused at write time, never stored to
    break scoring later.
    """
    data = dict(definition)
    for field_name in _TUPLE_FIELDS:
        value = data.get(field_name)
        if isinstance(value, list):
            data[field_name] = tuple(value)
    return ICPProfile(**data)


def refresh_profiles_from_db(session) -> dict[str, ICPProfile]:
    """Rebuild the profile cache as default + on-disk file + database rows.

    Database rows win on a key collision, because they are the layer the
    operator edits. A row that will not parse is skipped and logged rather than
    taking the whole cache down with it.
    """
    from app.models.icp import IcpProfileRow

    global _PROFILE_CACHE
    # Rebuilt from nothing. Starting from the existing cache kept every profile
    # the operator had deleted alive until the process restarted.
    _PROFILE_CACHE = None
    profiles: dict[str, ICPProfile] = dict(load_profiles())  # default (+ file)

    rows = session.execute(select_icp_rows()).scalars().all()
    for row in rows:
        try:
            profiles[row.key] = profile_from_definition(row.definition)
        except (TypeError, ValueError) as exc:
            log.error(
                "icp.db_profile_invalid", key=row.key, error=str(exc)[:300],
                note="skipping this row; other profiles are unaffected",
            )

    _PROFILE_CACHE = profiles
    return profiles


def profile_for(session, key: str | None = None) -> ICPProfile:
    """The profile as the database holds it now, not as a process cached it.

    The API refreshes its own cache when a profile is edited, but the worker is
    a different process and never heard about it: scoring kept using the bundled
    default whatever the operator saved. Reading the row per job costs one
    indexed lookup and cannot go stale.

    With no key, the row marked as default is used, then the bundled default.
    """
    from sqlalchemy import select

    from app.models.icp import IcpProfileRow

    stmt = select(IcpProfileRow)
    stmt = (
        stmt.where(IcpProfileRow.key == key) if key
        else stmt.where(IcpProfileRow.is_default.is_(True)).limit(1)
    )
    row = session.execute(stmt).scalar_one_or_none()
    if row is not None:
        try:
            return profile_from_definition(row.definition)
        except (TypeError, ValueError) as exc:
            log.error("icp.db_profile_invalid", key=row.key, error=str(exc)[:300])
    if key and key not in load_profiles():
        # Named but gone (deleted since). Fall back to the operator's default.
        return profile_for(session)
    return get_profile(key or DEFAULT_PROFILE.key)


def select_icp_rows():
    """Deferred import of the ORM select so core.icp has no model import at top."""
    from sqlalchemy import select

    from app.models.icp import IcpProfileRow

    return select(IcpProfileRow)


def ensure_default_profile_row(session) -> bool:
    """Seed the bundled default into the database if no profiles exist yet.

    So the UI editor always has something to show and tune on a fresh install.
    Returns True if a row was created. The bundled DEFAULT_PROFILE remains the
    code fallback regardless, so deleting the seeded row cannot break scoring.
    """
    from app.models.icp import IcpProfileRow

    existing = session.execute(select_icp_rows()).scalars().first()
    if existing is not None:
        return False
    session.add(
        IcpProfileRow(
            key=DEFAULT_PROFILE.key,
            name=DEFAULT_PROFILE.name,
            definition=DEFAULT_PROFILE.as_dict(),
            is_default=True,
        )
    )
    session.flush()
    log.info("icp.default_profile_seeded", key=DEFAULT_PROFILE.key)
    return True


@dataclass
class ICPResult:
    score: float
    passed: bool
    profile_key: str
    reasons: dict[str, Any]

    @property
    def tier(self) -> str:
        if not self.passed:
            return "rejected"
        if self.score >= 75:
            return "a"
        if self.score >= 50:
            return "b"
        if self.score >= 30:
            return "c"
        return "d"


@dataclass
class ScoringInput:
    """What the scorer needs, gathered by the caller.

    A plain data object rather than an ORM row so scoring can be unit-tested
    and reasoned about without a database.
    """

    name: str
    country_code: str | None = None
    has_verified_domain: bool = False
    primary_domain: str | None = None
    open_roles: int | None = None
    employee_count: int | None = None
    hiring_departments: dict[str, int] = field(default_factory=dict)
    hiring_signal_strength: float = 0.0
    hiring_signal_age_days: float | None = None
    industry: str | None = None
    description: str | None = None
    known_attributes: int = 0
    #: Countries the organization demonstrably operates in, from office
    #: locations. Distinct from `country_code`, which is a headquarters claim.
    operating_countries: list[str] = field(default_factory=list)


def size_band(employee_count: int | None, open_roles: int | None = None) -> str:
    """Name the company-size band an organization falls in.

    The bands come from spec §25 and drive buyer *strategy*: a ten-person
    company's founder is the whole decision unit, while a five-thousand-person
    company needs the one functional leader who owns the relevant budget.
    Every band is in scope.
    """
    size = employee_count
    if size is None and open_roles is not None:
        # Open roles run roughly 5-15% of headcount. Only ever used to choose a
        # strategy, never to include or exclude an organization.
        size = max(1, open_roles * 12)
    if size is None:
        return "unknown"
    if size <= 10:
        return "1-10"
    if size <= 50:
        return "11-50"
    if size <= 200:
        return "51-200"
    if size <= 1000:
        return "201-1000"
    return "1000+"


def _band_score(value: float, low: float, high: float) -> float:
    """1.0 inside the band, tapering outside rather than dropping to zero.

    A hard cut-off would make a company with 2 open roles worth exactly as
    little as one with none, which is not true.
    """
    if low <= value <= high:
        return 1.0
    if value < low:
        return max(0.15, value / low) if low > 0 else 0.15
    # Above the band: large organizations are still reachable, just less ideal.
    overshoot = (value - high) / max(high, 1.0)
    return max(0.25, 1.0 / (1.0 + overshoot))


def score(candidate: ScoringInput, profile: ICPProfile | None = None) -> ICPResult:
    """Score one organization against a profile."""
    profile = profile or get_profile()
    reasons: dict[str, Any] = {"gates": {}, "weights": {}}

    # Gate order is cheapest-and-most-decisive first, so a rejection reports the
    # most useful reason rather than whichever check happened to run earliest.
    # --- Gates -------------------------------------------------------------
    if profile.allowed_countries:
        allowed = set(profile.allowed_countries)
        operating_in_profile = sorted(set(candidate.operating_countries) & allowed)

        if operating_in_profile:
            # Where a company operates is the question this gate is really
            # asking, and it is far better evidence than a headquarters guessed
            # from posting volume. A company hiring in London is reachable even
            # if its registered office is elsewhere.
            reasons["gates"]["country"] = (
                f"passed: operates in {', '.join(operating_in_profile)}"
            )
        elif candidate.country_code is None and not candidate.operating_countries:
            # Unknown is not a failure: the country may simply not have been
            # discovered yet, and rejecting on absence would discard companies
            # the pipeline has not finished enriching.
            reasons["gates"]["country"] = "unknown; not yet rejected"
        elif candidate.country_code and candidate.country_code in allowed:
            reasons["gates"]["country"] = f"passed: {candidate.country_code}"
        else:
            observed = candidate.operating_countries or (
                [candidate.country_code] if candidate.country_code else []
            )
            reasons["gates"]["country"] = (
                f"failed: {', '.join(observed) or 'unknown'} not in profile"
            )
            return ICPResult(0.0, False, profile.key, reasons)

    haystack = f"{candidate.name} {candidate.description or ''}".lower()
    for pattern in profile.excluded_name_patterns:
        if re.search(pattern, haystack, re.IGNORECASE):
            reasons["gates"]["exclusion"] = f"failed: matched {pattern!r}"
            return ICPResult(0.0, False, profile.key, reasons)
    reasons["gates"]["exclusion"] = "passed"

    # --- Size ---------------------------------------------------------------
    # Not a gate unless an operator explicitly configured a ceiling. Size
    # decides *which* buyers to pursue (see app.core.buyer.policy_for_size),
    # and that decision belongs downstream, not here.
    band = size_band(candidate.employee_count, candidate.open_roles)
    reasons["gates"]["size"] = f"in scope: {band} band"

    if profile.max_employee_count is not None:
        known = candidate.employee_count
        if known is not None and known > profile.max_employee_count:
            reasons["gates"]["size"] = (
                f"failed: {known} employees exceeds the operator-configured "
                f"{profile.max_employee_count} ceiling"
            )
            return ICPResult(0.0, False, profile.key, reasons)
        if (
            known is None
            and profile.max_open_roles_proxy is not None
            and candidate.open_roles is not None
            and candidate.open_roles > profile.max_open_roles_proxy
        ):
            reasons["gates"]["size"] = (
                f"failed: {candidate.open_roles} open roles implies well over "
                f"{profile.max_employee_count} employees (headcount not observed)"
            )
            return ICPResult(0.0, False, profile.key, reasons)

    if profile.require_domain and not candidate.has_verified_domain:
        reasons["gates"]["domain"] = "failed: no verified domain"
        return ICPResult(0.0, False, profile.key, reasons)
    reasons["gates"]["domain"] = "passed" if candidate.has_verified_domain else NOT_REQUIRED

    if candidate.primary_domain and candidate.primary_domain in profile.excluded_domains:
        reasons["gates"]["domain_exclusion"] = "failed: domain on exclusion list"
        return ICPResult(0.0, False, profile.key, reasons)

    # --- Weights -----------------------------------------------------------
    total = 0.0

    # Score against the best-weighted country the organization is present in,
    # since a company operating in several target markets is at least as
    # reachable as one confined to the weakest of them.
    present_in = [c for c in candidate.operating_countries if c]
    if candidate.country_code:
        present_in.append(candidate.country_code)
    if present_in:
        country_factor = max(
            profile.country_weights.get(code, 0.5) for code in present_in
        )
    else:
        country_factor = 0.4  # unknown is worth less than a known good country
    country_points = profile.weight_country * country_factor
    total += country_points
    reasons["weights"]["country"] = {
        "factor": round(country_factor, 3),
        "points": round(country_points, 2),
        "of": profile.weight_country,
    }

    if candidate.employee_count is not None:
        size_factor = _band_score(
            candidate.employee_count, *profile.ideal_employee_range
        )
        size_basis = f"{candidate.employee_count} employees ({band})"
    elif candidate.open_roles is not None:
        # A proxy is genuinely less certain than an observed headcount, so it
        # scores lower — which is what pushes headcount extraction up the work
        # queue rather than leaving it comfortably deferred.
        size_factor = _band_score(candidate.open_roles, *profile.ideal_open_roles) * 0.7
        size_basis = f"{candidate.open_roles} open roles, headcount unobserved ({band})"
    else:
        size_factor = 0.3
        size_basis = "size unknown"
    size_points = profile.weight_size * size_factor
    total += size_points
    reasons["weights"]["size"] = {
        "basis": size_basis,
        "factor": round(size_factor, 3),
        "points": round(size_points, 2),
        "of": profile.weight_size,
    }

    signal_factor = max(0.0, min(1.0, candidate.hiring_signal_strength))
    if candidate.hiring_signal_age_days is not None:
        # A signal is only a buying trigger while it is current.
        freshness = max(0.0, 1.0 - candidate.hiring_signal_age_days / 180.0)
        signal_factor *= freshness
    signal_points = profile.weight_hiring_signal * signal_factor
    total += signal_points
    reasons["weights"]["hiring_signal"] = {
        "strength": round(candidate.hiring_signal_strength, 3),
        "age_days": candidate.hiring_signal_age_days,
        "points": round(signal_points, 2),
        "of": profile.weight_hiring_signal,
    }

    matched_functions: list[str] = []
    if candidate.hiring_departments and profile.target_functions:
        department_text = " ".join(candidate.hiring_departments).lower()
        matched_functions = [
            function
            for function in profile.target_functions
            if function in department_text
        ]
        function_factor = min(1.0, len(matched_functions) / 3.0)
    else:
        function_factor = 0.3
    function_points = profile.weight_function_fit * function_factor
    total += function_points
    reasons["weights"]["function_fit"] = {
        "matched": matched_functions,
        "points": round(function_points, 2),
        "of": profile.weight_function_fit,
    }

    # Completeness rewards records the pipeline can actually act on, which
    # keeps the scheduler from prioritising half-empty shells.
    completeness_factor = min(1.0, candidate.known_attributes / 8.0)
    completeness_points = profile.weight_completeness * completeness_factor
    total += completeness_points
    reasons["weights"]["completeness"] = {
        "known_attributes": candidate.known_attributes,
        "points": round(completeness_points, 2),
        "of": profile.weight_completeness,
    }

    final = round(max(0.0, min(100.0, total)), 2)
    reasons["total"] = final
    return ICPResult(final, True, profile.key, reasons)


def score_organization(session, organization, profile: ICPProfile | None = None) -> ICPResult:
    """Score a persisted organization by gathering its facts first."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.base import DomainStatus
    from app.models.evidence import Evidence, Signal
    from app.models.organization import Domain

    from app.workers.handlers.domains import PRIMARY_DOMAIN_MIN_CONFIDENCE

    # "Verified" alone is not enough: a domain that responded but whose page
    # never mentions this company may well belong to someone else, and
    # qualifying on it would export another company's website as this one's.
    verified = session.execute(
        select(Domain)
        .where(
            Domain.organization_id == organization.id,
            Domain.status == DomainStatus.VERIFIED,
            Domain.confidence >= PRIMARY_DOMAIN_MIN_CONFIDENCE,
        )
        .limit(1)
    ).scalar_one_or_none()

    departments: dict[str, int] = {}
    operating_countries: set[str] = set()
    open_roles: int | None = None
    for evidence in session.execute(
        select(Evidence).where(
            Evidence.organization_id == organization.id,
            Evidence.attribute.in_(
                [
                    "organization.hiring_departments",
                    "organization.open_roles",
                    "organization.operating_countries",
                ]
            ),
        )
    ).scalars().all():
        if evidence.attribute == "organization.hiring_departments" and evidence.value_json:
            departments.update(evidence.value_json.get("departments", {}))
        elif evidence.attribute == "organization.operating_countries" and evidence.value_json:
            operating_countries.update(evidence.value_json.get("countries", {}))
        elif evidence.attribute == "organization.open_roles" and evidence.value_text:
            try:
                open_roles = max(open_roles or 0, int(evidence.value_text))
            except ValueError:
                pass

    signal = session.execute(
        select(Signal)
        .where(Signal.organization_id == organization.id, Signal.signal_type == "hiring")
        .order_by(Signal.observed_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    age_days = None
    if signal is not None and signal.observed_at is not None:
        observed = signal.observed_at
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - observed).total_seconds() / 86400.0

    known = session.execute(
        select(Evidence.attribute)
        .where(
            Evidence.organization_id == organization.id,
            Evidence.is_current.is_(True),
        )
        .distinct()
    ).scalars().all()

    return score(
        ScoringInput(
            name=organization.canonical_name,
            country_code=organization.country_code,
            has_verified_domain=verified is not None,
            primary_domain=organization.primary_domain,
            open_roles=open_roles,
            employee_count=organization.employee_count,
            hiring_departments=departments,
            hiring_signal_strength=signal.strength if signal else 0.0,
            hiring_signal_age_days=age_days,
            industry=organization.industry,
            description=organization.description,
            known_attributes=len(known),
            operating_countries=sorted(operating_countries),
        ),
        profile,
    )
