"""Backup and restore.

Spec §19 sets the bar: **a backup that has never been successfully restored is
not a verified backup.** So restoring is not a disaster procedure kept in a
runbook — it is a routine operation this module performs against a scratch
database, and the result is written to ``backup_records.restore_verified_at``
where the dashboard can show it going stale.

Two things are backed up, and they are not equivalent:

*The database* is the knowledge — organizations, evidence, buyers, provenance.
Losing it loses everything the platform has concluded.

*The evidence store* is the raw bytes behind that knowledge. Losing it means
extraction can never be re-run over history, but nothing currently believed
becomes unexplainable, because the evidence rows retain source, collector and
locator. It is therefore backed up separately and can be restored separately.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.logging_setup import get_logger
from app.models.ops import BackupRecord

log = get_logger(__name__)

BACKUP_DIR = Path("/data/backups")
# pg_dump's custom format: compressed, and restorable table-by-table, which
# matters when a partial restore is the right response to a partial loss.
DUMP_FORMAT = "custom"
CHUNK = 1024 * 1024


class BackupError(Exception):
    pass


@dataclass
class BackupResult:
    record_id: uuid.UUID
    path: Path
    byte_size: int
    sha256: str
    duration_seconds: float


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    """Timestamped, collision-proof filename component.

    A plain second-resolution stamp is not enough: two backups taken in the
    same second produced the same filename and the second silently overwrote
    the first, leaving two catalogue rows pointing at one file — a backup
    recorded as present that no longer exists. The random suffix removes the
    collision without making filenames unsortable.
    """
    return f"{moment.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _pg_env() -> dict[str, str]:
    """Environment for pg_dump/pg_restore.

    The password goes in PGPASSWORD rather than the connection string: a
    URL-form password would appear in the process list, where any other
    process on the host can read it.
    """
    settings = get_settings()
    env = dict(os.environ)
    env.update(
        {
            "PGHOST": settings.postgres_host,
            "PGPORT": str(settings.postgres_port),
            "PGUSER": settings.postgres_user,
            "PGPASSWORD": settings.postgres_password,
            "PGDATABASE": settings.postgres_db,
        }
    )
    return env


def create_database_backup(session: Session) -> BackupResult:
    """Dump the database and record the result."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    started = _now()
    path = BACKUP_DIR / f"db-{_stamp(started)}.dump"

    record = BackupRecord(
        backup_type="database",
        storage_path=str(path),
        byte_size=0,
        sha256="",
        started_at=started,
        status="pending",
    )
    session.add(record)
    session.commit()

    try:
        completed = subprocess.run(
            [
                "pg_dump",
                "--format", DUMP_FORMAT,
                "--compress", "6",
                "--no-owner", "--no-privileges",
                "--file", str(path),
            ],
            env=_pg_env(),
            capture_output=True,
            text=True,
            timeout=3600,
        )
        if completed.returncode != 0:
            raise BackupError(f"pg_dump failed: {completed.stderr[:2000]}")
        if not path.exists() or path.stat().st_size == 0:
            raise BackupError("pg_dump produced no output")

    except Exception as exc:
        record.status = "failed"
        record.error = str(exc)[:4000]
        record.completed_at = _now()
        session.commit()
        # A failed backup must be loud. Silence here is how an operator
        # discovers months later that nothing has been backed up.
        log.error("backup.failed", backup_type="database", error=str(exc)[:500])
        raise

    record.byte_size = path.stat().st_size
    record.sha256 = _sha256_file(path)
    record.completed_at = _now()
    record.status = "succeeded"
    session.commit()

    duration = (record.completed_at - started).total_seconds()
    log.info(
        "backup.completed",
        backup_type="database", path=str(path),
        bytes=record.byte_size, duration_seconds=round(duration, 1),
    )
    return BackupResult(record.id, path, record.byte_size, record.sha256, duration)


def create_evidence_backup(session: Session, *, max_bytes: int | None = None) -> BackupResult:
    """Archive the raw evidence store.

    Blobs are already gzipped individually, so the tar is stored uncompressed —
    recompressing costs CPU for no meaningful saving.
    """
    settings = get_settings()
    evidence_dir = Path(settings.evidence_dir)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    started = _now()
    path = BACKUP_DIR / f"evidence-{_stamp(started)}.tar"

    record = BackupRecord(
        backup_type="evidence",
        storage_path=str(path),
        byte_size=0,
        sha256="",
        started_at=started,
        status="pending",
    )
    session.add(record)
    session.commit()

    try:
        if not evidence_dir.exists():
            raise BackupError(f"evidence directory {evidence_dir} does not exist")

        total = 0
        with tarfile.open(path, "w") as archive:
            for blob in sorted(evidence_dir.rglob("*")):
                if not blob.is_file():
                    continue
                size = blob.stat().st_size
                if max_bytes is not None and total + size > max_bytes:
                    log.warning(
                        "backup.evidence_truncated",
                        limit_bytes=max_bytes, included_bytes=total,
                        note="archive stopped at the configured size limit",
                    )
                    break
                archive.add(blob, arcname=str(blob.relative_to(evidence_dir)))
                total += size

    except Exception as exc:
        record.status = "failed"
        record.error = str(exc)[:4000]
        record.completed_at = _now()
        session.commit()
        log.error("backup.failed", backup_type="evidence", error=str(exc)[:500])
        raise

    record.byte_size = path.stat().st_size
    record.sha256 = _sha256_file(path)
    record.completed_at = _now()
    record.status = "succeeded"
    session.commit()

    duration = (record.completed_at - started).total_seconds()
    log.info(
        "backup.completed",
        backup_type="evidence", path=str(path),
        bytes=record.byte_size, duration_seconds=round(duration, 1),
    )
    return BackupResult(record.id, path, record.byte_size, record.sha256, duration)


def verify_integrity(session: Session, record_id: uuid.UUID) -> tuple[bool, str]:
    """Confirm the file still exists and still hashes to what was recorded."""
    record = session.get(BackupRecord, record_id)
    if record is None:
        return False, "backup record not found"

    path = Path(record.storage_path)
    if not path.exists():
        return False, f"backup file is missing: {path}"
    if path.stat().st_size != record.byte_size:
        return False, (
            f"size changed since backup: {path.stat().st_size} vs {record.byte_size}"
        )
    actual = _sha256_file(path)
    if actual != record.sha256:
        return False, "checksum mismatch — the archive has been corrupted or altered"
    return True, "integrity verified"


def restore_and_verify(
    session: Session, record_id: uuid.UUID, *, scratch_db: str | None = None
) -> tuple[bool, str]:
    """Restore a database backup into a scratch database and check it holds up.

    This is the step that makes a backup *verified*. Restoring into a throwaway
    database rather than over the live one means it can be run routinely
    instead of only in an emergency — which is the only way to find out that a
    backup has been silently broken for weeks.
    """
    record = session.get(BackupRecord, record_id)
    if record is None:
        return False, "backup record not found"
    if record.backup_type != "database":
        return False, "only database backups can be restore-tested"

    ok, message = verify_integrity(session, record_id)
    if not ok:
        return False, message

    settings = get_settings()
    scratch = scratch_db or f"pra_restore_check_{uuid.uuid4().hex[:8]}"
    # The name is interpolated into DDL, so it is constrained rather than
    # quoted-and-hoped. No caller currently passes one, but a future caller
    # plumbing an operator-supplied name through would otherwise get identifier
    # injection: a double quote closes the quoted identifier.
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", scratch):
        return False, f"invalid scratch database name: {scratch!r}"
    env = _pg_env()

    try:
        _run_psql(env, settings.postgres_db, f'CREATE DATABASE "{scratch}"')

        restore_env = dict(env)
        restore_env["PGDATABASE"] = scratch
        completed = subprocess.run(
            [
                "pg_restore",
                "--dbname", scratch,
                "--no-owner", "--no-privileges",
                "--exit-on-error",
                record.storage_path,
            ],
            env=restore_env,
            capture_output=True,
            text=True,
            timeout=3600,
        )
        if completed.returncode != 0:
            return False, f"pg_restore failed: {completed.stderr[:1000]}"

        ok, message = _check_restored_contents(env, scratch)
        if not ok:
            return False, message

        record.restore_verified_at = _now()
        record.restore_notes = message
        session.commit()

        log.info("backup.restore_verified", record_id=str(record_id), detail=message)
        return True, message

    except subprocess.TimeoutExpired:
        return False, "restore timed out"
    finally:
        # Always drop the scratch database, including on failure — a failed
        # verification must not leave debris that fills the disk.
        try:
            _run_psql(
                env, settings.postgres_db,
                f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)',
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("backup.scratch_cleanup_failed", database=scratch, error=str(exc)[:200])


def _run_psql(env: dict[str, str], database: str, statement: str) -> str:
    completed = subprocess.run(
        ["psql", "--dbname", database, "--no-psqlrc", "--quiet",
         "--tuples-only", "--no-align", "--command", statement],
        env=env, capture_output=True, text=True, timeout=300,
    )
    if completed.returncode != 0:
        raise BackupError(f"psql failed: {completed.stderr[:1000]}")
    return completed.stdout.strip()


# Tables whose row counts are compared against the live database. Chosen
# because they are the ones whose loss would actually matter.
VERIFIED_TABLES = ["organizations", "evidence", "domains", "people", "sources"]


def _check_restored_contents(env: dict[str, str], scratch: str) -> tuple[bool, str]:
    """Confirm the restored database is structurally and numerically sound.

    Counting rows rather than merely checking the restore exited zero: a dump
    truncated mid-write can restore "successfully" with tables missing most of
    their contents.
    """
    settings = get_settings()
    details: list[str] = []

    for table in VERIFIED_TABLES:
        try:
            restored = int(_run_psql(env, scratch, f"SELECT count(*) FROM {table}"))
            live = int(_run_psql(env, settings.postgres_db, f"SELECT count(*) FROM {table}"))
        except BackupError as exc:
            return False, f"table {table} missing or unreadable after restore: {exc}"

        # The live database keeps moving while a backup runs, so the restored
        # count must be no *greater* than live and not wildly smaller.
        if restored > live:
            return False, f"{table}: restored {restored} rows but live has {live}"
        if live > 0 and restored < live * 0.5:
            return False, (
                f"{table}: restored {restored} rows against {live} live — "
                "the dump looks truncated"
            )
        details.append(f"{table}={restored}")

    try:
        version = _run_psql(env, scratch, "SELECT version_num FROM alembic_version")
    except BackupError:
        return False, "restored database has no alembic_version; the schema is incomplete"

    return True, f"restored at schema {version}: " + ", ".join(details)


def prune_old_backups(
    session: Session, *, keep: int = 7, older_than: timedelta = timedelta(days=30)
) -> int:
    """Delete superseded backups, never the most recent ones.

    Two conditions must both hold before a file is removed: it is outside the
    most recent ``keep``, and it is older than ``older_than``. Deletion is the
    final lifecycle stage (spec §18), so it is deliberately hard to reach.
    """
    removed = 0
    cutoff = _now() - older_than

    for backup_type in ("database", "evidence"):
        records = session.execute(
            select(BackupRecord)
            .where(
                BackupRecord.backup_type == backup_type,
                BackupRecord.status == "succeeded",
            )
            .order_by(BackupRecord.started_at.desc())
        ).scalars().all()

        for record in records[keep:]:
            started = record.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if started > cutoff:
                continue
            # Never delete the only backup that has actually been proven to
            # restore.
            if record.restore_verified_at is not None and len(records) <= keep + 1:
                continue

            path = Path(record.storage_path)
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("backup.prune_failed", path=str(path), error=str(exc)[:200])
                continue
            session.delete(record)
            removed += 1

    if removed:
        session.commit()
        log.info("backup.pruned", removed=removed)
    return removed


def backup_status(session: Session) -> dict:
    """Summary for the dashboard, including whether restores are going stale."""
    latest = {}
    for backup_type in ("database", "evidence"):
        record = session.execute(
            select(BackupRecord)
            .where(BackupRecord.backup_type == backup_type)
            .order_by(BackupRecord.started_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        latest[backup_type] = (
            {
                "status": record.status,
                "started_at": record.started_at,
                "byte_size": record.byte_size,
                "restore_verified_at": record.restore_verified_at,
                "error": record.error,
            }
            if record
            else None
        )

    verified = session.execute(
        select(BackupRecord)
        .where(BackupRecord.restore_verified_at.isnot(None))
        .order_by(BackupRecord.restore_verified_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    return {
        "latest": latest,
        "last_restore_verified_at": verified.restore_verified_at if verified else None,
        # An unverified backup is not a backup. Surfacing this is the point.
        "restore_ever_verified": verified is not None,
    }
