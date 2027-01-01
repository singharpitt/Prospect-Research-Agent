"""``auto.search`` runs one automatic search; ``brief.learn`` follows any brief."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import auto_search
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


@handler("brief.learn")
def learn_from_pages(session: Session, job: Job) -> dict[str, Any]:
    brief = session.get(Brief, uuid.UUID(str(job.payload["brief_id"])))
    return auto_search.after_reading(session, brief) if brief else {"skipped": "brief is gone"}
