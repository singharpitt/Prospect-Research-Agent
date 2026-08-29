# Project State

> **Primary recovery document.** On a fresh session: read this, then
> PROPOSED_FLOW.md, then `git log --oneline -20`, then continue from
> "Next action".

**Last updated:** 2026-08-29
**Phase:** 2 — Slice 2 (buyers and contact data)
**Verification state:** ⬜ M1 and M2 not yet through the independent review gate

---

## Locked context

| | |
|---|---|
| Repo | `git@github.com:singharpitt/Prospect-Research-Agent.git` |
| Local checkout | `/home/arpit/Prospect-Research-Agent` |
| Backend | Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic (D-001) |
| Frontend | React + Vite + TypeScript, dense operator UI |
| Datastore | PostgreSQL 17, single instance (D-003) |
| Queue | Postgres `SKIP LOCKED` (D-004) |
| Runtime | Docker Compose — db **5434**, api **8000**, ui **5173** |
| ICP | Global (US, GB, FR, AU, CH, CA…), **≤200 employees** (D-011) |
| Primary discovery | ATS/career boards (D-005) |
| Buyer source | The company's own website (spec §24/§25) |

### Run it

```bash
docker compose up -d                 # db, api, worker, ui
docker compose run --rm api python -m app.cli seed
docker compose run --rm api python -m app.cli run greenhouse
docker compose run --rm api python -m app.cli stats
```
UI at http://localhost:5173 · API docs at http://localhost:8000/docs

---

## Completed

**Foundation**
- [x] Containerised stack with memory/CPU limits; 21-table schema; Alembic
- [x] Normalisation primitives, blocking keys, shared geography gazetteer
- [x] PostgreSQL job queue — priority, leases, reaper, dedup
- [x] SSRF-guarded, IP-pinned, rate-limited HTTP fetcher with robots + host health
- [x] Evidence store (content-hash dedup) and trust-weighted attribute resolution

**Slice 1 — discovery to qualified organization**
- [x] Source adapter framework; Greenhouse ATS adapter (verified live)
- [x] Domain inference from posting content, verification, name corroboration
- [x] Conservative entity resolution with vetoes and reversible merges
- [x] ICP scoring with the 200-employee ceiling
- [x] Worker runner, pipeline handlers, REST API, CSV export
- [x] Operator UI — prospects table, evidence detail, sources, crawl health, data quality

**Slice 2 — buyers and contact data**
- [x] Buyer taxonomy: tiers, functions, disqualifiers, registry-vs-website context
- [x] Company-size buyer policy (spec §25)
- [x] Team-page people extraction (JSON-LD, DOM proximity, inline prose)
- [x] `buyer.discover` handler wired into the pipeline
- [x] Free email waterfall — syntax, DNS, MX, role, disposable, catch-all
- [x] Address-pattern inference from observed addresses, applied to known buyers

## In progress

- [ ] Live validation of buyer discovery against real company sites

## Not started

- [ ] Headcount extraction — the ICP's gating criterion is still inferred, not observed
- [ ] SMB-focused discovery: ATS token discovery via Common Crawl / Certificate Transparency
- [ ] UK Companies House officers adapter (free Tier-1 director data)
- [ ] Freshness/dormancy tuning under real volume
- [ ] Backup + verified restore
- [ ] Security review pass
- [ ] Performance/resource testing at volume
- [ ] Final Opus review gate

## Active blockers

None.

## Known defects / limitations

| Item | Impact | Plan |
|---|---|---|
| Headcount is inferred from open-role counts, not observed | The ICP's hard criterion is unverified; the proxy is weak both ways | Extract headcount from company site / registries (next) |
| Seed board tokens are large, famous companies | 12 of 13 fail the ≤200 ceiling — correct, but the seed is unrepresentative | SMB-focused ATS token discovery |
| Catch-all domains are not distinguished | Deliberate: no SMTP probing (spec §26, D-014 rationale) | Stays. Reported as `accept_all`, never as `deliverable` |

## Technical debt

| Item | Why deferred | Trigger |
|---|---|---|
| Host runs two other Postgres containers (~RAM) | Not this project's | If load tests show memory pressure |
| No browser rendering for JS-only sites | HTTP-first by design (spec §15) | Only if measured yield loss is material |

---

## Next action

1. Live-run buyer discovery and fix what the real web exposes
2. Headcount extraction (the ICP gating criterion)
3. Companies House officers adapter — free Tier-1 buyers for UK
4. Backup + verified restore
5. Security and performance review, then the Opus gate
