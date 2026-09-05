"""Shared test fixtures.

Integration tests run against a **real** PostgreSQL database, not SQLite. The
queue depends on ``FOR UPDATE SKIP LOCKED``, the schema depends on JSONB,
partial unique indexes and ``gen_random_uuid()``, and entity resolution depends
on ``pg_trgm``. A SQLite stand-in would pass while testing none of the
behaviour that actually matters.

The schema is created by running the real Alembic migrations, so every test run
also verifies that migrations apply cleanly to an empty database.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

TEST_DB_NAME = os.environ.get("TEST_POSTGRES_DB", "pra_test")

# Politeness delays are real sleeps. The delay *mechanism* is tested explicitly
# in test_http_fetcher; every other test would just be paying 1.5 s per request
# to re-observe it, so the interval is shortened here rather than disabled —
# leaving it non-zero keeps the reserve/wait path genuinely exercised.
os.environ.setdefault("CRAWL_PER_HOST_MIN_INTERVAL_MS", "20")


def _admin_url() -> str:
    from app.config import get_settings

    s = get_settings()
    return (
        f"postgresql+psycopg://{s.postgres_user}:{s.postgres_password}"
        f"@{s.postgres_host}:{s.postgres_port}/postgres"
    )


def _test_db_url() -> str:
    from app.config import get_settings

    s = get_settings()
    return (
        f"postgresql+psycopg://{s.postgres_user}:{s.postgres_password}"
        f"@{s.postgres_host}:{s.postgres_port}/{TEST_DB_NAME}"
    )


def _postgres_available() -> bool:
    try:
        engine = create_engine(_admin_url(), pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    """Session-scoped engine bound to a freshly migrated test database."""
    if not _postgres_available():
        pytest.skip("PostgreSQL is not reachable; integration tests skipped")

    admin = create_engine(_admin_url(), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        # Drop and recreate so every run starts from a known-empty database.
        conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :db AND pid <> pg_backend_pid()"
            ),
            {"db": TEST_DB_NAME},
        )
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"'))
        conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    admin.dispose()

    # Point the application at the test database, then migrate it.
    os.environ["POSTGRES_DB"] = TEST_DB_NAME
    from app.config import get_settings

    get_settings.cache_clear()

    from alembic import command
    from alembic.config import Config

    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", _test_db_url())
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(_test_db_url(), future=True)
    yield engine
    engine.dispose()


@pytest.fixture
def db(db_engine: Engine) -> Iterator[Session]:
    """Function-scoped session. Every test starts from an empty schema.

    The schema is emptied *before* the test rather than after. Truncating on
    teardown deadlocked: a test taking both `db` and `second_db` has its `db`
    torn down first, and the TRUNCATE then waited for an AccessExclusiveLock
    while `second_db`'s connection still held its transaction open. Neither
    yields, and the failure surfaces far away as a dozen unrelated tests
    failing only in a full run (D-054).

    Cleaning up-front gives the same guarantee -- every test starts empty --
    and removes the ordering requirement entirely, because by the time the next
    test runs every session from the previous one is closed. `_truncate_all`
    additionally sets a lock timeout so a stray holder fails fast and names
    itself rather than hanging the run.
    """
    _truncate_all(db_engine)
    maker = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False, future=True)
    session = maker()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


#: The schema does not change between tests, so the catalogue is read once.
_TABLE_CACHE: list[str] | None = None

#: A deadlock is transient by definition; a genuine lock is not.
_TRUNCATE_ATTEMPTS = 4


def _truncate_all(engine: Engine) -> None:
    """Empty every table between tests.

    TRUNCATE rather than a rollback-per-test: the queue tests need real
    committed rows so that a *second* connection can see and claim them,
    which a transaction-wrapped test cannot provide.
    """
    # The catalogue read happens in its own transaction, before the one that
    # writes. Doing both together took an AccessShareLock and *then* asked for
    # AccessExclusiveLock on the same tables -- a lock upgrade, which deadlocks
    # against any session holding the reverse pair. That is what produced eleven
    # DeadlockDetected failures in a full run while every file passed alone
    # (D-054), and they read exactly like logic regressions.
    global _TABLE_CACHE
    if _TABLE_CACHE is None:
        with engine.connect() as conn:
            _TABLE_CACHE = [
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                    )
                )
            ]

    if not _TABLE_CACHE:
        return

    joined = ", ".join(f'"{t}"' for t in _TABLE_CACHE)
    for attempt in range(_TRUNCATE_ATTEMPTS):
        try:
            with engine.begin() as conn:
                # Fail fast rather than hang: a stray holder should surface as
                # an error naming itself, not as a stalled run.
                conn.execute(text("SET LOCAL lock_timeout = '10s'"))
                conn.execute(text(f"TRUNCATE {joined} RESTART IDENTITY CASCADE"))
            return
        except (DBAPIError, OperationalError):
            # A deadlock is resolved by one side losing and retrying, which is
            # exactly what the loser should do. Re-raise on the last attempt so
            # a real, persistent lock still fails loudly.
            if attempt == _TRUNCATE_ATTEMPTS - 1:
                raise
            time.sleep(0.25 * (attempt + 1))


@pytest.fixture
def second_db(db_engine: Engine) -> Iterator[Session]:
    """A second, independent session -- for testing concurrent claims."""
    maker = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False, future=True)
    session = maker()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def worker_id() -> str:
    return f"test-worker-{uuid.uuid4().hex[:8]}"
