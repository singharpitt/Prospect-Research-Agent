"""Importing this package registers every job handler."""

from app.workers.handlers import (  # noqa: F401
    buyers,
    contacts,
    discovery,
    domains,
    emails,
    maintenance,
    prospects,
    scoring,
)

__all__ = [
    "buyers", "contacts", "discovery", "domains", "emails", "maintenance",
    "prospects", "scoring",
]
