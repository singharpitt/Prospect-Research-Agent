"""Employer attribution from a person-centric public page.

**Experimental. Nothing here is imported by the production pipeline**, no job
type reaches it, and it persists nothing. It exists to answer one question with
a number: given a page that talks about people, can we establish *who they work
for* well enough to create a prospect?

The question matters because the six accepted prospects this system has all
share one property — the employer was asserted by the employer's own page — and
the person-first alternative was falsified: of twelve personal sites, one named
an employer and that one was a false positive.

The whole design is a refusal to guess. A page that mentions a person and
mentions a company has told us nothing; a page that says "Sophie Koonin, web
engineering lead **at Monzo Bank**" has told us something specific, in one
grammatical relationship, and only that shape is accepted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from app.core.buyer import classify_title
from app.core.normalize import normalize_org_name
from app.extraction.people import looks_like_person_name, tidy_person_name

Tier = Literal["strong", "medium", "weak"]


@dataclass
class Attribution:
    """One claim that a person works for an organization, and why we believe it."""

    person: str
    role: str | None
    employer: str | None
    tier: Tier
    confidence: float
    #: The exact sentence the claim was read from, so a human can check it.
    quote: str
    reason: str

    @property
    def usable(self) -> bool:
        """Weak evidence never establishes employment. That is the whole point."""
        return self.tier in ("strong", "medium") and self.employer is not None


#: Words that follow "at" and are not employers. A conference bio is full of
#: places, times and abstractions sitting in exactly the employer's position.
_NOT_AN_EMPLOYER = frozenset(
    {
        "home", "work", "school", "university", "college", "conference", "the",
        "heart", "night", "scale", "least", "times", "time", "first", "last",
        "once", "present", "large", "hand", "best", "worst", "most", "all",
        "some", "any", "one", "two", "three", "google", "scale", "speed",
    }
)

#: Event context words. A speaker's employer is not the event they spoke at.
_EVENT_WORDS = re.compile(
    r"\b(conference|conf|summit|meetup|festival|workshop|webinar|"
    r"smashingconf|beyondtellerrand|ffconf|talk|session|keynote|stage)\b",
    re.IGNORECASE,
)

#: Language that marks employment as *past*. A former employer is not an
#: employer, and a speaker bio is one of the likelier places to find one.
_FORMER = re.compile(
    r"\b(previously|formerly|used to|ex-|until \d{4}|before joining|"
    r"in a (?:previous|former) (?:life|role)|was (?:the |a |an )?)\b",
    re.IGNORECASE,
)

#: Titles that carry buying authority appear here only to be classified; the
#: taxonomy in core/buyer.py stays the single authority on seniority.
_ROLE = (
    r"(?:CTO|CEO|CPO|COO|CMO|CIO|CFO|CDO|"
    r"(?:co-?)?founder|owner|partner|principal|"
    r"(?:managing |creative |technical |engineering |design |product )?director|"
    r"head of [\w ]{2,26}|"
    r"(?:VP|vice president) of [\w ]{2,26}|"
    r"[\w ]{0,18}?(?:engineering |design |product |marketing |research )?lead|"
    r"chief [\w ]{2,24} officer)"
)

#: Words that end an employer name. Without them the capture runs on into the
#: rest of the sentence: "at Monzo Bank in the UK" became the employer "Monzo
#: Bank in the", and "at Acme Corp and an advisor at Beta" became "Acme Corp and
#: an" — two employers welded into one string, which is precisely the shape a
#: false attribution takes.
_EMPLOYER_STOP = frozenset(
    {
        "in", "and", "where", "who", "which", "for", "on", "with", "as", "to",
        "from", "since", "until", "before", "after", "during", "while", "the",
        "a", "an", "he", "she", "they", "his", "her", "their", "there",
    }
)

#: The one shape that counts as strong: role and employer joined by "at", with
#: the person named in the same sentence. The employer is at most four
#: capitalised words and stops at the first connective.
_ROLE_AT_EMPLOYER = re.compile(
    rf"\b(?P<role>{_ROLE})\s+at\s+(?P<employer>[A-Z][\w&.\-]*(?:\s+[\w&.\-]+){{0,3}})",
    re.IGNORECASE,
)


def _trim_employer(raw: str) -> str:
    """Keep the capitalised run, stopping at the first connective."""
    words: list[str] = []
    for word in raw.split():
        bare = word.strip(".,;:").lower()
        if bare in _EMPLOYER_STOP:
            break
        # An employer name is capitalised throughout; lowercase means prose.
        if words and not word[:1].isupper():
            break
        words.append(word.strip(",;:"))
    return " ".join(words).strip().strip(".,;:")


def _plausible_employer(name: str) -> bool:
    cleaned = name.strip().strip(".,;:")
    if len(cleaned) < 2 or len(cleaned) > 60:
        return False
    if cleaned.lower() in _NOT_AN_EMPLOYER:
        return False
    if _EVENT_WORDS.search(cleaned):
        return False
    # Must start with a capital: "at scale" is not an employer, "at Monzo" is.
    return cleaned[0].isupper()


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if s.strip()]


def attribute(person: str, bio: str) -> Attribution:
    """Read an employment claim out of a person's bio.

    Returns an attribution whose ``tier`` says how much it is worth. A ``weak``
    result is a refusal, not a fallback — the caller must not use it.
    """
    name = tidy_person_name(person)
    if not name or not looks_like_person_name(name):
        return Attribution(person, None, None, "weak", 0.0, "", "not a person name")

    surname = name.split()[-1].lower()
    first = name.split()[0].lower()

    for sentence in _sentences(bio):
        lowered = sentence.lower()
        # The claim must be about this person: their name, or a pronoun in a
        # sentence that follows one. Only same-sentence naming is accepted here,
        # which is deliberately strict.
        names_them = first in lowered or surname in lowered
        if not names_them:
            continue

        for match in _ROLE_AT_EMPLOYER.finditer(sentence):
            employer = _trim_employer(match.group("employer"))
            role = match.group("role").strip()
            if not _plausible_employer(employer):
                continue
            if _FORMER.search(sentence[: match.start()]):
                return Attribution(
                    name, role, None, "weak", 0.0, sentence[:180],
                    "the sentence marks this employment as former",
                )
            classification = classify_title(role)
            return Attribution(
                name, role, employer, "strong", 0.85, sentence[:180],
                f"role and employer joined by 'at' in a sentence naming the person "
                f"(role classifies {classification.tier})",
            )

    return Attribution(name, None, None, "weak", 0.0, "", "no explicit employment claim")


@dataclass
class PageResult:
    url: str
    people: list[Attribution] = field(default_factory=list)

    @property
    def usable(self) -> list[Attribution]:
        return [a for a in self.people if a.usable]


def read_speaker_page(html: str, url: str) -> PageResult:
    """Pull (person, role, employer) triples out of a speaker listing.

    Speaker pages have no shared markup, so the person's name is located by
    heading and the bio is the prose that follows it. Nothing is inferred from
    layout beyond that adjacency.
    """
    from selectolax.parser import HTMLParser

    result = PageResult(url=url)
    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - an experiment must not raise on input
        return result

    text = re.sub(r"[ \t]+", " ", tree.text(separator="\n"))
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    for index, line in enumerate(lines):
        if not looks_like_person_name(line):
            continue
        bio = " ".join(lines[index + 1 : index + 6])
        attribution = attribute(line, bio)
        if attribution.person:
            result.people.append(attribution)
    return result
