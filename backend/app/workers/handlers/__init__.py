"""Importing this package registers every job handler."""

from app.workers.handlers import (  # noqa: F401
    auto_search,
    brief_run,
    buyers,
    contacts,
    discovery,
    domains,
    emails,
    maintenance,
    person_linkedin,
    prospects,
    scoring,
)

__all__ = [
    "auto_search", "brief_run", "buyers", "contacts", "discovery", "domains", "emails",
    "maintenance", "person_linkedin", "prospects", "scoring",
]
