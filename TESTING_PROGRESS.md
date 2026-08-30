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

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| P-1 | Sustained crawl for 30 min | worker RSS under its 2 GB limit | | ⬜ |
| P-2 | 100k organizations | prospect list under 300 ms | | ⬜ |
| P-3 | Whole stack idle | total RAM well under 24 GB | | ⬜ |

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
