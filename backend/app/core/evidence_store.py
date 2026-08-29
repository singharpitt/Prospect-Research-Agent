"""Raw-document storage: the bytes behind every extracted fact.

Storing what was fetched -- not just what was parsed out of it -- is the single
biggest lever the platform has on crawl volume (spec §17). When an extractor
improves, the fix is re-running it over stored documents rather than
re-crawling every source, which costs no network, no source load and no
block risk.

Layout
------
``<EVIDENCE_DIR>/<aa>/<bb>/<sha256>.gz`` -- sharded two levels by the content
hash so no directory grows past a few thousand entries. The content hash is
also the deduplication key: refetching an unchanged page bumps ``fetch_count``
instead of writing a second copy, so a monthly refresh of a static site costs
almost nothing.

The path stored in the database is **relative** to ``EVIDENCE_DIR``, so the
store can be moved or mounted elsewhere without rewriting rows.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchResult
from app.config import get_settings
from app.core.normalize import canonical_url, normalize_hostname
from app.logging_setup import get_logger
from app.models.evidence import RawDocument

log = get_logger(__name__)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def storage_path_for(content_sha256: str, *, compressed: bool = True) -> str:
    """Relative, hash-sharded path for a document's bytes."""
    suffix = ".gz" if compressed else ".bin"
    return f"{content_sha256[:2]}/{content_sha256[2:4]}/{content_sha256}{suffix}"


def _absolute(relative_path: str) -> Path:
    return Path(get_settings().evidence_dir) / relative_path


def write_blob(content: bytes, content_sha256: str, *, compress: bool = True) -> str:
    """Write bytes to the store, returning the relative path.

    The write is atomic (temp file plus rename) so a crash mid-write cannot
    leave a truncated file that a later read would silently treat as the real
    document. If the file already exists the write is skipped -- identical
    content hashes to the same path by construction.
    """
    relative = storage_path_for(content_sha256, compressed=compress)
    destination = _absolute(relative)

    if destination.exists():
        return relative

    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = gzip.compress(content, compresslevel=6) if compress else content

    fd, temp_path = tempfile.mkstemp(dir=destination.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, destination)
    except BaseException:
        Path(temp_path).unlink(missing_ok=True)
        raise

    return relative


def read_blob(relative_path: str, *, compressed: bool | None = None) -> bytes:
    """Read a stored document's bytes back."""
    path = _absolute(relative_path)
    if not path.exists():
        raise FileNotFoundError(f"evidence blob missing: {relative_path}")
    if compressed is None:
        compressed = path.suffix == ".gz"
    data = path.read_bytes()
    return gzip.decompress(data) if compressed else data


def read_document(document: RawDocument) -> bytes:
    return read_blob(document.storage_path, compressed=document.is_compressed)


def store_fetch_result(
    session: Session,
    result: FetchResult,
    *,
    source_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
) -> RawDocument:
    """Persist a fetch, deduplicating by (URL, content).

    Returns the existing row when the same URL has already been stored with
    identical bytes, having bumped its counters -- so callers can treat this as
    idempotent and a replayed job cannot inflate the store.
    """
    settings = get_settings()
    now = datetime.now(timezone.utc)

    url_canonical = canonical_url(result.final_url) or result.final_url
    url_sha = sha256_hex(url_canonical)
    content_sha = sha256_hex(result.content)

    existing = session.execute(
        select(RawDocument).where(
            RawDocument.url_sha256 == url_sha,
            RawDocument.content_sha256 == content_sha,
        )
    ).scalar_one_or_none()

    if existing is not None:
        existing.fetch_count += 1
        existing.last_seen_at = now
        # Attach the organization if it was unknown at first fetch.
        if organization_id is not None and existing.organization_id is None:
            existing.organization_id = organization_id
        log.debug("evidence.document_unchanged", url=url_canonical, sha=content_sha[:12])
        return existing

    relative = write_blob(result.content, content_sha, compress=settings.evidence_compress)

    document = RawDocument(
        source_id=source_id,
        organization_id=organization_id,
        url=result.url[:8000],
        url_canonical=url_canonical[:8000],
        url_sha256=url_sha,
        hostname=normalize_hostname(result.hostname) or result.hostname[:255],
        http_status=result.status_code,
        content_type=(result.content_type or "")[:128] or None,
        content_sha256=content_sha,
        byte_size=len(result.content),
        storage_path=relative,
        is_compressed=settings.evidence_compress,
        fetched_at=now,
        last_seen_at=now,
        fetch_count=1,
        response_meta={
            "redirect_chain": result.redirect_chain[:10],
            "final_url": result.final_url[:2000],
            "elapsed_ms": round(result.elapsed_ms, 2),
            "truncated": result.truncated,
            # A small, deliberately chosen subset -- storing every header would
            # bloat the row and risk persisting cookies or auth material.
            "headers": {
                k: v[:500]
                for k, v in result.headers.items()
                if k in {"content-type", "last-modified", "etag", "server", "content-length"}
            },
        },
        retention_state="hot",
    )
    session.add(document)
    session.flush()

    log.info(
        "evidence.document_stored",
        url=url_canonical, sha=content_sha[:12],
        bytes=len(result.content), status=result.status_code,
    )
    return document


def store_synthetic_document(
    session: Session,
    *,
    url: str,
    content: bytes,
    content_type: str,
    source_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    http_status: int = 200,
) -> RawDocument:
    """Store bytes that did not come from :func:`fetch`.

    Used for API responses assembled from paginated calls, where the logical
    document has no single URL of its own. Provenance still requires the bytes
    the extractor actually saw to be recoverable.
    """
    result = FetchResult(
        url=url,
        final_url=url,
        status_code=http_status,
        content=content,
        headers={"content-type": content_type},
        content_type=content_type,
        elapsed_ms=0.0,
        hostname=normalize_hostname(url) or "",
    )
    return store_fetch_result(
        session, result, source_id=source_id, organization_id=organization_id
    )


def store_stats(session: Session) -> dict[str, int]:
    """Counters for the dashboard and retention planning."""
    from sqlalchemy import func

    row = session.execute(
        select(
            func.count(RawDocument.id),
            func.coalesce(func.sum(RawDocument.byte_size), 0),
            func.coalesce(func.sum(RawDocument.fetch_count), 0),
        )
    ).one()
    documents, raw_bytes, fetches = row
    return {
        "documents": int(documents),
        "raw_bytes": int(raw_bytes),
        "total_fetches": int(fetches),
        # Refetches that cost storage nothing because the content was unchanged.
        "deduplicated_fetches": int(fetches) - int(documents),
    }
