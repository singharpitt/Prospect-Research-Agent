"""``auto.search`` and ``world.search`` search; ``brief.learn`` follows any brief."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import auto_search, world_search
from app.models.auto_search import AutoSearch
from app.models.brief import Brief
from app.models.ops import Job
from app.workers.registry import handler


@handler("auto.search")
def run_auto_search(session: Session, job: Job) -> dict[str, Any]:
    plan = session.get(AutoSearch, uuid.UUID(str(job.payload["auto_search_id"])))
    if plan is None or not (plan.enabled or job.payload.get("by_hand")):
        return {"skipped": "switched off"}
    return auto_search.run(session, get_settings(), plan)


@handler("world.search")
def run_world_search(session: Session, job: Job) -> dict[str, Any]:
    if not (world_search.settings_row(session).enabled or job.payload.get("by_hand")):
        return {"skipped": "switched off"}
    if job.attempts > 1:
        # The first attempt may have used the day's searches already.
        return {"retry": True, "readings_started": world_search.hand_over(session)}
    return world_search.run(session, get_settings())


@handler("brief.learn")
def learn_from_pages(session: Session, job: Job) -> dict[str, Any]:
    brief = session.get(Brief, uuid.UUID(str(job.payload["brief_id"])))
    return auto_search.after_reading(session, brief) if brief else {"skipped": "brief is gone"}
