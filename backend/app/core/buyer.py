"""Classifying job titles by buying authority.

The platform is not building an employee directory (spec §24). A person is
worth a row only if their title implies they can authorise, block or champion a
purchase. Everyone else costs crawl budget, storage and export noise while
adding no buying authority.

Two independent judgements, deliberately kept apart:

*Tier* — how much authority the title implies, from founder (Tier 1) down to
department head (Tier 4).

*Function* — which part of the business they run, which decides whether they
are the right buyer for a given offer.

Classification is rule-based and ordered, not fuzzy. A title is a short,
conventional string; a scoring model would be harder to debug and no more
accurate on the phrasings that actually occur.

The hard cases this module exists to get right:

* ``Executive Assistant to the CEO`` is not a CEO.
* ``Director`` on a UK filing is a board director (Tier 1); ``Director of
  Engineering`` on a website is a department head (Tier 4).
* ``Former CEO``, ``Advisor``, ``Board Observer`` are not current buyers.
* ``VP`` outranks ``Head of``, which outranks ``Director``, except where the
  company is small enough that everyone is a founder.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.models.base import BuyerTier

# --- Functions -----------------------------------------------------------

FUNCTION_PATTERNS: list[tuple[str, str]] = [
    ("sales", r"\b(sales|revenue|account management|business development|bd|commercial)\b"),
    ("marketing", r"\b(marketing|brand|demand gen(eration)?|growth|communications|comms|pr)\b"),
    ("finance", r"\b(financ\w*|accounting|controller|treasur\w*|fp&a|audit)\b"),
    ("technology", r"\b(technolog\w*|engineering|technical|software|infrastructure|platform|data|it|security|devops)\b"),
    ("product", r"\b(product|design|ux|user experience)\b"),
    ("operations", r"\b(operations|ops|supply chain|logistics|manufacturing|delivery|service)\b"),
    ("people", r"\b(people|human resources|hr|talent|recruit\w*|culture|l&d|learning)\b"),
    ("procurement", r"\b(procurement|purchasing|sourcing|vendor)\b"),
    ("legal", r"\b(legal|counsel|compliance|risk|privacy)\b"),
    ("customer", r"\b(customer success|customer experience|support|client services)\b"),
    ("strategy", r"\b(strategy|strategic|corporate development|partnerships|alliances)\b"),
]

_FUNCTION_RE = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in FUNCTION_PATTERNS]

# --- Disqualifiers -------------------------------------------------------
# Checked before anything else. Each of these contains a senior-sounding token
# while describing someone who is not that person.

DISQUALIFYING_PATTERNS = [
    # Delivery roles that borrow an ownership word.
    r"\b(product|process|service|platform|feature|delivery|scrum)\s+owner\b",
    # "Principal"/"Lead" as a seniority prefix on an individual contributor.
    r"\b(principal|lead|staff|senior)\s+(product|software|engineer|designer"
    r"|developer|architect|scientist|analyst|researcher|writer|recruiter)\b",
    # Support roles that name the executive they support.
    r"\b(executive |personal |administrative )?assistant\b",
    r"\bsecretar(y|ial)\b(?!.*\bcompany secretary\b)",
    r"\bchief of staff\b",
    r"\boffice manager\b",
    r"\breceptionist\b",
    # Not current.
    r"\b(former|ex|outgoing|retired|interim|acting|deputy|designate)\b",
    r"\b(emeritus|honorary)\b",
    # Advisory rather than executive.
    r"\b(advisor|adviser|advisory board|board observer|mentor|consultant to)\b",
    r"\bnon[- ]exec(utive)?\b",
    # Aspirational or non-human.
    r"\b(intern|trainee|apprentice|student|volunteer|candidate)\b",
    r"\b(we are|join us|hiring|vacancy|position|opening)\b",
]
_DISQUALIFYING_RE = [re.compile(p, re.IGNORECASE) for p in DISQUALIFYING_PATTERNS]

# --- Tier rules ----------------------------------------------------------
# Evaluated in order; the first match wins. Ordering matters: "Managing
# Director" must be tested before "Director", "VP of Sales" before "Sales".


@dataclass(frozen=True)
class TitleRule:
    pattern: re.Pattern[str]
    tier: BuyerTier
    #: Lower is more senior. Used to order buyers within an organization and to
    #: decide who to keep when a size cap applies.
    seniority: int
    label: str


def _rule(pattern: str, tier: BuyerTier, seniority: int, label: str) -> TitleRule:
    return TitleRule(re.compile(pattern, re.IGNORECASE), tier, seniority, label)


TITLE_RULES: list[TitleRule] = [
    # --- Tier 1: owners and the top of the company -----------------------
    _rule(r"\b(co[- ]?)?founder\b", BuyerTier.TIER_1, 1, "founder"),
    _rule(r"\bfounding (partner|member)\b", BuyerTier.TIER_1, 1, "founder"),
    # "Owner" means the person who owns the business — not the agile role.
    # Observed live: "Senior Product Owner" was classified as a Tier 1 owner.
    _rule(
        r"(?<!product )(?<!process )(?<!service )(?<!account )(?<!data )(?<!risk )"
        r"(?<!platform )(?<!feature )(?<!delivery )(?<!technical )"
        r"\b(owner|proprietor|principal owner)\b",
        BuyerTier.TIER_1, 2, "owner",
    ),
    _rule(r"\b(chief executive officer|chief executive|ceo)\b", BuyerTier.TIER_1, 2, "ceo"),
    _rule(r"\bmanaging (director|partner)\b", BuyerTier.TIER_1, 3, "managing director"),
    # A lookbehind, not a lookahead: in "Vice President" the qualifier
    # precedes the match, and a forward-looking exclusion promoted every VP to
    # Tier 1.
    _rule(r"(?<!vice )(?<!vice-)(?<!vice)\bpresident\b", BuyerTier.TIER_1, 3, "president"),
    _rule(r"\bpartner\b", BuyerTier.TIER_1, 4, "partner"),
    _rule(r"\bproprietor\b", BuyerTier.TIER_1, 4, "proprietor"),
    # "Principal" alone is an owner at a firm; "Principal Product Designer" is
    # a seniority prefix on an individual contributor. Same shape as the
    # product-owner problem: a word that means ownership only when it stands
    # on its own. Observed live on a consultancy's team page.
    _rule(
        r"\bprincipal\b(?!\s+(?:product|software|engineer|designer|developer"
        r"|architect|scientist|analyst|researcher|data|security|solutions"
        r"|technical|program|programme|writer|recruiter|consultant))",
        BuyerTier.TIER_1, 5, "principal",
    ),

    # --- Tier 2: the C-suite ---------------------------------------------
    _rule(r"\bchief \w+([ -]\w+)? officer\b", BuyerTier.TIER_2, 10, "chief officer"),
    _rule(r"\b(cfo|coo|cto|cio|cmo|cro|cpo|cso|ciso|chro|cco|cdo|clo)\b", BuyerTier.TIER_2, 10, "c-suite"),
    _rule(r"\bchief (technology|technical|operating|financial|marketing|revenue|product|people|information|security|commercial|business|strategy|data|legal|procurement|customer)\b", BuyerTier.TIER_2, 10, "c-suite"),
    _rule(r"\bgeneral manager\b", BuyerTier.TIER_2, 12, "general manager"),

    # --- Tier 3: functional leadership ------------------------------------
    _rule(r"\b(evp|executive vice[- ]president)\b", BuyerTier.TIER_3, 20, "evp"),
    _rule(r"\b(svp|senior vice[- ]president)\b", BuyerTier.TIER_3, 21, "svp"),
    _rule(r"\b(vp|vice[- ]president)\b", BuyerTier.TIER_3, 22, "vp"),
    _rule(r"\bglobal head\b", BuyerTier.TIER_3, 23, "global head"),
    _rule(r"\bhead of\b", BuyerTier.TIER_3, 24, "head of"),
    # "Director of Engineering" owns a function the way "Head of Engineering"
    # does; a bare "Director" does not. The distinction is the "of", so it has
    # to be tested before the bare-director rule below.
    _rule(r"\b(director|lead) of\b", BuyerTier.TIER_3, 25, "functional director"),
    _rule(r"\b\w+ (lead|director) of\b", BuyerTier.TIER_3, 25, "functional lead"),

    # --- Tier 4: senior management ---------------------------------------
    _rule(r"\b(executive|senior|group|regional) director\b", BuyerTier.TIER_4, 30, "senior director"),
    _rule(r"\bcountry manager\b", BuyerTier.TIER_4, 31, "country manager"),
    _rule(r"\b(business unit|department|division) (head|lead|manager)\b", BuyerTier.TIER_4, 32, "unit head"),
    _rule(r"\bdirector\b", BuyerTier.TIER_4, 33, "director"),
    _rule(r"\bboard member\b", BuyerTier.TIER_4, 34, "board member"),
]

# Titles that contain a leadership word but describe individual contributors.
INDIVIDUAL_CONTRIBUTOR_PATTERNS = [
    r"\b(engineer|developer|programmer|designer|analyst|scientist|researcher)\b",
    r"\b(specialist|coordinator|associate|assistant|executive)\s*$",
    r"\b(representative|agent|clerk|technician|administrator)\b",
    r"\b(account executive|sales executive|customer success manager)\b",
    r"\b(junior|graduate|entry[- ]level)\b",
]
_IC_RE = [re.compile(p, re.IGNORECASE) for p in INDIVIDUAL_CONTRIBUTOR_PATTERNS]

_NOISE_RE = re.compile(r"\s+[-–—|/·•]+\s+|[–—|·•]+")
_WS_RE = re.compile(r"\s+")


@dataclass
class TitleClassification:
    tier: BuyerTier
    seniority: int
    function: str | None
    matched_rule: str | None
    normalized: str
    reason: str

    @property
    def is_buyer(self) -> bool:
        return self.tier != BuyerTier.NON_BUYER


def normalize_title(title: str | None) -> str:
    """Collapse a title to a comparable form.

    Splits on the separators that join a title to a company ("CTO | Acme",
    "Head of Sales - EMEA") and keeps the leading segment, which is where the
    role actually lives.
    """
    if not title:
        return ""
    text = str(title).strip()
    # An image extension that rode in on an alt attribute or a filename.
    text = re.sub(r"\.(?:jpe?g|png|gif|webp|svg|avif|bmp|tiff?)\b\s*$", "", text, flags=re.I)
    # Take the first segment: "CEO & Co-Founder, Acme Ltd" -> "CEO & Co-Founder"
    text = _NOISE_RE.split(text)[0]
    text = text.split(",")[0]
    text = _WS_RE.sub(" ", text).strip().strip("-–— ")
    return text[:255]


_SEGMENT_SPLIT_RE = re.compile(r"\s*(?:,|&|\band\b|/|\||–|—)\s*", re.IGNORECASE)


def classify_title(
    title: str | None, *, source_is_registry: bool = False
) -> TitleClassification:
    """Classify a title, reading every part of a compound one.

    Real titles routinely stack roles: "VP Engineering, CIO and Co-founder".
    Classifying only the leading segment reported that person as a Tier 3 VP
    and lost the fact that they founded the company — the single most valuable
    thing about them. Each segment is classified and the most senior result
    wins, since authority is not diluted by also holding a lesser role.
    """
    # Segment the *whole* title, not the normalised one. normalize_title cuts
    # at the first comma to drop a trailing company name, which also discards
    # "…, CIO and Co-founder". Splitting everything and keeping only the
    # segments that classify as roles handles both shapes: a company name
    # simply is not a role and falls out on its own.
    raw = _WS_RE.sub(" ", str(title or "")).strip().strip("-–—|,")
    if not raw:
        return _classify_segment(title, source_is_registry=source_is_registry)

    # Disqualifiers apply to the whole title before it is split. Observed live
    # on Dropbox's board page: "Former President and CFO of Nielsen" survived
    # because "Former" sat in one segment and "CFO of Nielsen" in another, so
    # a board member's previous job at another company became a buyer.
    for pattern in _DISQUALIFYING_RE:
        if pattern.search(raw):
            return TitleClassification(
                BuyerTier.NON_BUYER, 99, detect_function(raw), None,
                normalize_title(title), f"disqualified by {pattern.pattern}",
            )

    segments = [seg for seg in _SEGMENT_SPLIT_RE.split(raw) if seg.strip()]
    if len(segments) <= 1:
        return _classify_segment(title, source_is_registry=source_is_registry)

    results = [
        _classify_segment(segment, source_is_registry=source_is_registry)
        for segment in segments
    ]
    buyers = [r for r in results if r.is_buyer]
    if not buyers:
        best = min(results, key=lambda r: r.seniority)
        # Report the readable form, not whichever segment happened to be tested.
        best.normalized = normalize_title(title)
        return best

    best = min(buyers, key=lambda r: r.seniority)
    best.normalized = normalize_title(title)
    if best.function is None:
        # Borrow a function from another segment: "VP Engineering, CIO" is a
        # technology buyer even if the winning segment was the bare "CIO".
        best.function = next((r.function for r in results if r.function), None)
    return best


def _classify_segment(
    title: str | None, *, source_is_registry: bool = False
) -> TitleClassification:
    """Classify a title by buying authority.

    ``source_is_registry`` changes the reading of one word. On a company
    register, "Director" means a board director — an owner-level decision maker.
    On a website it means a department head. Same string, different authority,
    and getting this backwards either floods the database with middle managers
    or discards a company's actual owners.
    """
    normalized = normalize_title(title)
    if not normalized:
        return TitleClassification(
            BuyerTier.NON_BUYER, 99, None, None, "", "empty title"
        )

    for pattern in _DISQUALIFYING_RE:
        if pattern.search(normalized):
            return TitleClassification(
                BuyerTier.NON_BUYER, 99, None, None, normalized,
                f"disqualified by {pattern.pattern}",
            )

    function = detect_function(normalized)

    for rule in TITLE_RULES:
        if not rule.pattern.search(normalized):
            continue

        tier = rule.tier
        seniority = rule.seniority

        # A bare "Director" from a registry is a board director, not a
        # department head.
        if source_is_registry and rule.label == "director":
            tier = BuyerTier.TIER_1
            seniority = 4

        return TitleClassification(
            tier, seniority, function, rule.label, normalized,
            f"matched {rule.label}",
        )

    # No leadership rule fired. Check whether it is a recognisable individual
    # contributor so the reason is informative rather than just "no match".
    for pattern in _IC_RE:
        if pattern.search(normalized):
            return TitleClassification(
                BuyerTier.NON_BUYER, 99, function, None, normalized,
                "individual contributor",
            )

    return TitleClassification(
        BuyerTier.NON_BUYER, 99, function, None, normalized, "no buying authority matched"
    )


def detect_function(title: str) -> str | None:
    for name, pattern in _FUNCTION_RE:
        if pattern.search(title):
            return name
    return None


# ---------------------------------------------------------------------------
# Company-size buyer policy (spec §25)
# ---------------------------------------------------------------------------


@dataclass
class BuyerPolicy:
    """How many buyers, and of which tiers, are worth collecting."""

    band: str
    max_buyers: int
    accepted_tiers: set[BuyerTier]
    #: Stop once this many Tier 1/2 buyers are found — in a small company they
    #: are the whole decision unit and further names add nothing.
    sufficient_senior: int
    rationale: str = ""


# Bands follow spec §25. The ceiling on this platform's ICP is 200 employees
# (D-011), so the large-company bands exist only to behave sanely if a record
# turns out bigger than expected.
def policy_for_size(employee_count: int | None, open_roles: int | None = None) -> BuyerPolicy:
    """Pick a collection policy from company size.

    Size drives this because the shape of a buying decision changes with it: in
    a ten-person company the founder decides everything, so collecting eight
    department heads is wasted crawl budget; in a two-hundred-person company
    the founder is not the person who evaluates a tool.
    """
    size = employee_count
    if size is None and open_roles is not None:
        # Very rough, and only used to choose a collection policy — never to
        # gate anything. Getting the band wrong costs a few extra or missing
        # names, not a wrong record.
        size = max(1, open_roles * 12)

    if size is None:
        return BuyerPolicy(
            band="unknown", max_buyers=6,
            accepted_tiers={BuyerTier.TIER_1, BuyerTier.TIER_2, BuyerTier.TIER_3},
            sufficient_senior=3,
            rationale="size unknown; collect senior roles only until it is known",
        )

    if size <= 10:
        return BuyerPolicy(
            band="1-10", max_buyers=3,
            accepted_tiers={BuyerTier.TIER_1},
            sufficient_senior=2,
            rationale="the founder or owner is the entire decision unit",
        )
    if size <= 50:
        return BuyerPolicy(
            band="11-50", max_buyers=8,
            accepted_tiers={BuyerTier.TIER_1, BuyerTier.TIER_2, BuyerTier.TIER_3},
            sufficient_senior=4,
            rationale="founders plus whichever functional heads exist",
        )
    if size <= 200:
        return BuyerPolicy(
            band="51-200", max_buyers=15,
            accepted_tiers={
                BuyerTier.TIER_1, BuyerTier.TIER_2, BuyerTier.TIER_3, BuyerTier.TIER_4
            },
            sufficient_senior=8,
            rationale="C-suite, VPs and heads; the decision unit has real breadth",
        )
    if size <= 1000:
        return BuyerPolicy(
            band="201-1000", max_buyers=12,
            accepted_tiers={BuyerTier.TIER_2, BuyerTier.TIER_3},
            sufficient_senior=6,
            rationale="only functionally relevant executives; the CEO does not buy tools",
        )
    return BuyerPolicy(
        band="1000+", max_buyers=10,
        accepted_tiers={BuyerTier.TIER_3},
        sufficient_senior=5,
        rationale="only the functional leaders who own the relevant budget",
    )


@dataclass
class BuyerCandidate:
    full_name: str
    title: str | None
    classification: TitleClassification
    confidence: float = 0.5
    source_url: str | None = None
    locator: str | None = None
    context: str | None = None
    linkedin_url: str | None = None
    extras: dict = field(default_factory=dict)


def select_buyers(
    candidates: list[BuyerCandidate], policy: BuyerPolicy
) -> tuple[list[BuyerCandidate], list[BuyerCandidate]]:
    """Apply the policy, returning ``(kept, rejected)``.

    Both halves are returned because the rejections are worth recording: they
    are the evidence that the platform saw a person and deliberately declined
    to store them, which is what distinguishes "we found no buyers" from "we
    never looked".
    """
    kept: list[BuyerCandidate] = []
    rejected: list[BuyerCandidate] = []

    ranked = sorted(
        candidates,
        key=lambda c: (c.classification.seniority, -c.confidence, c.full_name),
    )

    senior_found = 0
    seen: set[str] = set()

    for candidate in ranked:
        key = candidate.full_name.strip().lower()
        if not key or key in seen:
            rejected.append(candidate)
            continue

        classification = candidate.classification
        if not classification.is_buyer:
            rejected.append(candidate)
            continue
        if classification.tier not in policy.accepted_tiers:
            rejected.append(candidate)
            continue
        if len(kept) >= policy.max_buyers:
            rejected.append(candidate)
            continue
        if (
            senior_found >= policy.sufficient_senior
            and classification.tier in (BuyerTier.TIER_3, BuyerTier.TIER_4)
        ):
            # Enough senior coverage already; further mid-tier names add cost
            # without adding authority.
            rejected.append(candidate)
            continue

        seen.add(key)
        kept.append(candidate)
        if classification.tier in (BuyerTier.TIER_1, BuyerTier.TIER_2):
            senior_found += 1

    if not kept:
        kept, rejected = _fall_back_to_the_most_senior(ranked, policy, rejected)

    return kept, rejected


def _fall_back_to_the_most_senior(
    ranked: list[BuyerCandidate],
    policy: BuyerPolicy,
    rejected: list[BuyerCandidate],
) -> tuple[list[BuyerCandidate], list[BuyerCandidate]]:
    """Keep the most senior real buyers when the band's tiers matched nobody.

    The band expresses a *preference*, not a prohibition: in a company of a
    thousand people the functional leader who owns the budget is a better
    target than the founder, so the 1000+ band asks for Tier 3. The pages we
    actually crawl — team and leadership pages — list the C-suite, which is
    precisely the tiers that band declines, and the result was nobody rather
    than the next best person.

    Measured on the live corpus before this existed: 41 senior candidates
    dropped, 32 of them Tier 1, and Reddit, Airbnb and Figma left with zero
    buyers while their founders sat in pages already on disk.

    This changes only *whose row gets created*. Nothing about acceptance moves:
    a fallback buyer still needs a person-level contact, still needs identity
    and role evidence, and still passes the same four confidence axes.
    """
    fallback: list[BuyerCandidate] = []
    still_rejected: list[BuyerCandidate] = []
    seen: set[str] = set()

    for candidate in rejected:
        key = candidate.full_name.strip().lower()
        if (
            candidate.classification.is_buyer
            and key
            and key not in seen
            and len(fallback) < policy.max_buyers
        ):
            seen.add(key)
            fallback.append(candidate)
        else:
            still_rejected.append(candidate)

    return fallback, still_rejected
