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
| ICP | Global (US, GB, FR, AU, CH, CA…); size is a buyer strategy, not a gate (D-019, superseding D-011) |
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
- [x] ICP scoring (size selects a buyer strategy, not a gate — D-019)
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

## Live state (2026-09-08, measured after the execution phase)

| | |
|---|---:|
| organizations | **392** (317 qualified) |
| buyers | **361** |
| **useful human prospects** | **331** |
| **accepted prospects** | **28** |
| distinct URLs fetched | 1,114 |
| recorded fetches | 2,386 |
| actual HTTP requests | 21,218 |
| **ramp amplification** | **4.12×** (was 42.8×) |
| requests avoided by cache | 226 |
| hosts permanently banned | 5 — **zero new across 3 ramps** |
| live invariants | 28 — 0 critical, 0 high, 1 medium |
| tests | **1,557 passing, 0 failing** |
| `dba_directory` backlog | **exhausted, 299/299** |

**Milestone 1 (10 → 25 accepted): achieved at 28.**

**Intake rate** (`python -m app.cli intake`): 13 → 30 → 100 → **249** organizations
per active day. `dba_directory` is the top-yielding source at 18 accepted from 98
productive organizations (0.18/org); `operator_list` scores 1.00/org but is 5
hand-picked companies, not a repeatable source.

**Checkpoint verified:** 1,550 tests · 28 invariants (0 critical, 0 high) · no
schema drift · backup restore-verified at 392 orgs / 361 people · API 10–130 ms.

Intake is now continuous: `maintenance.source_intake` sweeps every 2 hours,
gated on the amplification guard, and walked the last ramp unattended.

## Acquisition sources measured

**Restated per fetch (D-086).** The figures below were previously computed per
distinct URL, which counted only successful fetches and inflated every ratio.
The ranking inverts on the corrected denominator.

| Source | Orgs | Buyers | Useful | Useful/**fetch** | Verdict |
|---|---:|---:|---:|---:|---|
| **imprint_scale_de** | 50 | 62 | 58 | **0.5631** | **best measured** — lead widens once corrected |
| imprint_pilot_de | 20 | 36 | 35 | ~0.55 | same class |
| greenhouse | 13 | 30 | 17 | — | enterprise-only, wrong ICP, **0 accepted** |
| dba_directory | 50 | 28 | 27 | — | **capped at 50 of 607 records found** (D-088) |
| operator_list | 10 | 20 | 18 | **0.0545** | hand-built; falls 1st→4th once corrected |

## Known defects / limitations

| Item | Impact | Plan |
|---|---|---|
| **Company size is 5 of 143 (3%)** | The ICP is size-scoped, so every score is computed against an unknown. The single biggest data gap | JSON-LD gives 3; companies do not publish headcount in markup. Needs a registry |
| **5 false attributions remain in the BVDW cohort** | Capitalised noun phrases on non-imprint pages — case-study labels, a product name — plus one real person at the wrong employer. The markup approach that closed the imprint cases does not reach them | Needs person-level corroboration across a company's own pages (D-082) |
| **No zero-cost source of employee counts** | Size is 5 of 143. JSON-LD carries it on 3 of 93; page text is 2–3 real out of 13 matches | Bundesanzeiger filed accounts, unevaluated (D-085) |
| Industry is 3 of 143 | No company in the corpus uses a schema.org business subtype | Left unknown rather than guessed (D-064) |
| ICP is 45/100 ATS-dependent | Ranks every prospect-producing company 23–38 and every barren one 70+ | Separate experiment, deliberately not bundled (D-049) |
| Catch-all domains are not distinguished | Deliberate: no SMTP probing | Stays. Reported as `accept_all`, never `deliverable` |
| Test suite shares a long-lived database | Interrupted runs leave locks that deadlock the next; concurrent runs drop `pra_test` underneath each other (`AdminShutdown`) | D-054 |
| ~~Cursor is positional~~ | **FIXED** — resumes by content mark (D-096) | closed |
| ~~>2h discover double-enqueue~~ | **FIXED** — explicit outstanding-job check; also fixed `enqueue` return-value misuse (D-097) | closed |
| **Lifetime amplification remains 19.05×** | Pre-fix requests are permanent in `host_health`; only the windowed figure is actionable | By design, D-094 |
| **`dba_directory` backlog exhausted** | 299/299. Next source chosen: BVDW, **512 verified-new domains** at one fetch | `SOURCE_EXPANSION_PLAN.md` |
| ~~Intake throttled in configuration~~ | **FIXED** — cursor + 2-hourly sweep; backlog walked to 299/299 unattended | D-092 |
| ~~42.8× request amplification~~ | **FIXED** — 4.12× across three ramps. Cache, redirect reuse, truncation guard | D-091 |
| **5 hosts permanently banned** | kernpunkt.de, personio.de, bitmovin.com, legal.jimdo.com, madebymany.com — each after 5 consecutive 403/429 | D-087 |
| **Person contact is 10 of 176 buyers (5.7%)** | 120 of 130 emails attach to no person. Title gate is real but binds on a minority — 50 of 68 orgs with stored team pages hold zero non-role emails | D-089 |

## Technical debt

| Item | Why deferred | Trigger |
|---|---|---|
| Host runs two other Postgres containers (~RAM) | Not this project's | If load tests show memory pressure |
| No browser rendering for JS-only sites | HTTP-first by design (spec §15) | Only if measured yield loss is material |

---

## Next action

`SOURCE_EXPANSION_PLAN.md` is written and one source class is chosen. **Nothing
implemented yet.**

**Baseline to beat: 0.00638 accepted/request** (2,820 real HTTP requests across
the DBA ramps).

1. **Configure BVDW** as an `association_directory` source — selector-driven
   parsing already exists (D-099), so this is configuration plus a selector set.
2. **Negative attribution tests first**, then verify the parser against captured
   markup with no network.
3. **Ramp 1: 50 organizations**, measure, check kill criteria. Ramp 2 only if it
   passes.
4. Scale to the remaining ~412 only on a strong pass (≥0.0096 accepted/request),
   through the existing cursor and 2-hourly sweep.
5. IPA, eco, Verband der Agenturen and ASW stay documented and unimplemented
   until BVDW is measured.

Milestone 2 is 28 → 100 accepted, via more organizations × better yield per
organization × better contact yield — not by weakening the data model.
