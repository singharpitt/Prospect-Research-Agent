# Testing Progress

Testing is continuous, not a final phase (spec §31). Every row needs an
observed **actual** result — "should work" is not a result.

`✅ pass` · `❌ fail` · `⬜ not run`

---

## Software tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| S-1 | Backend image builds, all deps import | clean import | verified in container | ✅ |
| S-2 | `alembic upgrade head` on an empty DB | full schema | 22 relations | ✅ |
| S-3 | `gen_random_uuid()` without pgcrypto | returns a UUID | returns one | ✅ |
| S-4 | Models and migrations agree | `alembic check` clean | no operations detected | ✅ |
| S-5 | Normalisation is idempotent and total | `f(f(x))==f(x)`, never raises | 304 tests | ✅ |
| S-6 | Queue claim is exclusive under concurrency | no job claimed twice | disjoint claims | ✅ |
| S-7 | Frontend typechecks | `tsc --noEmit` clean | clean | ✅ |

## System tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Y-1 | Worker killed mid-job | lease expires, job reclaimed | reaper reclaims | ✅ |
| Y-2 | Duplicate enqueue while outstanding | no-op via `dedup_key` | second returns None | ✅ |
| Y-3 | Handler replayed after success | no duplicate rows or evidence | idempotent | ✅ |
| Y-4 | Unknown job type (stale worker) | retried, not killed | retries with backoff | ✅ |
| Y-5 | Worker process crash-looping | container reports unhealthy | liveness file drives healthcheck | ✅ |
| Y-6 | DB restart under load | pool recovers | `pool_pre_ping` | ⬜ |

## Data-quality tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Q-1 | Two spellings of one company | merged, decision logged | merged with score | ✅ |
| Q-2 | Parent and subsidiary, similar names | **kept separate** | vetoed as corporate relatives | ✅ |
| Q-3 | Same registration number on two orgs | rejected | unique constraint blocks it | ✅ |
| Q-4 | Conflicting values from two sources | both retained, state conflicted | both marked conflicted | ✅ |
| Q-5 | Source re-run | no duplicate evidence | `observation_count` increments | ✅ |
| Q-6 | Non-buyer title ("Software Engineer") | no person row | filtered | ✅ |
| Q-7 | "Executive Assistant to the CEO" | not a buyer | disqualified | ✅ |
| Q-8 | "Former President and CFO of Nielsen" | not a buyer | disqualified on full title | ✅ |
| Q-9 | "Senior Product Owner" | not a business owner | non-buyer | ✅ |
| Q-10 | "VP Engineering, CIO and Co-founder" | Tier 1 | most senior segment wins | ✅ |
| Q-11 | Vendor domain linked from every posting | not the company's domain | name corroboration rejects it | ✅ |
| Q-12 | Company registration number in a footer | not a phone number | context guard rejects it | ✅ |
| Q-13 | Catch-all mail domain | `accept_all`, never `deliverable` | distinct status | ✅ |
| Q-14 | Trigram indexes present | all three exist | verified | ✅ |
| Q-15 | Timestamp defaults are `now()` | expression, not a literal | verified on 6 columns | ✅ |

## Security tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| X-1 | Fetch `http://169.254.169.254/` | blocked | SSRF guard blocks | ✅ |
| X-2 | Public URL redirecting to `127.0.0.1` | blocked at the hop | blocked | ✅ |
| X-3 | Hostname resolving to a private address | blocked | blocked | ✅ |
| X-4 | IPv4-mapped IPv6 loopback | blocked | blocked | ✅ |
| X-5 | Non-web port (Redis, SSH) | rejected | rejected | ✅ |
| X-6 | Export endpoint without a token | 401 | 401 | ✅ |
| X-7 | Invalid bearer token | 401 | 401 | ✅ |
| X-8 | `.env` staged for commit | ignored | `git check-ignore` confirms | ✅ |
| X-9 | 100 MB response body | truncated at the cap | truncated | ✅ |
| X-10 | Full dependency and injection audit | no findings | | ⬜ |

## Reliability tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| R-1 | Backup integrity after corruption | detected | checksum mismatch reported | ✅ |
| R-2 | Backup restores into a scratch DB | row counts match live | verified | ✅ |
| R-3 | Truncated dump | rejected | row-count check catches it | ✅ |
| R-4 | Scratch DB cleaned up after failure | dropped | dropped | ✅ |
| R-5 | Pruning never removes recent backups | kept | kept | ✅ |

## Performance / resource tests

Measured 2026-08-30 against a synthetic dataset of **200,038 prospects /
40,023 organizations / 200,038 people** (277 MB), on the 24 GB dev machine.

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| P-1 | Whole stack idle | well under the 24 GB ceiling | 567 MiB across four containers | ✅ |
| P-2 | Prospect list, 200k rows | < 300 ms | 132 ms | ✅ |
| P-3 | Filtered + sorted list (status, country, tier, confidence) | < 300 ms | 134 ms | ✅ |
| P-4 | Deep pagination (offset 150,000) | < 500 ms | 278 ms | ✅ |
| P-5 | Dashboard `/api/stats` | < 300 ms | 127 ms | ✅ |
| P-6 | Organization list, 40k rows | < 300 ms | 267 ms | ✅ |
| P-7 | Free-text search, selective term | index-backed, not a scan | BitmapOr over four trigram indexes, **0.19 ms** | ✅ |
| P-8 | Peak RAM under 200k rows | each container inside its limit | db 463 MiB / 2 GB; api 111 MiB / 1.5 GB; worker 91 MiB / 2 GB | ✅ |
| P-9 | Sustained crawl for 30 min | worker RSS stays inside its limit | | ⬜ |

**Note on P-7.** An initial measurement showed 836 ms and looked like a missing
index. It was a benchmark artefact: every synthetic row carried near-identical
text, so any search term matched a large fraction of the table and the planner
correctly preferred a sequential scan. `EXPLAIN ANALYZE` on a selective term
confirms the trigram indexes are used. The indexes were added regardless — the
original query had no index support at all, and real data is selective.

## Live-network tests

| # | Scenario | Result |
|---|---|---|
| L-1 | IP-pinned HTTPS passes TLS verification | ✅ |
| L-2 | Politeness delay actually applied | ✅ |
| L-3 | Greenhouse adapter against the live API | ✅ |
| L-4 | Full pipeline over 13 real companies | ✅ (11 domains resolved, 14 buyers) |

## Opus review gates

| Milestone | Reviewed | Defects | Fixed | Re-reviewed |
|---|---|---|---|---|
| M0 Foundation | ⬜ | — | — | ⬜ |
| M1 Discovery | ⬜ | — | — | ⬜ |
| M2 Buyers | ⬜ | — | — | ⬜ |
| M3 Operations | ⬜ | — | — | ⬜ |

## 2026-09-03 — prospect completeness

**1016 passing, 0 failing.** New coverage:

| Area | File | What it protects |
|---|---|---|
| Country inference | `tests/unit/test_country_inference.py` | E.164, ccTLD and address signals; the phone signal is measured wrong 3-in-9 and must never set the field alone |
| Organization enrichment | `tests/unit/test_org_enrichment.py` | City from stripped addresses; country-aware postcode length; a press headline is not a place; a description is never an industry |
| Person surfaces | `tests/dataquality/test_surfaces.py` | A surname is not a search term; person-page vs proximity; every surface states why; prose is not an address |
| Field coverage | `tests/integration/test_coverage.py` | Completeness, contactability and confidence stay separate; a role mailbox on a person row is still not a person email |
| Contact queue | `tests/integration/test_contact_queue.py` | The work queue, and that a company mailbox never appears as the person's |
| Acceptance | `tests/dataquality/test_prospect_acceptance.py` | `company_contact_only` vs `missing_contact`, and that neither is ever `accepted` |

**Regressions caught by the database rather than by tests:** the prospect
reachability CHECK constraint rejected an accepted prospect whose email foreign
key was null, which is the invariant working — a denormalised string copy is not
a contact.

## 2026-09-04 — reliability round

**1103 passing, 0 failing.** 22 live invariants, no violations.

| Area | File | What it protects |
|---|---|---|
| Domain fallback | `tests/integration/test_domain_fallback.py` | A 404 at the apex reaches the www probe; established is not the same as reachable |
| Transient failures | `tests/integration/test_http_fetcher.py` | success → 503 → 503 → success; every 5xx counts as a failure; a 200 still clears state |
| Live invariants | `tests/integration/test_validate.py` | Each of the 22 checks is proved by constructing the state it exists to catch |
| API contract | `tests/integration/test_api_contract.py` | Every UI endpoint's status, content type and schema; 404 is JSON not HTML; empty is distinguishable from broken |
| Frontend agreement | `tests/integration/test_api_contract.py` | Every path the frontend fetches is a route the API publishes, and lies under the proxied prefix |
| Export | `tests/integration/test_export.py` | Chunked streaming holds no session across the response |

**The scanner guard.** `test_the_scanner_actually_finds_something` exists
because the two tests above it would both pass if the pattern stopped matching.
