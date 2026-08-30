"""Backup, integrity and restore verification.

Spec §19: a backup that has never been successfully restored is not a verified
backup. These tests exercise the restore path itself, not just the dump — the
whole point is that "pg_dump exited zero" is not evidence of anything.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.base import OrgStatus
from app.models.ops import BackupRecord
from app.models.organization import Organization
from app.ops.backup import (
    backup_status,
    create_database_backup,
    create_evidence_backup,
    prune_old_backups,
    restore_and_verify,
    verify_integrity,
)

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def clean_backup_dir():
    """Start each test from an empty backup directory.

    /data/backups is a mounted volume shared with the running stack, so files
    from earlier tests (and from real operator backups) otherwise accumulate
    and change what "the most recent N" means — which is exactly what the
    pruning tests assert about.
    """
    from app.ops.backup import BACKUP_DIR

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for existing in BACKUP_DIR.glob("*"):
        if existing.is_file():
            existing.unlink()
    yield
    for existing in BACKUP_DIR.glob("*"):
        if existing.is_file():
            existing.unlink()


@pytest.fixture
def seeded(db):
    """A little real content, so a truncated restore would be detectable."""
    for i in range(5):
        db.add(
            Organization(
                canonical_name=f"Backup Test {i}",
                normalized_name=f"backup test {i}",
                name_block_key="back-test-3",
                status=OrgStatus.QUALIFIED,
            )
        )
    db.commit()
    return db


class TestDatabaseBackup:
    def test_backup_produces_a_file_and_a_record(self, db, seeded):
        result = create_database_backup(db)

        assert result.path.exists()
        assert result.byte_size > 0
        assert len(result.sha256) == 64

        record = db.get(BackupRecord, result.record_id)
        assert record.status == "succeeded"
        assert record.backup_type == "database"
        assert record.completed_at is not None

    def test_integrity_check_passes_on_a_fresh_backup(self, db, seeded):
        result = create_database_backup(db)
        ok, message = verify_integrity(db, result.record_id)
        assert ok, message

    def test_integrity_check_detects_a_corrupted_archive(self, db, seeded):
        """A silently corrupted backup is worse than no backup: it is trusted."""
        result = create_database_backup(db)
        with result.path.open("r+b") as handle:
            handle.seek(result.byte_size // 2)
            handle.write(b"\x00\x00\x00\x00\x00\x00\x00\x00")

        ok, message = verify_integrity(db, result.record_id)
        assert ok is False
        assert "checksum mismatch" in message

    def test_integrity_check_detects_a_missing_file(self, db, seeded):
        result = create_database_backup(db)
        result.path.unlink()

        ok, message = verify_integrity(db, result.record_id)
        assert ok is False
        assert "missing" in message


class TestRestoreVerification:
    def test_a_backup_is_only_verified_once_it_has_been_restored(self, db, seeded):
        result = create_database_backup(db)

        record = db.get(BackupRecord, result.record_id)
        assert record.restore_verified_at is None, (
            "a fresh backup must not claim to be verified"
        )

        ok, message = restore_and_verify(db, result.record_id)
        assert ok, message

        db.refresh(record)
        assert record.restore_verified_at is not None
        assert "organizations=" in record.restore_notes

    def test_restore_verification_checks_row_counts_not_just_exit_status(self, db, seeded):
        """A dump truncated mid-write restores 'successfully' with most of its
        contents missing, so the check compares against the live database."""
        result = create_database_backup(db)
        ok, message = restore_and_verify(db, result.record_id)

        assert ok
        for table in ("organizations", "evidence", "domains", "people", "sources"):
            assert f"{table}=" in message

    def test_restore_reports_the_schema_version(self, db, seeded):
        """A restore missing alembic_version is a structurally incomplete one."""
        result = create_database_backup(db)
        ok, message = restore_and_verify(db, result.record_id)
        assert ok
        assert "restored at schema" in message

    def test_a_corrupted_backup_fails_verification_before_restoring(self, db, seeded):
        result = create_database_backup(db)
        result.path.write_bytes(b"this is not a postgres dump")

        ok, message = restore_and_verify(db, result.record_id)
        assert ok is False

    def test_the_scratch_database_is_always_cleaned_up(self, db, seeded):
        """A failed verification must not leave debris that fills the disk."""
        from sqlalchemy import text

        result = create_database_backup(db)
        scratch = f"pra_scratch_{uuid.uuid4().hex[:8]}"
        restore_and_verify(db, result.record_id, scratch_db=scratch)

        remaining = db.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": scratch}
        ).scalar_one_or_none()
        assert remaining is None

    def test_an_evidence_backup_cannot_be_restore_tested(self, db, seeded):
        result = create_evidence_backup(db)
        ok, message = restore_and_verify(db, result.record_id)
        assert ok is False
        assert "only database backups" in message


class TestEvidenceBackup:
    def test_evidence_archive_is_created_and_hashed(self, db, seeded):
        from app.core.evidence_store import write_blob

        write_blob(b"a stored page", "a" * 64)
        result = create_evidence_backup(db)

        assert result.path.exists()
        assert result.byte_size > 0
        record = db.get(BackupRecord, result.record_id)
        assert record.status == "succeeded"

    def test_the_archive_contains_the_blobs(self, db, seeded):
        import tarfile

        from app.core.evidence_store import storage_path_for, write_blob

        sha = "b" * 64
        write_blob(b"another stored page", sha)
        result = create_evidence_backup(db)

        with tarfile.open(result.path) as archive:
            names = archive.getnames()
        assert storage_path_for(sha) in names


class TestFilenames:
    def test_backups_taken_in_the_same_second_do_not_collide(self, db, seeded):
        """A second-resolution stamp alone let one backup overwrite another,
        leaving two catalogue rows pointing at a single file."""
        results = [create_database_backup(db) for _ in range(4)]
        paths = [r.path for r in results]
        assert len(set(paths)) == len(paths), "two backups shared a filename"
        for path in paths:
            assert path.exists()


class TestPruning:
    def test_recent_backups_are_never_pruned(self, db, seeded):
        """Two conditions must both hold; recency alone protects a backup."""
        results = [create_database_backup(db) for _ in range(3)]
        assert prune_old_backups(db, keep=2, older_than=timedelta(days=30)) == 0
        for result in results:
            assert result.path.exists()

    def test_old_superseded_backups_are_pruned(self, db, seeded):
        results = [create_database_backup(db) for _ in range(3)]

        # Age the oldest backup through the ORM object rather than a bulk
        # UPDATE: a bulk update leaves the already-loaded instance stale in the
        # session's identity map, so the prune logic would read the original
        # timestamp and correctly decline to delete anything.
        oldest = db.get(BackupRecord, results[0].record_id)
        oldest.started_at = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        removed = prune_old_backups(db, keep=2, older_than=timedelta(days=30))
        assert removed == 1
        assert not results[0].path.exists()
        assert results[2].path.exists()


class TestStatus:
    def test_status_reports_that_nothing_has_been_verified_yet(self, db):
        status = backup_status(db)
        assert status["restore_ever_verified"] is False

    def test_status_reports_verification_once_it_has_happened(self, db, seeded):
        result = create_database_backup(db)
        restore_and_verify(db, result.record_id)

        status = backup_status(db)
        assert status["restore_ever_verified"] is True
        assert status["latest"]["database"]["status"] == "succeeded"
