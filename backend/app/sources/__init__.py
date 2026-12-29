"""Source adapters.

Importing this package registers every adapter, which is what
``get_adapter`` resolves ``sources.adapter`` against.
"""

from app.sources import ats, web  # noqa: F401
from app.sources.base import (  # noqa: F401
    AttributeObservation,
    OrgCandidate,
    SignalObservation,
    SourceAdapter,
    get_adapter,
    is_runnable,
    register_adapter,
    registered_adapters,
)

__all__ = [
    "SourceAdapter", "OrgCandidate", "AttributeObservation", "SignalObservation",
    "get_adapter", "register_adapter", "registered_adapters",
    "is_runnable",
]
