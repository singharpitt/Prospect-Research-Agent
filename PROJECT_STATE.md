# Project State

> **Primary recovery document.** On a fresh session: read this, then
> PROPOSED_FLOW.md, then `git log --oneline -20`, then continue from
> "Next action".

**Last updated:** 2026-08-29
**Phase:** 2 — Slice 1 in progress
**Milestone:** M1 — Slice 1 (Source → discovery → organization → API → UI → tests)
**Verification state:** ⬜ not yet verified

---

## Locked context

| | |
|---|---|
| Repo | `git@github.com:singharpitt/Prospect-Research-Agent.git` |
| Local checkout | `/home/arpit/Prospect-Research-Agent` |
| Backend | Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic (D-001) |
| Frontend | React + Vite + TypeScript (not started) |
| Datastore | PostgreSQL 17, single instance (D-003) |
| Queue | Postgres `SKIP LOCKED` (D-004) |
| Runtime | Docker Compose; db on host port **5434** (D-002) |
| ICP | Global — US, UK, FR, AU, CH, CA; chosen by scraping capacity |
| Primary discovery | ATS/career boards (D-005) |

---

## Completed

- [x] Environment inspected — Ubuntu 26.04, Ryzen 7 4800HS (16 threads), 22 GiB RAM, 249 GB free
- [x] Repo cloned; `.gitignore` + `.env.example`; `.env` generated and confirmed git-ignored
- [x] Docker Compose stack (db / api / worker) with RAM+CPU limits per spec §7
- [x] Backend image builds; all 25 dependencies import cleanly
- [x] Data model — 21 tables covering organizations, evidence, buyers, ops
- [x] Alembic wired; initial migration applied; `pg_trgm` + trigram indexes live
- [x] `PROPOSED_FLOW.md`, `DECISIONS.md` (D-001…D-007)

- [x] Normalization primitives + blocking keys (304 tests)
- [x] PostgreSQL job queue — priority, leases, reaper, dedup (20 tests)
- [x] Safe HTTP client — SSRF guard, IP pinning, robots, per-host rate limits (76 tests)
- [x] Evidence store + trust-weighted attribute resolution (23 tests)
- [x] Source adapter framework + Greenhouse ATS adapter (verified live)
- [x] Domain inference from posting content (D-010)

## In progress

- [ ] **M1 / Slice 1** — entity resolution → ICP → API → UI

## Not started

- [ ] Entity resolution engine
- [ ] Worker runner + pipeline handlers
- [ ] ICP scoring engine
- [ ] Buyer discovery (site team pages, Companies House officers, SEC EDGAR)
- [ ] Email waterfall (syntax → DNS → MX → role → catch-all)
- [ ] Freshness / dormancy / priority scheduler
- [ ] REST API + export
- [ ] Operator UI
- [ ] Observability (metrics, health, dashboards)
- [ ] Security review pass
- [ ] Backup + verified restore
- [ ] Final Opus review gate

## Active blockers

None.

## Known defects

None recorded yet.

## Technical debt

| Item | Why deferred | Trigger to fix |
|---|---|---|
| Host runs two other Postgres containers (SkillForge, sehatcall) consuming RAM | Not this project's concern | If memory pressure appears during load tests |

---

## Next action

1. `app/core/resolution.py` — conservative entity resolution (blocking → score → merge)
2. `app/core/icp.py` — configurable ICP scoring
3. `app/workers/` — worker runner + pipeline handlers wiring the job types
4. `app/api/` — organizations, prospects, evidence, health endpoints
5. `frontend/` — operator UI, prospect table first
6. Opus review gate for M1
