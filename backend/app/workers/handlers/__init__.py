"""Importing this package registers every job handler."""

from app.workers.handlers import (  # noqa: F401
    buyers,
    discovery,
    domains,
    emails,
    maintenance,
    scoring,
)

__all__ = ["buyers", "discovery", "domains", "emails", "maintenance", "scoring"]
