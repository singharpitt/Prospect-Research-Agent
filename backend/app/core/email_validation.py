"""The free email validation waterfall (spec §26).

Ordered cheapest-first, and every step is local or DNS-only. No paid verifier
is a dependency, and — importantly — **no SMTP probing**. Connecting to a
stranger's mail server to ask whether a mailbox exists is how a residential IP
ends up on a blocklist, port 25 is filtered by most consumer ISPs anyway, and a
large share of providers answer "yes" to everything. The information it would
buy is not worth the risk it creates, so a catch-all domain is reported as
``ACCEPT_ALL`` rather than guessed at.

That distinction is the point of this module: ``ACCEPT_ALL`` means *the domain
accepts everything, so acceptance proves nothing*. Collapsing it into
"deliverable" is exactly the overclaim that makes bought lists worthless.

    syntax -> domain -> DNS -> MX -> role -> disposable -> cached profile
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import dns.exception
import dns.resolver

from app.core.normalize import normalize_hostname, registrable_domain
from app.logging_setup import get_logger
from app.models.base import EmailStatus

log = get_logger(__name__)

# A shared resolver with tight timeouts: DNS is on the hot path for every
# address and a slow nameserver must not stall a worker.
_resolver = dns.resolver.Resolver()
_resolver.timeout = 3.0
_resolver.lifetime = 6.0

MX_CACHE_TTL = timedelta(days=7)

# Mailboxes that reach a function rather than a person. Not invalid — often
# very deliverable — but they are not a buyer, and treating them as one is how
# a prospect list fills up with info@ addresses.
ROLE_LOCAL_PARTS: frozenset[str] = frozenset(
    {
        "info", "contact", "hello", "hi", "team", "sales", "support", "help",
        "admin", "administrator", "office", "enquiries", "inquiries", "mail",
        "email", "marketing", "press", "media", "pr", "jobs", "careers",
        "recruitment", "hr", "people", "billing", "accounts", "accounting",
        "finance", "invoices", "legal", "privacy", "security", "abuse",
        "postmaster", "webmaster", "hostmaster", "noreply", "no-reply",
        "donotreply", "newsletter", "subscribe", "unsubscribe", "feedback",
        "service", "customerservice", "orders", "shop", "store", "bookings",
        "reservations", "general", "main", "all", "everyone", "staff",
    }
)

# Consumer mailboxes. A buyer using one is plausible at a very small company,
# but it is not a company address and should not be treated as one.
FREE_PROVIDERS: frozenset[str] = frozenset(
    {
        "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "ymail.com",
        "hotmail.com", "hotmail.co.uk", "outlook.com", "live.com", "msn.com",
        "aol.com", "icloud.com", "me.com", "mac.com", "protonmail.com",
        "proton.me", "gmx.com", "gmx.de", "gmx.net", "web.de", "mail.com",
        "zoho.com", "yandex.com", "yandex.ru", "fastmail.com", "tutanota.com",
        "orange.fr", "free.fr", "laposte.net", "wanadoo.fr", "sfr.fr",
        "bluewin.ch", "gmx.ch", "t-online.de", "bigpond.com", "optusnet.com.au",
    }
)

# Throwaway providers. An address here is not a business contact.
DISPOSABLE_DOMAINS: frozenset[str] = frozenset(
    {
        "mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com",
        "throwawaymail.com", "yopmail.com", "trashmail.com", "sharklasers.com",
        "getnada.com", "temp-mail.org", "dispostable.com", "maildrop.cc",
        "mailnesia.com", "fakeinbox.com", "spamgourmet.com", "mintemail.com",
    }
)

# Known provider MX suffixes, used to label a domain's mail host in the UI.
MX_PROVIDERS: list[tuple[str, str]] = [
    ("google", "google.com"), ("google", "googlemail.com"),
    ("microsoft", "outlook.com"), ("microsoft", "protection.outlook.com"),
    ("zoho", "zoho.com"), ("proton", "protonmail.ch"),
    ("fastmail", "messagingengine.com"), ("mimecast", "mimecast.com"),
    ("barracuda", "barracudanetworks.com"), ("cloudflare", "mx.cloudflare.net"),
    ("amazon", "amazonaws.com"), ("ovh", "ovh.net"), ("ionos", "ionos.com"),
]

# RFC 5322 is far more permissive than anything real; this is the practical
# subset that actual business addresses use.
_LOCAL_PART_RE = re.compile(r"^[a-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}$", re.IGNORECASE)


@dataclass
class EmailAssessment:
    address: str
    local_part: str = ""
    domain: str = ""
    status: EmailStatus = EmailStatus.UNKNOWN
    syntax_valid: bool = False
    domain_resolves: bool | None = None
    has_mx: bool | None = None
    mx_hosts: list[str] = field(default_factory=list)
    mx_provider: str | None = None
    is_role_account: bool = False
    is_disposable: bool = False
    is_free_provider: bool = False
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        """Worth exporting as a business contact.

        ``ACCEPT_ALL`` counts: the domain does accept mail, we simply cannot
        prove this mailbox exists. Excluding it entirely would discard most
        real addresses at companies using a catch-all.
        """
        return self.status in (EmailStatus.DELIVERABLE, EmailStatus.ACCEPT_ALL)


def validate_syntax(address: str | None) -> tuple[bool, str, str]:
    """Cheap structural check. Returns ``(valid, local_part, domain)``."""
    if not address or not isinstance(address, str):
        return False, "", ""

    candidate = address.strip().strip("<>").lower()
    if candidate.count("@") != 1:
        return False, "", ""

    local_part, _, domain_raw = candidate.partition("@")
    if not local_part or not domain_raw:
        return False, "", ""
    if len(candidate) > 254 or len(local_part) > 64:
        return False, "", ""
    if not _LOCAL_PART_RE.match(local_part):
        return False, "", ""
    if local_part.startswith(".") or local_part.endswith(".") or ".." in local_part:
        return False, "", ""

    domain = normalize_hostname(domain_raw)
    if not domain:
        return False, "", ""

    return True, local_part, domain


def lookup_mx(domain: str) -> tuple[bool | None, list[str]]:
    """Resolve MX records. Returns ``(has_mx, hosts)``.

    ``None`` means the lookup itself failed — a timeout or SERVFAIL — which is
    different from "this domain has no mail". Recording it as ``False`` would
    permanently mark a real address undeliverable because of one flaky query.
    """
    if not domain:
        return None, []

    try:
        answers = _resolver.resolve(domain, "MX")
        hosts = sorted(
            str(record.exchange).rstrip(".").lower()
            for record in answers
            if str(record.exchange).rstrip(".")
        )
        return (bool(hosts), hosts)
    except dns.resolver.NoAnswer:
        # The domain exists but publishes no MX. Some accept mail on the A
        # record, so this is "probably not" rather than "definitely not".
        return False, []
    except dns.resolver.NXDOMAIN:
        return False, []
    except (dns.exception.Timeout, dns.resolver.NoNameservers, dns.exception.DNSException) as exc:
        log.debug("email.mx_lookup_failed", domain=domain, error=type(exc).__name__)
        return None, []


def domain_resolves(domain: str) -> bool | None:
    if not domain:
        return None
    for record_type in ("A", "AAAA"):
        try:
            if _resolver.resolve(domain, record_type):
                return True
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
            continue
        except dns.exception.DNSException:
            return None
    return False


def detect_mx_provider(hosts: list[str]) -> str | None:
    for host in hosts:
        for provider, suffix in MX_PROVIDERS:
            if host.endswith(suffix):
                return provider
    return None


def assess(
    address: str,
    *,
    mx_hosts: list[str] | None = None,
    has_mx: bool | None = None,
    is_catch_all: bool | None = None,
    skip_dns: bool = False,
) -> EmailAssessment:
    """Run the waterfall over one address.

    ``mx_hosts``/``has_mx`` let a caller supply a cached domain profile so the
    DNS step happens once per domain rather than once per address — the single
    biggest cost saving available here, since a company's buyers all share a
    domain.
    """
    result = EmailAssessment(address=(address or "").strip().lower())

    valid, local_part, domain = validate_syntax(address)
    result.syntax_valid = valid
    result.local_part = local_part
    result.domain = domain

    if not valid:
        result.status = EmailStatus.INVALID_SYNTAX
        result.reasons.append("failed syntax validation")
        return result

    registrable = registrable_domain(domain) or domain

    if registrable in DISPOSABLE_DOMAINS or domain in DISPOSABLE_DOMAINS:
        result.is_disposable = True
        result.status = EmailStatus.DISPOSABLE
        result.reasons.append("disposable mail provider")
        return result

    result.is_free_provider = registrable in FREE_PROVIDERS or domain in FREE_PROVIDERS
    if result.is_free_provider:
        result.reasons.append("consumer mailbox, not a company address")

    if local_part in ROLE_LOCAL_PARTS or local_part.split("+")[0] in ROLE_LOCAL_PARTS:
        result.is_role_account = True
        result.status = EmailStatus.ROLE_ACCOUNT
        result.confidence = 0.3
        result.reasons.append("role mailbox: reaches a function, not a person")
        # Deliberately returns here. A role address is a valid mailbox but not
        # a buyer, and spending DNS on it adds nothing.
        return result

    if has_mx is not None:
        result.has_mx = has_mx
        result.mx_hosts = mx_hosts or []
        result.reasons.append("used cached domain profile")
    elif skip_dns:
        result.status = EmailStatus.UNKNOWN
        result.reasons.append("DNS checks skipped")
        return result
    else:
        result.domain_resolves = domain_resolves(domain)
        if result.domain_resolves is False:
            result.status = EmailStatus.NO_DOMAIN
            result.reasons.append("domain does not resolve")
            return result
        result.has_mx, result.mx_hosts = lookup_mx(domain)

    result.mx_provider = detect_mx_provider(result.mx_hosts)

    if result.has_mx is None:
        result.status = EmailStatus.UNKNOWN
        result.confidence = 0.2
        result.reasons.append("MX lookup inconclusive; not marked undeliverable")
        return result

    if result.has_mx is False:
        result.status = EmailStatus.NO_MX
        result.confidence = 0.1
        result.reasons.append("domain publishes no MX record")
        return result

    if is_catch_all:
        result.status = EmailStatus.ACCEPT_ALL
        result.confidence = 0.5
        result.reasons.append(
            "domain accepts all mail, so acceptance proves nothing about this mailbox"
        )
        return result

    # MX exists, the address is well-formed and personal, and nothing
    # contradicts it. Without SMTP this is the strongest honest conclusion —
    # and the confidence stays below certainty to say so.
    result.status = EmailStatus.ACCEPT_ALL if is_catch_all else EmailStatus.DELIVERABLE
    result.confidence = 0.7 if not result.is_free_provider else 0.5
    result.reasons.append("valid personal address on a mail-accepting domain")
    return result


# ---------------------------------------------------------------------------
# Address patterns
# ---------------------------------------------------------------------------

PATTERNS: list[str] = [
    "{first}.{last}", "{first}", "{f}{last}", "{first}{last}",
    "{f}.{last}", "{first}_{last}", "{last}.{first}", "{last}{f}",
    "{first}-{last}", "{f}{l}",
]


def render_pattern(pattern: str, first: str | None, last: str | None) -> str | None:
    """Build a local part from a pattern and a name."""
    if not first:
        return None
    first = re.sub(r"[^a-z]", "", first.lower())
    last = re.sub(r"[^a-z]", "", (last or "").lower())
    if not first:
        return None

    needs_last = "{last}" in pattern or "{l}" in pattern
    if needs_last and not last:
        return None

    rendered = (
        pattern.replace("{first}", first)
        .replace("{last}", last)
        .replace("{f}", first[0])
        .replace("{l}", last[0] if last else "")
    )
    return rendered or None


def infer_pattern(
    observed: list[tuple[str, str | None, str | None]]
) -> tuple[str | None, float, int]:
    """Derive a domain's address pattern from observed address/name pairs.

    ``observed`` is ``(local_part, first_name, last_name)``. Returns
    ``(pattern, confidence, sample_size)``.

    A single matching address is not a pattern — plenty of local parts happen
    to equal someone's first name. Confidence therefore scales with both
    agreement and sample size, and one observation never reaches the bar for
    generating addresses for other people.
    """
    if not observed:
        return None, 0.0, 0

    votes: dict[str, int] = {}
    usable = 0

    for local_part, first, last in observed:
        if not local_part or not first:
            continue
        usable += 1
        for pattern in PATTERNS:
            rendered = render_pattern(pattern, first, last)
            if rendered and rendered == local_part.lower():
                votes[pattern] = votes.get(pattern, 0) + 1

    if not votes or usable == 0:
        return None, 0.0, usable

    # PATTERNS is ordered most-specific-first, so a tie resolves toward the
    # pattern that constrains more of the name.
    best = max(votes.items(), key=lambda kv: (kv[1], -PATTERNS.index(kv[0])))
    pattern, agreement = best
    share = agreement / usable
    confidence = round(min(0.9, share * (1 - 1 / (1 + agreement))), 4)
    return pattern, confidence, usable
