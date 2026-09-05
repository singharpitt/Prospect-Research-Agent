# Project State

> **Primary recovery document.** On a fresh session: read this, then
> PROPOSED_FLOW.md, then `git log --oneline -20`, then continue from
> "Next action".

**Last updated:** 2026-09-06
**Phase:** Acquisition experiments — five sources measured, all bounded
**Verification state:** ⬜ whole-tree independent review not yet run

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

## Live state (2026-09-06, measured)

| | |
|---|---:|
| organizations | 143 (119 qualified) |
| buyers | 176 |
| **useful human prospects** | **155** |
| direct person contacts | 10 |
| distinct URLs fetched | 430 |
| live invariants | 28, no violations |
| tests | **1,499 passing, 0 failing** |
| commits | 47, pushed through `8a794ca` |

**The product's unit of output is a useful human prospect**: a real person, a
credible buyer role, a resolved organization, a verified domain, evidence, and
at least one working contact route — person-level *or* company-level. Direct
personal email is one contactability state, not the definition of success
(D-059).

## Acquisition sources measured

| Source | Orgs | Requests | Buyers | Useful | Useful/req | Verdict |
|---|---:|---:|---:|---:|---:|---|
| imprint_pilot_de | 20 | 59 | 36 | 35 | **0.593** | best measured |
| greenhouse | 13 | 41 | 30 | 17 | 0.415 | enterprise-only, wrong ICP |
| operator_list | 10 | 57 | 20 | 18 | 0.316 | hand-built, not automated |
| imprint_scale_de | 50 | 138 | 62 | 58 | 0.420 | **filter before scaling** (D-084) |
| dba_directory | 50 | 121 | 28 | 27 | 0.223 | keep limited |

## Known defects / limitations

| Item | Impact | Plan |
|---|---|---|
| **Company size is 5 of 143 (3%)** | The ICP is size-scoped, so every score is computed against an unknown. The single biggest data gap | JSON-LD gives 3; companies do not publish headcount in markup. Needs a registry |
| **5 false attributions remain in the BVDW cohort** | Capitalised noun phrases on non-imprint pages — case-study labels, a product name — plus one real person at the wrong employer. The markup approach that closed the imprint cases does not reach them | Needs person-level corroboration across a company's own pages (D-082) |
| **No zero-cost source of employee counts** | Size is 5 of 143. JSON-LD carries it on 3 of 93; page text is 2–3 real out of 13 matches | Bundesanzeiger filed accounts, unevaluated (D-085) |
| Industry is 3 of 143 | No company in the corpus uses a schema.org business subtype | Left unknown rather than guessed (D-064) |
| ICP is 45/100 ATS-dependent | Ranks every prospect-producing company 23–38 and every barren one 70+ | Separate experiment, deliberately not bundled (D-049) |
| Catch-all domains are not distinguished | Deliberate: no SMTP probing | Stays. Reported as `accept_all`, never `deliverable` |
| Test suite shares a long-lived database | Interrupted runs leave locks that deadlock the next | D-054 |

## Technical debt

| Item | Why deferred | Trigger |
|---|---|---|
| Host runs two other Postgres containers (~RAM) | Not this project's | If load tests show memory pressure |
| No browser rendering for JS-only sites | HTTP-first by design (spec §15) | Only if measured yield loss is material |

---

## Next action

1. **Fix the two attribution defects** the BVDW pilot exposed — prepositional
   employers, and German page furniture. Both are narrow and both are measured.
2. **Re-run the BVDW cohort** at zero new requests and compare directly.
3. Company size: the biggest gap, and the one that changes what gets crawled.
4. ICP recalibration, as its own experiment.
5. Evidence archive restore test.
6. Whole-tree independent review, then the V1 gate.
