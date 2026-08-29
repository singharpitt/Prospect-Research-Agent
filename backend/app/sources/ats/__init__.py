"""Applicant-tracking-system adapters -- the platform's primary discovery kind."""

from app.sources.ats.greenhouse import GreenhouseAdapter  # noqa: F401

__all__ = ["GreenhouseAdapter"]
