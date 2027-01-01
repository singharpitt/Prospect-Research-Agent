"""The worker process.

A bounded thread pool claims jobs from the PostgreSQL queue and dispatches
them to registered handlers. Concurrency is capped by configuration rather
than by whatever the machine will tolerate: this runs alongside a database and
a browser-free crawler on a 24 GB host, and an unbounded pool is how a worker
starves everything else (spec §7).

Three properties this loop must have, and how each is achieved:

*Crash safety.* Every claimed job carries a lease. If this process dies, the
leases expire and the reaper returns the jobs to the queue. Handlers are
idempotent, so re-running them is safe.

*Long jobs survive.* A source run can take many minutes because of crawl
politeness. A heartbeat thread extends the lease of every in-flight job, so a
slow job is never mistaken for a dead worker and run twice concurrently.

*Graceful shutdown.* On SIGTERM the loop stops claiming new work and lets
in-flight jobs finish, so a deploy does not manufacture a batch of expired
leases.
"""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import update

from app.config import get_settings
from app.core.auto_search import enqueue_due
from app.core.world_search import enqueue_due_world
from app.db import session_scope
from app.jobq import claim, complete, enqueue, fail
from app.logging_setup import configure_logging, get_logger
from app.models.ops import Job
from app.workers.registry import get_handler, known_job_types

log = get_logger(__name__)

# Per-type lease durations. A lease should comfortably exceed the expected
# runtime; the heartbeat covers the rest.
LEASE_SECONDS: dict[str, int] = {
    "source.discover": 3600,
    "domain.verify": 300,
    "org.score_icp": 120,
    "maintenance.reap": 120,
    "maintenance.schedule_refresh": 300,
    "maintenance.source_intake": 300,
}
DEFAULT_LEASE = 600
HEARTBEAT_INTERVAL = 30.0

# Touched by the heartbeat thread. The container healthcheck reads its mtime:
# without it a crash-looping worker keeps reporting "Up" because the container
# is technically running while its process dies and restarts. Observed exactly
# that after a dependency was added and the worker image was not rebuilt.
LIVENESS_FILE = Path("/tmp/pra-worker-alive")

# How often the worker enqueues its own housekeeping.
MAINTENANCE_INTERVAL = timedelta(minutes=5)
REFRESH_SWEEP_INTERVAL = timedelta(hours=1)
BACKUP_INTERVAL = timedelta(hours=24)
# How often to top up organization intake. Discovery had been driven by hand --
# three runs in 7.25 days (D-092) -- which is why the pipeline starved while
# 557 already-discovered records sat unprocessed.
INTAKE_SWEEP_INTERVAL = timedelta(hours=2)


def _last_backup_at() -> datetime:
    """When the most recent backup was taken, or long enough ago to take one.

    Read from the catalogue rather than starting the clock at zero, so that a
    worker restart is not itself a reason to run a full pg_dump, evidence
    archive and restore-verify.
    """
    from sqlalchemy import func, select

    from app.models.ops import BackupRecord

    fallback = datetime.now(timezone.utc) - BACKUP_INTERVAL
    try:
        with session_scope() as session:
            latest = session.execute(select(func.max(BackupRecord.created_at))).scalar_one()
    except Exception:  # noqa: BLE001 - never block startup on this
        return fallback
    if latest is None:
        return fallback
    return latest if latest.tzinfo else latest.replace(tzinfo=timezone.utc)


class Worker:
    def __init__(self, concurrency: int | None = None) -> None:
        settings = get_settings()
        self.concurrency = concurrency or settings.worker_concurrency
        self.poll_interval = settings.worker_poll_interval_ms / 1000.0
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"

        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        # Jobs this process currently holds, kept alive by the heartbeat.
        self._in_flight: set[uuid.UUID] = set()
        self._in_flight_lock = threading.Lock()

        self.jobs_completed = 0
        self.jobs_failed = 0
        self._counter_lock = threading.Lock()

    # --- lifecycle --------------------------------------------------------

    def run(self) -> None:
        configure_logging()
        import app.workers.handlers  # noqa: F401  (registers handlers)

        log.info(
            "worker.starting",
            worker_id=self.worker_id,
            concurrency=self.concurrency,
            job_types=known_job_types(),
        )

        self._install_signal_handlers()

        heartbeat = threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True)
        heartbeat.start()

        maintenance = threading.Thread(
            target=self._maintenance_loop, name="maintenance", daemon=True
        )
        maintenance.start()

        for index in range(self.concurrency):
            thread = threading.Thread(
                target=self._work_loop, name=f"worker-{index}", daemon=False
            )
            thread.start()
            self._threads.append(thread)

        for thread in self._threads:
            thread.join()

        log.info(
            "worker.stopped",
            worker_id=self.worker_id,
            completed=self.jobs_completed,
            failed=self.jobs_failed,
        )

    def stop(self) -> None:
        self._stop.set()

    def _install_signal_handlers(self) -> None:
        def handle(signum, _frame):
            log.info("worker.shutdown_signal", signal=signal.Signals(signum).name)
            self.stop()

        signal.signal(signal.SIGTERM, handle)
        signal.signal(signal.SIGINT, handle)

    # --- the work loop ----------------------------------------------------

    def _work_loop(self) -> None:
        # Stagger start-up so N threads do not hit the claim query in lockstep.
        time.sleep((hash(threading.current_thread().name) % 100) / 1000.0)

        while not self._stop.is_set():
            try:
                claimed = self._claim_one()
            except Exception as exc:  # noqa: BLE001 - a claim failure (e.g. the
                # database restarting) must not kill the worker thread.
                log.warning("worker.claim_failed", error=str(exc)[:300])
                self._stop.wait(min(5.0, self.poll_interval * 5))
                continue

            if claimed is None:
                self._stop.wait(self.poll_interval)
                continue

            self._execute(claimed)

    def _claim_one(self) -> dict[str, Any] | None:
        with session_scope() as session:
            jobs = claim(
                session,
                self.worker_id,
                limit=1,
                lease_seconds=DEFAULT_LEASE,
            )
            if not jobs:
                return None
            job = jobs[0]
            # Give the job its type-specific lease now that the type is known.
            lease = LEASE_SECONDS.get(job.job_type, DEFAULT_LEASE)
            session.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(
                    lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=lease)
                )
            )
            # Detach the fields the handler needs; the ORM object belongs to a
            # session that is about to close.
            return {"id": job.id, "job_type": job.job_type, "payload": dict(job.payload)}

    def _execute(self, claimed: dict[str, Any]) -> None:
        job_id: uuid.UUID = claimed["id"]
        job_type: str = claimed["job_type"]

        with self._in_flight_lock:
            self._in_flight.add(job_id)

        started = time.monotonic()
        try:
            handler_fn = get_handler(job_type)
            if handler_fn is None:
                # Most often this worker is running older code than whatever
                # enqueued the job — a rolling deploy, or a dev container that
                # was not restarted after a new handler landed. That resolves
                # itself, so retry with backoff instead of killing the job on
                # the spot. Only a genuinely unknown type exhausts its attempts
                # and dies, which is the outcome worth investigating.
                self._fail(
                    job_id,
                    f"no handler registered for '{job_type}' — this worker may be "
                    f"running older code than the enqueuing process",
                    retry=True,
                )
                log.warning(
                    "worker.unknown_job_type",
                    job_type=job_type, known=known_job_types(),
                )
                return

            with session_scope() as session:
                job = session.get(Job, job_id)
                if job is None:  # pragma: no cover - defensive
                    return
                result = handler_fn(session, job)

            with session_scope() as session:
                complete(
                    session, job_id,
                    result if isinstance(result, dict) else None,
                    worker_id=self.worker_id,
                )

            with self._counter_lock:
                self.jobs_completed += 1
            log.info(
                "job.completed",
                job_id=str(job_id), job_type=job_type,
                duration_ms=round((time.monotonic() - started) * 1000),
                result=result if isinstance(result, dict) else None,
            )

        except Exception as exc:  # noqa: BLE001 - any handler failure is the
            # queue's business, not a reason to lose the worker thread.
            permanent = getattr(exc, "permanent", False)
            # A host in cooldown told us when it will answer again. Waiting
            # that long is the whole point of the cooldown; retrying sooner
            # would be the hammering it exists to prevent.
            until = getattr(exc, "retry_after", None)
            delay = None
            if until is not None:
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
                delay = max(until - datetime.now(timezone.utc), timedelta(seconds=1))
            self._fail(
                job_id, f"{type(exc).__name__}: {exc}",
                retry=not permanent, retry_after=delay,
            )
            with self._counter_lock:
                self.jobs_failed += 1
            log.warning(
                "job.failed",
                job_id=str(job_id), job_type=job_type,
                error=type(exc).__name__, detail=str(exc)[:500],
                duration_ms=round((time.monotonic() - started) * 1000),
            )
        finally:
            with self._in_flight_lock:
                self._in_flight.discard(job_id)

    def _fail(
        self, job_id: uuid.UUID, error: str, *, retry: bool,
        retry_after: timedelta | None = None,
    ) -> None:
        try:
            with session_scope() as session:
                fail(
                    session, job_id, error, retry=retry,
                    retry_after=retry_after, worker_id=self.worker_id,
                )
        except Exception as exc:  # noqa: BLE001
            # If even recording the failure fails, the lease will expire and
            # the reaper will recover the job.
            log.error("worker.fail_record_failed", job_id=str(job_id), error=str(exc)[:200])

    # --- background loops -------------------------------------------------

    def _heartbeat_loop(self) -> None:
        """Extend the lease on every in-flight job.

        Without this, a legitimately slow job — a source run pacing itself
        through hundreds of polite requests — would look like a dead worker,
        get reclaimed, and run a second time concurrently.
        """
        self._touch_liveness()
        while not self._stop.wait(HEARTBEAT_INTERVAL):
            self._touch_liveness()
            with self._in_flight_lock:
                held = list(self._in_flight)
            if not held:
                continue
            try:
                with session_scope() as session:
                    session.execute(
                        update(Job)
                        .where(Job.id.in_(held), Job.locked_by == self.worker_id)
                        .values(
                            lease_expires_at=datetime.now(timezone.utc)
                            + timedelta(seconds=DEFAULT_LEASE)
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("worker.heartbeat_failed", error=str(exc)[:200])

    def _touch_liveness(self) -> None:
        try:
            LIVENESS_FILE.touch()
        except OSError as exc:  # pragma: no cover - a full or read-only /tmp
            log.warning("worker.liveness_touch_failed", error=str(exc)[:200])

    def _maintenance_loop(self) -> None:
        """Keep housekeeping jobs flowing without an external scheduler.

        Both are enqueued with a dedup_key, so several worker replicas doing
        this concurrently produce one job, not N.
        """
        last_refresh_sweep = datetime.now(timezone.utc) - REFRESH_SWEEP_INTERVAL
        last_intake_sweep = datetime.now(timezone.utc) - INTAKE_SWEEP_INTERVAL
        # Read from the catalogue rather than starting the clock at zero: a
        # worker restart must not be a reason to take another full backup, and
        # this process gets restarted often during development.
        last_backup = _last_backup_at()

        while not self._stop.wait(MAINTENANCE_INTERVAL.total_seconds()):
            now = datetime.now(timezone.utc)
            try:
                with session_scope() as session:
                    enqueue(
                        session, "maintenance.reap", {},
                        priority=100.0,
                        dedup_key=f"maintenance.reap:{now:%Y%m%d%H%M}",
                    )
                    # Daily backup. The interval has to be checked here, the
                    # way the refresh sweep checks its own: the date-based
                    # dedup key only suppresses a duplicate while one is still
                    # pending, so once a backup finished the next tick five
                    # minutes later enqueued another. BACKUP_INTERVAL was
                    # declared and never read, and the result was a full
                    # pg_dump, evidence archive and restore-verify running
                    # roughly every five minutes rather than once a day.
                    if now - last_backup >= BACKUP_INTERVAL:
                        enqueue(
                            session, "maintenance.backup", {},
                            priority=5.0,  # never ahead of real work
                            dedup_key=f"maintenance.backup:{now:%Y%m%d}",
                            max_attempts=2,
                        )
                        last_backup = now
                    if now - last_refresh_sweep >= REFRESH_SWEEP_INTERVAL:
                        enqueue(
                            session, "maintenance.schedule_refresh", {},
                            priority=20.0,
                            dedup_key=f"maintenance.schedule_refresh:{now:%Y%m%d%H}",
                        )
                        last_refresh_sweep = now
                    if now - last_intake_sweep >= INTAKE_SWEEP_INTERVAL:
                        enqueue(
                            session, "maintenance.source_intake", {},
                            priority=25.0,
                            dedup_key=f"maintenance.source_intake:{now:%Y%m%d%H}",
                        )
                        last_intake_sweep = now
                    enqueue_due(session, now)
                    enqueue_due_world(session, now)
            except Exception as exc:  # noqa: BLE001
                log.warning("worker.maintenance_failed", error=str(exc)[:200])


def main() -> None:
    Worker().run()


if __name__ == "__main__":
    main()
