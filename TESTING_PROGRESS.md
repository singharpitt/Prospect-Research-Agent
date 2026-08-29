# Testing Progress

Testing is continuous, not a final phase (spec §31). Every row needs an
observed **actual** result — "should work" is not a result.

---

## Legend

`✅ pass` · `❌ fail` · `⬜ not run` · `🔁 retest pending`

---

## Software tests

| # | Category | Scenario | Expected | Actual | Result |
|---|---|---|---|---|---|
| S-1 | build | Backend image builds and all deps import | clean import of 13 core packages | verified in container: fastapi 0.115.6, sqlalchemy 2.0.37, psycopg 3.2.4, httpx 0.28.1, trafilatura 2.0.0, rapidfuzz 3.11.0 | ✅ pass |
| S-2 | schema | `alembic upgrade head` on empty DB | 21 tables + alembic_version | 22 relations created | ✅ pass |
| S-3 | schema | `gen_random_uuid()` available without pgcrypto | returns a UUID | returned `2f55fd06-…` | ✅ pass |
| S-4 | schema | `alembic downgrade base` then `upgrade head` | round-trips cleanly | | ⬜ not run |
| S-5 | unit | Name normalization is idempotent and legal-suffix aware | `f(f(x)) == f(x)` | | ⬜ not run |
| S-6 | unit | Queue claim is exclusive under concurrency | no job claimed twice | | ⬜ not run |

## System tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Y-1 | Worker killed mid-job | lease expires, job reclaimed, no duplicate side effects | | ⬜ not run |
| Y-2 | Duplicate enqueue while job outstanding | second enqueue is a no-op (`dedup_key`) | | ⬜ not run |
| Y-3 | DB restarts under load | pool recovers via `pool_pre_ping` | | ⬜ not run |

## Data-quality tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Q-1 | Two spellings of one company | merged, decision logged with score | | ⬜ not run |
| Q-2 | Parent and subsidiary with similar names | **kept separate**, linked by edge | | ⬜ not run |
| Q-3 | Same registration number on two orgs | unique constraint blocks it | | ⬜ not run |
| Q-4 | Conflicting employee counts from two sources | both evidence rows retained, state = conflicted | | ⬜ not run |
| Q-5 | Re-running the same source twice | idempotent — no duplicate evidence rows | | ⬜ not run |
| Q-6 | Non-buyer title (e.g. "Software Engineer") | rejected, no person row | | ⬜ not run |

## Security tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| X-1 | Fetch `http://169.254.169.254/` | blocked by SSRF guard | | ⬜ not run |
| X-2 | Public URL redirecting to `127.0.0.1` | blocked at the redirect hop | | ⬜ not run |
| X-3 | SQL metacharacters in a search filter | parameterised, no injection | | ⬜ not run |
| X-4 | Export endpoint without bearer token | 401 | | ⬜ not run |
| X-5 | `.env` staged for commit | blocked by `.gitignore` | `git check-ignore` confirms `.env` ignored | ✅ pass |
| X-6 | 100 MB response body | truncated at 5 MB cap | | ⬜ not run |

## Performance / resource tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| P-1 | Sustained crawl for 30 min | worker RSS stays under its 2 GB limit | | ⬜ not run |
| P-2 | 100k organizations in table | prospect list query < 300 ms | | ⬜ not run |
| P-3 | Whole stack idle | total RAM well under the 24 GB ceiling | | ⬜ not run |

## Opus review gates

| Milestone | Reviewed | Defects found | Fixed | Re-reviewed |
|---|---|---|---|---|
| M0 Foundation | ⬜ | — | — | ⬜ |
| M1 Slice 1 | ⬜ | — | — | ⬜ |
