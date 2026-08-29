"""Importing this package registers every job handler."""

from app.workers.handlers import discovery, domains, maintenance, scoring  # noqa: F401

__all__ = ["discovery", "domains", "maintenance", "scoring"]
