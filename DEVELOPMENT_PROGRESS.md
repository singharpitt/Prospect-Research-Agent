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

---

## Acquisition rate audit — diagnosis only, no code changed

`ACQUISITION_RATE_AUDIT.md`. Requested question: why has the system produced only
~10 accepted prospects? No feature work; no production behaviour altered; the
database is byte-identical before and after (143 orgs / 1,698 documents / 176
people / 10 accepted).

**Required vs current.**

| | Required (50k/mo) | Current | Gap |
|---|---|---|---|
| accepted/day | 1,667 | **1.38** | **1,208×** |
| useful/day | 1,667 | 21.4 | 78× |
| accepted/**fetch** | ≥0.33 | **0.0059** | 56× |
| fetches/hour | 761 (useful) / ~11,750 (accepted) | peak 198 | 3.8× / 59× |

**Where the volume disappears.** 81 of 143 organizations (57%) produced zero
buyers, and **60 of those were crawled** — 154 URLs, 37% of the attributed budget,
spent on organizations that yielded no person. Then 166 of 176 buyers (94%) never
obtained a person-level contact. 120 of 130 emails in the database are attached to
no person at all.

**The audit's first draft was substantially wrong, and an independent Opus review
found 10 defects — all confirmed against the database and corrected in place.**
The document retains the original text with corrections marked rather than
silently rewriting itself. The consequential ones:

- Cost was measured per **distinct URL (416)** instead of per **fetch (1,698)**,
  inflating every request figure 4.08× (D-086). This produced a **false
  feasibility verdict** — "186 req/hour, already exceeded" — where the true
  requirement is **761/hour, 3.8× above any rate ever sustained**.
- The source ranking **inverted** on the corrected denominator: `operator_list`
  falls from 1st to 4th, `imprint_scale_de` leads at 0.5631 useful/fetch vs 0.0545.
- Block rate was measured from a table that stores only successes (D-087). True
  rate **0.51%**, with **5 hosts permanently banned** and 28 blocked hosts
  invisible to the original count.
- "0 pending jobs" was read as scheduler health (D-088). Intake is throttled in
  configuration: `source.discover` ran **3 times in 7.25 days**, and
  `dba_directory` discards **557 of 607** records under `"limit": 50`.
- The root cause was generalised from **one company** (D-089). All 21 person-shaped
  unattached addresses belong to Studio Gong; **50 of 68** organizations with
  stored team pages hold zero non-role emails.
- A 42.8× request amplification was dismissed as benign (D-090).

**Corrected conclusion.** The primary bottleneck is **organization intake**, not
the title gate. The title gate is real — Studio Gong pairs 16 of 23 staff
addresses (70%) to a named person in one DOM card, and *Sales-Manager New
Business* Florian Schwantes was discarded — but it binds on a minority of
organizations. **50,000 useful prospects/month is plausible at ~18,000 fetches/day
(4% of ceiling); 50,000 accepted prospects/month is not reachable on this
architecture** at any polite crawl rate.

Recommendation is unthrottle intake first, run the zero-request re-extraction in
parallel because it is free, and **expect it to fail its own 15% kill criterion** —
that failure being the finding. Nothing implemented, as directed.

---

## Execution phase — amplification fixed, intake unthrottled and automated

`REQUEST_AMPLIFICATION_AUDIT.md` and `ACQUISITION_PROGRESS.md`.

**The measured outcome, baseline → now:**

| | Baseline | Now |
|---|---:|---:|
| organizations | 143 | **392** |
| **accepted prospects** | **10** | **28** (2.8×) |
| **useful prospects** | **155** | **331** (2.1×) |
| ramp amplification | 42.8× | **4.12×** |
| hosts banned | 5 | **5 — zero new** |

**Milestone 1 (10 → 25 accepted) achieved at 28.**

**Where the 18,398 requests went.** The fetch layer was correct — one politeness
slot per real request, two call sites. The waste sat above it: the dedup index
covers `pending` only, so a completed job never blocks its own successor, and
`buyer.discover` ran 10–12 times for 25 organizations. Separately, 95 apex hosts
spent 3,442 requests and stored **zero** documents, because each redirects to
`www.` and documents are keyed by final URL. There was no fetch cache anywhere.

**Zero-request extraction check: killed at 2.0% against a 15% criterion** — a
7.5× miss, with 17 of 20 pairs from the single company the earlier audit had
generalised from. Recorded, criterion not relaxed, effort stopped there.

**Intake automation works in practice, not just in code.** After ramps 1 and 2
were driven by hand, the 2-hourly sweep walked the remaining backlog to
`cursor 299/299` unattended.

**The defect worth naming.** Independent review found my amplification guard
structurally incapable of detecting amplification: it divided rows in
`raw_documents` by distinct URLs in the same table, but that table deduplicates,
so fifty fetches of one URL make one row. The ratio was pinned near 1.0 by
construction — "safe" at a real 23×, "safe" at a simulated 10,000×. **My own
test encoded the correct expectation and failed**, and I had not run it before
declaring the phase's safety guard done. It now measures `host_health` request
deltas against snapshots (D-094).

Four further review defects fixed: the cache missed the redirect case it was
built for; truncated documents were served to callers that asked for more; the
cursor advanced past candidates that failed to ingest, losing them permanently;
a never-run source could never bootstrap. Two remain open and recorded (cursor
drift on directory membership change; a >2h discover job can be double-enqueued).

**And one my own tooling caught after the ramps:** Anna Ball's stored phone was
byte-identical to her employer's switchboard — "call reception and ask for Anna"
as a direct line. Fixed at assignment and retroactively, because the
organization's number is chosen *after* the person's (D-095).

1,540 tests passing (was 1,499). 28 invariants: 0 critical, 0 high.

---

## Hardening + checkpoint — both open defects closed

**Defect 1 — cursor drift (L-36 → D-096).** The cursor was an index into a
hash-ordered list. Removing one member shifted every later position by one, so a
resume skipped exactly one member, permanently and silently. Now resumes by
content mark. Proven end-to-end: a test drives the real adapter twice across a
membership change and fails against the old positional resume.

**Defect 2 — overlapping discovery (L-37 → D-097).** Two bugs, one cause. The
dedup index covers `pending` only, so a discover job outliving the 2h sweep was
`running` and suppressed nothing — a concurrent twin would re-walk the window and
re-fetch every member. And `enqueue` uses `ON CONFLICT DO UPDATE`, which returns
the *existing* row's id rather than `None`, so the sweep counted deduplicated
jobs as newly created. The reproduction test caught the second bug, which had not
been reported.

**Intake is now measurable (D-098).** `python -m app.cli intake` reports new
organizations per day and per source. The first run shows exactly what was
invisible before:

```
  2026-08-29   13     2026-09-05  100
  2026-08-30   30     2026-09-07  249

  dba_directory      orgs=98  buyers=213  accepted=18   0.18/org
  operator_list      orgs= 5  buyers= 20  accepted= 5   1.00/org
  imprint_scale_de   orgs=22  buyers= 62  accepted= 4   0.18/org
  greenhouse         orgs= 7  buyers= 30  accepted= 0   0.00/org
```

**Checkpoint verification, all gates:**

| Gate | Result |
|---|---|
| full test suite | **1,550 passing, exit 0** |
| live invariants | 28 checked — 0 critical, 0 high, 1 medium |
| schema drift | 14 tests passing, no drift |
| backup + restore | **VERIFIED** — 392 orgs, 361 people restored at `c4a1f7d9b210` |
| API latency | stats 10 ms · prospects 130 ms · orgs 90 ms · CSV export 60 ms |
| amplification guard | within limit |

`dba_directory` is exhausted at 299/299 and correctly yields nothing on re-run.
Source expansion is now the binding constraint, and it is the next phase.

---

## Source expansion planned — BVDW chosen, 512 verified-new organizations

`SOURCE_EXPANSION_PLAN.md`. Research only; nothing implemented.

**Baseline the new source must beat:** **0.00638 accepted/request**, from the
2,820 real HTTP requests the three DBA ramps spent. Denominators are
`host_health` requests, never distinct URLs (D-086).

**Candidates were verified, not assumed.** Each directory and its `robots.txt`
were fetched with the crawler's own user agent. Five are usable (BVDW, IPA,
Verband der Agenturen, eco, ASW); seven were ruled out and recorded so they are
not retried — GWA is JS/AJAX-only, DMA and PRCA return 403 behind Cloudflare,
techUK is JS-only, DDV disallows ClaudeBot by name, and ADC/CCA/BDÜ list
individuals rather than companies.

**GWA is the case worth remembering:** it rendered fine under an AI fetch tool
and returns an Alpine.js shell with no member list to plain HTTP. A source is
verified only by the fetch the crawler actually makes.

**BVDW chosen** on measurements taken here: HTTP 200, `robots.txt` `Disallow:`
blank, **562 member domains in raw server-rendered HTML from a single fetch**,
and **512 not already in the corpus** after diffing all 337 held domains. It is
also the only candidate already measured — the earlier 50-member pilot is
`imprint_scale_de` at 2.80 buyers/org and 2.66 useful/org, the densest class we
have. Every other candidate needs a profile-page hop per member before crawling.

Recorded against it, before the pilot: unfiltered BVDW previously measured 0.42
useful/request against the high band's 0.77. The source is good; the selection
was not. The priority score (D-084) is applied for exactly that reason.

**Pilot:** 100 organizations in two ramps of 50, ~1,130 requests, kill criteria
fixed in advance — below 0.00638 accepted/request, any false attribution, any
critical invariant, fewer than 50 of 100 qualifying, >5% blocks or any new ban,
or amplification above 5.0×.

**Adapter generalised (D-099).** `parse_directory` now takes CSS selectors so a
second association is configuration rather than a forked parser. Default
selectors are the DBA's, so nothing existing changed — proven by a test that
parses the DBA fixture with no selectors, and another showing the declared
selectors genuinely do not match DBA markup. Seven tests including negative
attribution: sponsors, the platform vendor and the association's own site must
never become members.

1,557 tests passing.
