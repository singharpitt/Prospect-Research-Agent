# Development Progress

One row per feature. **Verified** means an independent review found no material
defect — passing tests alone is not verification (spec §34).

---

## M0 — Foundation

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Repo scaffold, secrets hygiene | `.gitignore`, `.env.example` | ✅ | `git check-ignore` | ⬜ |
| Docker Compose with resource limits | `docker-compose.yml`, `*/Dockerfile` | ✅ | manual build + up | ⬜ |
| Settings, structured logging, DB session | `app/config.py`, `app/logging_setup.py`, `app/db.py` | ✅ | exercised throughout | ⬜ |
| Data model — 21 tables | `app/models/*.py` | ✅ | schema-drift suite | ⬜ |
| Alembic + `pg_trgm` | `alembic/` | ✅ | 11 drift tests | ⬜ |

## M1 — Discovery to qualified organization

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Normalisation + blocking keys | `app/core/normalize.py` | ✅ | 304 | ⬜ |
| Shared geography gazetteer | `app/core/geography.py` | ✅ | covered by adapter tests | ⬜ |
| PostgreSQL job queue | `app/jobq/` | ✅ | 20 | ⬜ |
| SSRF guard + IP pinning | `app/acquisition/ssrf.py` | ✅ | 52 | ⬜ |
| Politeness + robots + host health | `app/acquisition/politeness.py` | ✅ | 18 | ⬜ |
| Safe fetcher | `app/acquisition/http.py` | ✅ | 18 + 6 live | ⬜ |
| Evidence store (hash dedup) | `app/core/evidence_store.py` | ✅ | via pipeline | ⬜ |
| Trust-weighted resolution | `app/core/evidence.py` | ✅ | 23 | ⬜ |
| Source adapter framework | `app/sources/base.py` | ✅ | via adapters | ⬜ |
| Greenhouse ATS adapter | `app/sources/ats/greenhouse.py` | ✅ | 3 live | ⬜ |
| Domain inference (D-010) | `app/core/domain_inference.py` | ✅ | via pipeline | ⬜ |
| Entity resolution | `app/core/resolution.py` | ✅ | 39 | ⬜ |
| ICP scoring, 200-employee ceiling | `app/core/icp.py` | ✅ | 31 | ⬜ |
| Worker runner + handlers | `app/workers/` | ✅ | 7 e2e | ⬜ |
| REST API + CSV export | `app/api/` | ✅ | manual + e2e | ⬜ |
| Operator UI | `frontend/` | ✅ | typecheck + manual | ⬜ |

## M2 — Buyers and contact data

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Buyer taxonomy + size policy | `app/core/buyer.py` | ✅ | 49 | ⬜ |
| People extraction | `app/extraction/people.py` | ✅ | 34 | ⬜ |
| `buyer.discover` handler | `app/workers/handlers/buyers.py` | ✅ | 8 | ⬜ |
| Email waterfall | `app/core/email_validation.py` | ✅ | 8 | ⬜ |
| Email extraction + pattern inference | `app/extraction/emails.py`, `app/workers/handlers/emails.py` | ✅ | 8 | ⬜ |
| Phone + address extraction (D-015) | `app/extraction/contact.py` | ✅ | live-verified | ⬜ |

## M3 — Operations

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Backup + verified restore | `app/ops/backup.py` | ✅ | 16 | ⬜ |
| Schema-drift guard (D-016) | `tests/integration/test_schema_drift.py` | ✅ | 11 | ⬜ |
| Worker liveness healthcheck | `app/workers/runner.py`, compose | ✅ | manual | ⬜ |
| README + operating docs | `README.md` | ✅ | n/a | ⬜ |

## Outstanding

| Item | Why it matters |
|---|---|
| Headcount extraction | The ICP's hard criterion is inferred, not observed |
| SMB-focused discovery | Famous ATS boards are the wrong surface for a ≤200-employee ICP |
| Companies House officers adapter | Free Tier-1 director data for UK companies |
| Security review pass | Not yet run end to end |
| Performance / resource testing | RAM and throughput unmeasured at volume |
| Independent (Opus) review gate | Required before Production V1 can be declared |

**Decisions taken:** D-001…D-017 (see `DECISIONS.md`).

## 2026-09-03 — prospect completeness (zero network requests)

The whole of this phase spent **no network requests**. Everything was recovered
from pages already on disk.

**Reporting.** `missing_contact` was one bucket of sixty. It is now fifty-six
`company_contact_only` and four genuinely empty, with `contactability` tracked
as its own axis. `accepted` was six before and is six after.

**Fields recovered.** Country 2 → 20 organizations. The `locations` table, empty
since the initial schema, now holds eleven rows with city and postcode parsed
from addresses that had been sitting in a free-text column. Descriptions on 37
organizations. Three person surfaces, all correctly attributed.

**Fields deliberately not built.** Company size and industry, both measured and
both rejected — see D-038.

**Surfaced.** `/api/coverage` and `python -m app.cli coverage` report per-field
populated/observed/inferred/stale. The Prospects table now carries person and
company contact points in separate columns, with filters for contactability,
missing fields and staleness. The dashboard shows coverage beside the funnel.

## 2026-09-04 — reliability round

Four verified defects closed, each with the regression test that would have
caught it: the CSV export held a request session across streaming; three
producers enqueued the same work under three dedup keys; `_probe` never returned
None for a non-2xx response so the www fallback was unreachable; and a 503 was
recorded as a success, resetting the failure counter.

Added `python -m app.cli validate` — 22 invariants over a live database, exiting
non-zero on critical or high, each one covered by a test that breaks the rule on
purpose.

## M6 — SMB prospect objective (2026-09-05/06)

The unit of output changed from *accepted prospect with a personal email* to
**useful human prospect**: person, buyer role, organization, verified domain,
evidence, and at least one working contact route at any level (D-059).

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Company eligibility for org attributes | `core/documents.py` | ✅ | 12 | ⬜ |
| Email extraction respects element boundaries | `extraction/emails.py` | ✅ | 17 | ⬜ |
| Association-directory adapter (DBA) | `sources/web/association_directory.py` | ✅ | 23 | ⬜ |
| Personal-site attribution requires a name match | `core/contact_strategies.py` | ✅ | 31 | ⬜ |
| Contactability excludes postal address | `core/prospect.py` | ✅ | 12 | ⬜ |
| Company quoting its own owner | `extraction/people.py` | ✅ | 14 | ⬜ |
| Field labels and prose rejected as people | `extraction/people.py` | ✅ | 12 | ⬜ |
| **JSON-LD company enrichment (0 requests)** | `core/company_jsonld.py` | ✅ | 35 | ⬜ |
| Useful-prospect metric + dashboard | `core/coverage.py`, `pages/Dashboard.tsx` | ✅ | 2 | ⬜ |
| Live invariants 22 → 27 | `ops/validate.py` | ✅ | mutation-tested | ⬜ |

**Measured outcome.** Useful prospects 6 → 133 without acquiring anything: the
records already existed and were being reported as failures. JSON-LD added
`founded_year` 0→15, `headquarters_address` 23→40, `contact_email` 46→49,
`phone` 42→46, at zero request cost.

**Not built, deliberately.** Industry classification beyond schema.org business
subtypes (no company in the corpus publishes one), headcount from page text
(measured wrong — D-038), and `sameAs` as a person's professional URL (it is a
company profile — D-064).

## M7 — German attribution and the zero-request re-measurement (2026-09-06)

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Prepositional employer detection ("of X", "bei X") | `extraction/people.py` | ✅ | 34 | ⬜ |
| German prose and label rejection | `extraction/people.py` | ✅ | 30 | ⬜ |
| Call-to-action link text rejected as a name | `extraction/people.py` | ✅ | 4 | ⬜ |
| Imprint officer path guarded | `workers/handlers/buyers.py` | ✅ | mutation-tested | ⬜ |

**Measured outcome, same 50 organizations, zero new requests:** useful prospects
33 → 50, useful/request 0.239 → 0.362, false attributions 10 → 4,
company-contact coverage 91.3% → 96.2%.

**Still below the source it was scaling** (0.362 vs 0.593), and four false
attributions remain against a criterion of zero. Verdict: keep BVDW limited;
the statutory imprint becomes the preferred organization source with SMB
selection to be designed separately.

## M8 — SMB selection (2026-09-06)

Research and design. **No new source, no new URL, no ICP change.**

| Feature | Files | Status | Tests | Verified |
|---|---|---|---|---|
| Imprint furniture removed by markup | `extraction/imprint.py` | ✅ | 20 | ⬜ |
| Multi-word employer head-noun rule | `extraction/people.py` | ✅ | 21 | ⬜ |
| Acquisition-priority score | `SMB_SELECTION_REVIEW.md` | design only | backtested | ⬜ |

**Measured outcome.** Both remaining German heading classes closed by DOM
context. Multi-word employers now caught — 24 of 24 functions preserved, 9 of 9
employers detected, closing the gap D-078 documented rather than fixed.

**The finding that shapes the next pilot:** BVDW's high-priority subset yields
**2.92 useful prospects per organization, beating the hand-picked cohort's
2.67.** The full membership underperforms only because 37 of 50 fall in the low
band at 0.54. The source is useful; the selection was not.
