"""The source adapter contract.

Every source -- ATS board, company registry, certificate log, bulk dataset --
implements this interface and yields :class:`OrgCandidate` objects. Nothing
downstream knows or cares which source a candidate came from, which is what
lets a source be swapped out or die without the pipeline changing (spec §6).

An adapter's job ends at *observation*. It does not decide whether two
candidates are the same organization, whether one is in ICP, or what the
canonical value of an attribute is. It reports what it saw, with a locator and
a confidence, and the pipeline does the rest.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.domain_inference import DomainHint
from app.models.base import SourceKind
from app.models.evidence import Source


@dataclass
class AttributeObservation:
    """One attribute value an adapter saw, with how it saw it."""

    attribute: str
    value: Any = None
    value_json: dict | None = None
    confidence: float = 0.7
    # Where in the document: a JSON pointer, CSS selector or named pattern.
    locator: str | None = None
    context: str | None = None


@dataclass
class SignalObservation:
    """A reason to act on this organization now (EDR-005)."""

    signal_type: str
    strength: float = 0.5
    value_text: str | None = None
    value_json: dict | None = None
    observed_at: datetime | None = None
    decays_at: datetime | None = None


@dataclass
class OrgCandidate:
    """A possible organization, as one source saw it.

    Deliberately *not* an ``Organization``: it has no identity yet. Entity
    resolution decides whether it becomes a new organization or attaches to an
    existing one.
    """

    name: str
    # Stable identifier within the source, e.g. a Greenhouse board token.
    # Used as the idempotency key so re-running a source updates rather than
    # duplicating.
    external_id: str
    source_url: str
    observed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    attributes: list[AttributeObservation] = field(default_factory=list)
    domain_hints: list[DomainHint] = field(default_factory=list)
    signals: list[SignalObservation] = field(default_factory=list)
    # ISO-3166 alpha-2, when the source states it. Never guessed.
    country_code: str | None = None
    locations: list[str] = field(default_factory=list)
    raw_document_id: uuid.UUID | None = None

    def attribute(self, name: str) -> Any:
        for observation in self.attributes:
            if observation.attribute == name:
                return observation.value
        return None

    def add(self, attribute: str, value: Any, **kwargs: Any) -> None:
        """Record an observation, skipping empty values.

        Storing a None or an empty string as evidence would create a fact that
        says nothing while still counting as source support during resolution.
        """
        if value is None or (isinstance(value, str) and not value.strip()):
            return
        self.attributes.append(
            AttributeObservation(attribute=attribute, value=value, **kwargs)
        )


class DiscoveryResult:
    """Per-run counters an adapter reports back, for source scoreboarding."""

    def __init__(self) -> None:
        self.records_seen = 0
        self.candidates_yielded = 0
        self.fetch_successes = 0
        self.fetch_failures = 0
        self.errors: list[str] = []

    def as_dict(self) -> dict[str, Any]:
        return {
            "records_seen": self.records_seen,
            "candidates_yielded": self.candidates_yielded,
            "fetch_successes": self.fetch_successes,
            "fetch_failures": self.fetch_failures,
            "errors": self.errors[:20],
        }


class SourceAdapter(ABC):
    """Base class for all sources."""

    #: Stable key matching the ``sources.adapter`` column.
    key: str = ""
    kind: SourceKind = SourceKind.MANUAL
    #: Bumped when extraction logic changes, so evidence produced by an old
    #: version can be found and re-derived after a fix.
    version: str = "1"

    def __init__(self, session: Session, source: Source) -> None:
        self.session = session
        self.source = source
        self.config: dict[str, Any] = dict(source.config or {})
        self.result = DiscoveryResult()

    def advance_cursor(
        self,
        position: int,
        *,
        total: int | None = None,
        mark: str | None = None,
    ) -> None:
        """Persist how far through its backlog this source has read (D-092).

        Stored in ``Source.config`` so intake resumes rather than restarting.
        The write is a whole-dict reassignment because SQLAlchemy does not
        track mutation inside a JSONB value -- updating the dict in place would
        look like a no-op and the cursor would silently never move.

        ``mark`` is the *content* cursor: a sort key for the last record
        actually handed over. Resuming after a mark is immune to membership
        change, whereas ``position`` is an index that shifts by one whenever the
        directory gains or loses a member -- silently skipping somebody (D-096).
        ``position`` is retained for reporting and for the exhaustion check.
        """
        config = dict(self.source.config or {})
        config["cursor"] = int(position)
        if total is not None:
            config["backlog_total"] = int(total)
        if mark is not None:
            config["cursor_mark"] = str(mark)
        self.source.config = config
        self.config = dict(config)

    @abstractmethod
    def discover(self) -> Iterator[OrgCandidate]:
        """Yield candidate organizations.

        Implementations should yield incrementally rather than building a list,
        so a long run makes progress that survives an interruption and does not
        hold the whole batch in memory.
        """
        raise NotImplementedError

    @property
    def collector(self) -> str:
        return f"{self.key}"

    @property
    def collector_version(self) -> str:
        return self.version


# --- Adapter registry -----------------------------------------------------
# Sources are configuration rows pointing at an adapter, so enabling a new
# board or registry needs no deploy.

_REGISTRY: dict[str, type[SourceAdapter]] = {}


def register_adapter(cls: type[SourceAdapter]) -> type[SourceAdapter]:
    if not cls.key:
        raise ValueError(f"{cls.__name__} must define a key")
    _REGISTRY[cls.key] = cls
    return cls


def get_adapter(session: Session, source: Source) -> SourceAdapter:
    adapter_cls = _REGISTRY.get(source.adapter)
    if adapter_cls is None:
        raise KeyError(
            f"no adapter registered for '{source.adapter}' "
            f"(known: {', '.join(sorted(_REGISTRY)) or 'none'})"
        )
    return adapter_cls(session, source)


def registered_adapters() -> dict[str, type[SourceAdapter]]:
    return dict(_REGISTRY)


def is_runnable(adapter: str | None) -> bool:
    """Whether a discovery run could do anything with this adapter name.

    Some sources exist only so evidence can say where it came from. They are
    real rows with real trust scores and nothing to execute.
    """
    return adapter in _REGISTRY
