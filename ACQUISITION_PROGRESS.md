# ACQUISITION PROGRESS

Ramp-by-ramp record of the execution phase. Every figure is a live measurement
taken before and after the ramp, not an estimate.

---

## BASELINE (2026-09-08, before any change)

| Measure | Value |
|---|---:|
| organizations | 143 |
| qualified | 119 |
| buyers | 176 |
| **accepted prospects** | **10** |
| useful prospects | 155 |
| distinct URLs | 430 |
| recorded fetches | 1,698 |
| **actual HTTP requests** | **18,398** |
| **amplification** | **42.8×** |
| hosts permanently banned | 5 |
| `source.discover` runs | 3 in 7.25 days, all on one day |
| `dba_directory` | 607 records seen → 50 created (`limit: 50`) |

---

## PHASE 1–4 — AMPLIFICATION DIAGNOSED AND FIXED

Full diagnosis in `REQUEST_AMPLIFICATION_AUDIT.md`. Causes, in order of size:

1. **Duplicate job execution.** The dedup index covers `status='pending'` only, so a
   *completed* job never blocks an identical successor. `buyer.discover` ran **10–12 times**
   for 25 organizations; 610 redundant runs of the three network-producing handlers.
2. **www/apex host splitting.** 95 apex hosts spent **3,442 requests and stored zero
   documents** — each 301s to `www.`, and documents are keyed by *final* URL.
3. **No fetch cache at any level.** Every caller hit the network unconditionally.

**Fixes shipped**

| Fix | Where | Test |
|---|---|---|
| Recent-success cache, 6h TTL, `max_age` opt-out | `acquisition/http.py` | 7 regression tests |
| Cache matches requested URL *and* canonical, so redirects reuse | `acquisition/http.py` | `test_redirecting_apex_is_reused` |
| Truncated documents are a miss for a larger request | `acquisition/http.py` | — |
| Never serve non-2xx from cache | `acquisition/http.py` | `test_error_responses_are_never_served_from_cache` |
| `total_cache_hits` counter | `models/ops.py` + migration | `test_cache_hit_is_counted` |
| Amplification metric + `MAX_SAFE_AMPLIFICATION = 5.0` | `ops/amplification.py` | 12 unit tests |
| `python -m app.cli amplification` (exits non-zero above the limit) | `cli.py` | — |
| Domain verification forced to the network (`max_age=None`) | `handlers/domains.py` | `test_max_age_none_forces_the_network` |

**Not weakened:** per-host politeness, the 1500 ms floor, cooldown, permanent-ban logic,
robots behaviour, SSRF protections. A cache hit makes no request and consumes no politeness slot.

---

## PHASE 5 — ZERO-REQUEST EXTRACTION CHECK: **KILLED**

| Measure | Result |
|---|---:|
| relevant stored pages | 199 |
| **pages with a name↔email pair** | **4 (2.0%)** |
| **kill criterion** | **≥15%** |
| pairs found | 20, of which **17 (85%) are one company** |

Failed by 7.5×. Recorded, **criterion not relaxed**, effort stopped. This confirms D-089 by
measurement: Studio Gong is the distribution maximum, not the median.

---

## PHASE 6–7 — INTAKE UNTHROTTLED AND AUTOMATED

`dba_directory`'s `limit: 50` was a per-run *ramp budget* rather than a hard ceiling once a
persistent cursor was added, so each run takes the next window instead of re-walking the first N.
`maintenance.source_intake` sweeps every 2 hours and **refuses to run while amplification is unsafe**.

### Ramp results

| Ramp | New orgs | Requests | New URLs | **Amplification** | Accepted | Useful | Blocks | Bans |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline | — | — | — | 42.8× (lifetime) | 10 | 155 | 94 | 5 |
| **1** (50) | +50 | 600 | 137 | **4.38×** | +4 | +38 | +5 | **0** |
| **2** (100) | +100 | 1,190 | 298 | **3.99×** | +9 | +73 | +15 | **0** |
| **3** (automated, remainder) | +99 | 1,030 | 249 | **4.14×** | +5 | +65 | +12 | **0** |
| **Cumulative** | **+249** | **2,820** | **684** | **4.12×** | **+18** | **+176** | **+32** | **0** |

Ramp 3 ran **without manual intervention** — the sweep enqueued it, walked the backlog to
`cursor 299/299`, and stopped. That is the Phase 7 goal met in practice, not just in code.

### Current state

| Measure | Baseline | Now | Change |
|---|---:|---:|---|
| organizations | 143 | **392** | +174% |
| qualified | 119 | 317 | +166% |
| buyers | 176 | 361 | +105% |
| **accepted prospects** | **10** | **28** | **2.8×** |
| **useful prospects** | **155** | **331** | **2.1×** |
| distinct URLs | 430 | 1,114 | +159% |
| **ramp amplification** | **42.8×** | **4.12×** | **10.4× better** |
| hosts banned | 5 | **5** | **0 new** |

**Milestone 1 (10 → 25 accepted): ACHIEVED at 28.**

---

## PHASE 12 — MILESTONE ARITHMETIC

| Metric | Baseline | Now |
|---|---:|---:|
| accepted/day | 1.38 | measured over ramps, not elapsed days |
| accepted/fetch | 0.0059 | **0.0064** (ramp-only: 18 / 2,820 requests) |
| accepted/request | 0.0005 | **0.0064** |
| useful/fetch | 0.0913 | **0.0624** |
| useful/request | 0.0084 | **0.0624** |

The per-**request** figures improved by ~12× because the denominator is now honest: the same
work no longer costs 42.8 requests per URL.

---

## PHASE 13–14 — DATA QUALITY AND REVIEW

**Independent Opus review found the amplification guard structurally broken**, and it was right.

| # | Defect | Severity | Status |
|---|---|---|---|
| 1 | **The guard could not detect amplification.** It divided rows in `raw_documents` by distinct URLs in the same table — but that table deduplicates on (url, content), so re-fetching one URL 50 times creates **one row**. The ratio was pinned near 1.0 *by construction*: it read "safe" at a real 23× and at a simulated 10,000×. | **CRITICAL** | **Fixed** — now measures `host_health.total_requests` deltas against periodic snapshots (D-094) |
| 2 | Cache missed the redirect case except via a raw string match | HIGH | Fixed |
| 3 | Truncated documents served to callers that asked for more | HIGH | Fixed |
| 4/5 | Cursor advanced past candidates that failed to ingest, losing them permanently | HIGH | Fixed — advances per candidate |
| 7 | A never-run source could never bootstrap | MEDIUM | Fixed — keys on `directory_url` |
| 6 | Positional cursor drifts if directory membership changes | MEDIUM | **Open** — recorded, not yet fixed |
| 8 | Sweep can double-enqueue a `source.discover` running over 2h | MEDIUM | **Open** — recorded |

**The reviewer's decisive point:** my own test — `test_intake_is_blocked_while_amplification_is_unsafe`
— encoded the correct expectation and **failed**. I had written down the right requirement and
shipped an implementation that did not meet it.

### Defects my own tooling caught

- **CRITICAL, live data:** Anna Ball, Client Services Director, carried `+441179106050` —
  byte-identical to her employer's switchboard. "Call reception and ask for Anna" shipped as a
  direct line. Fixed at the assignment point *and* retroactively, since the organization's number
  can be chosen after the person's (D-095). 2 regression tests, verified to fail without the fix.
- HTML entities reaching stored titles (`&amp;`), tripping an invariant (D-093).
- `Decimal` not JSON-serialisable, which killed one intake sweep.

### Verification

| Check | Result |
|---|---|
| full test suite | **1,540 passing, exit 0** (was 1,499) |
| live invariants | **28 checked, 0 critical, 0 high** |
| remaining | 1 medium — a genuine dual-role Diageo title, correctly flagged not falsely claimed |
| new bans across all ramps | **0** |

---

## OPEN ITEMS

1. **Defect 6** — the cursor is an index into a hash-ordered list. If directory membership
   changes, positions shift and a member can be skipped. A content-based cursor (resume after
   the last processed domain hash) would be immune.
2. **Defect 8** — a `source.discover` running longer than the 2h sweep interval is `running`,
   not `pending`, so the dedup key does not suppress a second one. This is audit root cause #1
   in a new place.
3. **Lifetime amplification is still 19.05×** because the pre-fix requests are permanent in
   `host_health`. Only the windowed figure is actionable.
4. `dba_directory` backlog is **exhausted at 299/299**. Further growth needs a new source.
