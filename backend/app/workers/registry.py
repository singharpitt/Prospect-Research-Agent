"""Job-type to handler mapping.

Handlers are registered by decorator so adding a pipeline stage means adding a
function, not editing a dispatch table that will inevitably drift.

Every handler must satisfy two properties, because the queue is at-least-once
and a killed worker's job *will* be re-run:

1. **Idempotent.** Running twice must leave the same state as running once.
   In practice this comes free: evidence recording de-duplicates on
   (subject, attribute, source, value), document storage de-duplicates on
   content hash, and enqueue de-duplicates on ``dedup_key``.
2. **Transactional.** A handler receives a session and either returns (commit)
   or raises (rollback). Partial work must not be committed piecemeal, so that
   a retry starts from a clean state.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.models.ops import Job

HandlerFn = Callable[[Session, Job], dict[str, Any] | None]

_HANDLERS: dict[str, HandlerFn] = {}


def handler(job_type: str) -> Callable[[HandlerFn], HandlerFn]:
    def decorate(fn: HandlerFn) -> HandlerFn:
        if job_type in _HANDLERS:
            raise ValueError(f"duplicate handler for job type '{job_type}'")
        _HANDLERS[job_type] = fn
        return fn

    return decorate


_loaded = False


def _ensure_loaded() -> None:
    """Import the handler modules on first lookup.

    Registration happens as an import side effect, which makes it easy for a
    caller to look up a handler before the modules have been imported and get a
    silent None back — indistinguishable from a genuinely unknown job type.
    Loading lazily here removes that failure mode entirely rather than relying
    on every entry point remembering the import.
    """
    global _loaded
    if _loaded:
        return
    # Set before importing: the handler modules import this one, and the flag
    # stops that re-entry from recursing.
    _loaded = True
    import app.workers.handlers  # noqa: F401


def get_handler(job_type: str) -> HandlerFn | None:
    _ensure_loaded()
    return _HANDLERS.get(job_type)


def known_job_types() -> list[str]:
    _ensure_loaded()
    return sorted(_HANDLERS)
