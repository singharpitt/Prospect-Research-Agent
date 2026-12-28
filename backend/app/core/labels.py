"""Provenance labels for exported values: verified / found / guessed.

The brief promises each value is labelled with how much we trust it:

- ``verified`` -- we confirmed it reaches/represents the target (today only a
  deliverable or catch-all email clears this bar).
- ``guessed``  -- we constructed it from a pattern, not observed it (a
  pattern-inferred email).
- ``found``    -- we observed it on a public page or in search results but did
  not independently confirm it (most fields).
- ``""``       -- the value is blank; blanks are allowed by design.

Keeping this in one place means the export never has to reason about trust
inline, and the labels stay consistent across every field and surface.
"""

from __future__ import annotations

VERIFIED = "verified"
FOUND = "found"
GUESSED = "guessed"

# EmailStatus / acquisition string values (kept as literals to avoid importing
# the enums here; they are stable columns).
_DELIVERABLE = {"deliverable", "accept_all"}
_PATTERN_ACQUISITION = {"pattern_inferred"}


def label_present(value: object) -> str:
    """The default label for an observed value: found if present, else blank."""
    return FOUND if value else ""


def email_label(address: object, status: object, acquisition: object) -> str:
    """Trust label for a person/company email address."""
    if not address:
        return ""
    if str(status or "").lower() in _DELIVERABLE:
        return VERIFIED
    if str(acquisition or "").lower() in _PATTERN_ACQUISITION:
        return GUESSED
    return FOUND
