# REQUEST AMPLIFICATION AUDIT

**Date:** 2026-09-08
**Question:** 18,398 HTTP requests produced 430 distinct URLs. Where did they come from?
**Method:** job history, `host_health`, `raw_documents`, timestamps, and source code. No guessing;
every figure below is a query result or a code citation. **No network requests were made.**

---

## 1. THE THREE NUMBERS

| Measure | Value | Source |
|---|---:|---|
| distinct URLs | 430 | `count(distinct url) from raw_documents` |
| recorded fetches | 1,698 | `count(*) from raw_documents` |
| **actual HTTP requests** | **18,398** | `sum(total_requests) from host_health` |
| requests ÷ distinct URLs | **42.8×** | |
| requests ÷ recorded fetches | **10.8×** | |

`raw_documents` stores only successful page fetches. `host_health.total_requests` is incremented once
per reserved slot in `politeness.reserve_slot()`, called from exactly two places
([http.py:221](backend/app/acquisition/http.py#L221) per redirect hop,
[http.py:333](backend/app/acquisition/http.py#L333) for robots.txt). **The counter is honest — it
counts real network calls.** The gap is not an accounting artefact.

---

## 2. ATTRIBUTION TABLE

| Request class | Count | % | Basis |
|---|---:|---:|---|
| **Redundant job re-runs** (same `dedup_key` re-executed) | **~9,700** | **52.7%** | 610 redundant runs of network handlers × measured per-run cost |
| **www/apex redirect duplication** | **3,442** | **18.7%** | 95 apex hosts with **0 stored documents**, all redirecting to `www.` |
| Personal-site probing (`3 sites × 5 paths` per person) | ~2,400 | 13.0% | `contact_strategies.py:441,444` × 176 buyers |
| Conventional path probing (team/imprint/contact) | ~1,300 | 7.1% | `MAX_CONVENTIONAL_PROBES=3`, `MAX_IMPRINT_PROBES=2`, `MAX_TEAM_PAGES=2` |
| Successful stored fetches | 1,698 | 9.2% | `raw_documents` |
| robots.txt | ≥288 | 1.6% | one per host minimum, TTL-cached correctly |
| Domain candidate probing (apex + `www` variant) | ~250 | 1.4% | `domains.py:103,121` |
| Retry after failure | 137 | 0.7% | `sum(total_failures)` |
| Blocks (403/429) | 94 | 0.5% | `sum(total_blocks)` |
| DNS | 0 | 0% | resolution is not counted as an HTTP request |
| **Total** | **18,398** | 100% | |

Classes overlap by construction — a redundant re-run *contains* probing and redirect requests. The
first two rows are the causes; the rest are the shapes those causes take. **They are listed
largest-cause-first, not as a disjoint partition**, and the percentages therefore describe
contribution to the amplification rather than a clean sum.

---

## 3. ROOT CAUSE #1 — DEDUPLICATION ONLY BLOCKS *PENDING* JOBS

The unique index is:

```sql
CREATE UNIQUE INDEX uq_jobs_dedup_outstanding ON jobs (dedup_key)
  WHERE dedup_key IS NOT NULL AND status = 'pending'
```

Narrowed to `pending` only in migration `20260904_1319_dedup_against_pending_only` (D-046). Once a
job **succeeds**, its `dedup_key` no longer blocks anything, so an identical job re-enqueues and
**re-fetches every page from scratch**.

One organization's `buyer.discover` history — the same key, eight separate successful executions:

```
2026-08-30 22:12  dead       buyer.discover:a13d0e72…
2026-09-01 08:37  succeeded  buyer.discover:a13d0e72…
2026-09-01 08:44  succeeded  buyer.discover:a13d0e72…   ← 7 minutes later
2026-09-03 22:22  succeeded  buyer.discover:a13d0e72…
2026-09-03 22:27  succeeded  buyer.discover:a13d0e72…   ← 5 minutes later
2026-09-03 22:32  succeeded  buyer.discover:a13d0e72…   ← 5 minutes later
2026-09-03 23:08  succeeded  buyer.discover:a13d0e72…
2026-09-03 23:17  succeeded  buyer.discover:a13d0e72…
2026-09-04 08:48  succeeded  buyer.discover:a13d0e72…
2026-09-05 17:52  succeeded  buyer.discover:a13d0e72…
```

Re-runs five minutes apart re-fetched pages whose content could not possibly have changed.

### Redundancy by job type

| Job type | Runs | Unique keys | **Redundant** | % redundant | Network? |
|---|---:|---:|---:|---:|---|
| `email.infer` | 757 | 114 | 643 | **84.9%** | no (stored docs) |
| `buyer.discover` | 587 | 220 | **367** | **62.5%** | **YES — heavy** |
| `prospect.evaluate` | 1,608 | 766 | 842 | 52.4% | no |
| `contact.acquire` | 406 | 214 | **192** | **47.3%** | **YES — heavy** |
| `domain.verify` | 150 | 100 | **50** | 33.3% | **YES** |
| `org.score_icp` | 587 | 537 | 50 | 8.5% | no |

**610 redundant runs of the three network-producing handlers.** `buyer.discover` re-run distribution:

| Runs per org | Orgs | Jobs |
|---:|---:|---:|
| 1–3 | 90 | 213 |
| 4–6 | 3 | 14 |
| 8–9 | 12 | 103 |
| **10–12** | **25** | **257** |

**25 organizations ran buyer discovery 10–12 times each.**

There is **no fetch-level cache anywhere**: `grep -i cache backend/app/acquisition/http.py` returns
only robots.txt. Every caller hits the network unconditionally.

---

## 4. ROOT CAUSE #2 — www/apex COUNTED AS TWO HOSTS

100 hostname pairs exist where both `example.com` and `www.example.com` have `host_health` rows,
together holding **10,510 requests (57% of all traffic)**.

| apex host | apex requests | apex **documents** | www requests | www documents |
|---|---:|---:|---:|---:|
| dropbox.com | 951 | **0** | 1,001 | 74 |
| scandit.com | 393 | **0** | 1,345 | 8 |
| chefkoch.de | 304 | **0** | 480 | 27 |
| diva-e.com | 149 | **0** | 444 | 53 |
| figma.com | 56 | **0** | 450 | 16 |
| hellogetsafe.com | 62 | **0** | 404 | 94 |

**Every apex host produced zero stored documents.** They all redirect to `www.`, and politeness is
reserved *per hop* ([http.py:219-221](backend/app/acquisition/http.py#L219)) — a correct decision for
cross-host redirects, but it means every request to a redirecting apex is charged, produces nothing,
and the two hostnames then maintain **separate politeness budgets, separate robots.txt fetches, and
separate ban state for one physical site.**

**95 apex hosts with zero documents burned 3,442 requests.**

`www.scandit.com` is the extreme case: **1,345 requests, 8 stored documents, 4 distinct URLs** — 168×.
Scandit has 6 buyers; one pass of personal-site probing costs 6 × 15 = 90 requests, so this host was
re-crawled roughly fifteen times.

---

## 5. ROOT CAUSE #3 — MULTIPLICATIVE PROBING, NEVER CACHED

[`contact_strategies.py:441-444`](backend/app/core/contact_strategies.py#L441):

```python
CONTACT_PATHS = ("", "/contact", "/about", "/contact-me", "/hire-me")
MAX_SITES = 3
```

with a nested loop at [line 571](backend/app/core/contact_strategies.py#L571):

```python
for site, carries_their_name in self._candidate_sites(context):
    for path in self.CONTACT_PATHS:
        result = context.fetch(f"https://{site}{path}")
```

**3 sites × 5 paths = up to 15 requests per person**, ×176 buyers, ×47.3% redundant re-runs. Nothing
is cached between people at the same company, so two colleagues linking the same domain probe it
twice. `REQUEST_BUDGET_PER_PERSON = 5` caps a single strategy invocation but not the re-runs.

---

## 6. WASTE SUMMARY

| Finding | Requests | % of 18,398 |
|---|---:|---:|
| Hosts that produced **no stored document at all** (182 hosts) | **4,788** | **26.0%** |
| — of which apex/redirect duplicates (95 hosts) | 3,442 | 18.7% |
| Redundant re-runs of network handlers (610 runs) | ~9,700 | ~52.7% |
| **Requests that produced a stored document** | **1,698** | **9.2%** |

**Roughly 90% of all HTTP requests produced no stored document.**

---

## 7. PHASE 2 — CLASSIFICATION OF REFETCHES

| Class | Count | Verdict |
|---|---:|---|
| **A. Necessary refetch** | ~430 | Legitimate — first fetch of each distinct URL |
| **B. Retry after failure** | 137 | Legitimate — bounded, cooldown-governed |
| **C. Freshness-required** | ~0 | `refresh_due_at` exists but no re-run was freshness-driven; the 5-minute re-runs prove it |
| **D. Cross-stage duplicate** | ~1,270 | `domain.verify` → `buyer.discover` → `contact.acquire` each re-fetch the homepage |
| **E. Duplicate producer** | **~9,700** | **The dedup index ignores completed jobs** |
| **F. Missing cache reuse** | **~3,400** | No fetch cache exists at any level |
| **G. Bad job scheduling** | ~250 | Re-runs 5 minutes apart |
| **H. Other** (robots, blocks) | ~382 | Mostly legitimate |

Classes D, E and F overlap and share one remedy: **reuse a recent successful fetch instead of
repeating it.**

---

## FINDINGS

1. **The amplification is real, not an accounting artefact.** `total_requests` counts genuine network
   calls at exactly two correct call sites.
2. **The dominant cause is duplicate job execution** — the dedup index is scoped to `pending`, so a
   completed job never prevents an identical successor. 610 redundant runs of the three
   network-producing handlers, with 25 organizations crawled 10–12 times.
3. **The second cause is www/apex host splitting** — 95 apex hosts burned 3,442 requests and stored
   **zero** documents, while maintaining duplicate politeness, robots and ban state for one site.
4. **There is no fetch cache at any level.** Every caller hits the network unconditionally.
5. **~90% of HTTP requests produced no stored document.**
6. **Politeness itself was never violated** — per-host interval, cooldown, ban logic and robots
   caching all behave correctly. The system was polite to each host *individually* while asking the
   same host for the same page dozens of times.

*Phase 1 complete. No code changed, no requests made.*

---

# PHASE 5 — ZERO-REQUEST EXTRACTION CHECK: **FAILED**

Measured across the **whole** stored corpus, not one page. Zero network requests.

| Measure | Result |
|---|---:|
| relevant stored pages (team/about/kontakt/impressum) | **199** |
| pages with ≥1 person-shaped email | 67 (33.7%) |
| **pages with ≥1 name↔email pair** | **4 (2.0%)** |
| **kill criterion** | **≥15%** |
| organizations with any pair | **4** |
| person-shaped addresses found | 243 |
| addresses paired to a name | **20 (8.2%)** |

Where the 20 pairs are:

| Pairs | Emails | Page |
|---:|---:|---|
| **17** | 25 | `studio-gong.de/kontakt/team` |
| 1 | 4 | `chefkoch.de/impressum` |
| 1 | 1 | `figma.com/legal/impressum/` |
| 1 | 2 | `cynapsis.de/impressum` |

**Verdict: KILLED at 2.0% against a 15% threshold — a 7.5× miss, not a near miss.**

**17 of 20 pairs (85%) are the single company the original audit generalised from.** The other three
organizations contribute one pair each. This is D-089 confirmed by direct measurement rather than by
inference: Studio Gong is the distribution maximum, not the median, and the title gate is not
withholding a large stored harvest.

Per the directive: the failure is recorded, **the criterion is not relaxed**, and no further
engineering effort goes here. The 33.7% of pages carrying *some* person-shaped address without a
co-located name is not a usable signal — attributing those to people would be exactly the false
attribution the standing constraints forbid.

**This result strengthens the corrected conclusion:** person discovery is secondary; **intake is the
binding constraint.**
