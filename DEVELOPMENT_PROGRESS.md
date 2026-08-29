# Development Progress

One row per feature. "Verified" means an independent review found no material
defect — passing tests alone is not verification (spec §34).

---

## M0 — Foundation

| Feature | Files | Status | Tests | Verified | Commit |
|---|---|---|---|---|---|
| Repo scaffold, `.gitignore`, `.env.example` | `.gitignore`, `.env.example` | ✅ done | n/a | ⬜ | — |
| Docker Compose stack with resource limits | `docker-compose.yml`, `backend/Dockerfile` | ✅ done | manual: build + up | ⬜ | — |
| Settings / structured logging / DB session | `app/config.py`, `app/logging_setup.py`, `app/db.py` | ✅ done | ⬜ pending | ⬜ | — |
| Data model — 21 tables | `app/models/*.py` | ✅ done | ⬜ pending | ⬜ | — |
| Alembic + initial migration + `pg_trgm` | `alembic/`, `alembic/versions/*_initial_schema.py` | ✅ done | manual: upgrade head | ⬜ | — |

**Decisions taken:** D-001 (Python), D-002 (Docker), D-003 (Postgres only),
D-004 (Postgres queue), D-005 (ATS-first discovery), D-006 (VARCHAR enums),
D-007 (soft reversible merges).

---

## M1 — Slice 1: Source → discovery → organization → API → UI

| Feature | Files | Status | Tests | Verified | Commit |
|---|---|---|---|---|---|
| Normalization + blocking keys | `app/core/normalize.py` | ⬜ todo | | | |
| Postgres job queue | `app/jobq/` | ⬜ todo | | | |
| Safe HTTP client | `app/acquisition/http.py` | ⬜ todo | | | |
| Evidence store | `app/core/evidence_store.py` | ⬜ todo | | | |
| Greenhouse ATS adapter | `app/sources/ats/greenhouse.py` | ⬜ todo | | | |
| Entity resolution | `app/core/resolution.py` | ⬜ todo | | | |
| Organizations API | `app/api/organizations.py` | ⬜ todo | | | |
| Prospect table UI | `frontend/` | ⬜ todo | | | |
