# System Review — Prospect Research Agent

**Date:** 2026-09-04 · **Phase:** analysis only, no behaviour changed
**Every number below was measured against the live database or read from the
running code.** Where the brief's figures differ, the measured value is used and
the difference explained.

---

## 0. The numbers, verified

|                                     | Brief    | **Measured**                     | Note                                                 |
| ----------------------------------- | -------- | -------------------------------- | ---------------------------------------------------- |
| organizations                       | 43       | **43**                           | excluding merged                                     |
| qualified / active / rejected       | —        | **35 / 3 / 5**                   |                                                      |
| buyers                              | 66       | **66**                           | every person we hold is a buyer; none is `non_buyer` |
| name · role · organization · domain | 66/66    | **66/66**                        | ✓                                                    |
| person emails                       | 5 (7.6%) | **5**                            | ✓                                                    |
| person phones                       | 0        | **0**                            | ✓                                                    |
| professional URLs                   | 2        | **3 surfaces**, 2 non-personal   | ✓                                                    |
| company emails                      | 48       | **16 organizations → 48 buyers** | both true, different grain                           |
| company phones                      | 45       | **16 organizations → 45 buyers** | same                                                 |
| accepted prospects                  | 6        | **6**                            | 5 by email, 1 by booking link                        |
| contact-queue items                 | 60       | **60**                           | 56 company-only + 4 nothing                          |

**The one figure worth restating:** company contact is held by **16
organizations**, not 48. Because buyers cluster (Redgate alone has 8), those 16
records cover 48 buyers. Neither number is wrong; the org-level one is the one
that matters for "how many companies have we actually got contact for".

---

## 1. System map — the real implementation

### 1.1 Discovery — `sources/`, `workers/handlers/discovery.py`

**Purpose:** turn a source into organization candidates.
**Job:** `source.discover` · **Tables:** `sources`, `organizations`, `signals`, `evidence`

Three source adapters exist. `greenhouse` (ATS boards, JSON API), `domain_list`
(an operator-supplied list of domains), and enrichment from a company's own
site. A run reads the source, emits candidates, and enqueues
`domain.verify`.

**Stops when:** the source yields nothing, or the adapter is disabled.
**Retry:** standard queue retry, 5 attempts.

### 1.2 Organization resolution — `core/resolution.py`

Block on `name_block_key` → score candidate pairs → apply **vetoes** (absolute,
regardless of score) → decide merge / reject / **park for review**. Merges are
soft and reversible, never transitive. `AUTO_MERGE_THRESHOLD = 0.90`.

**Note for §12:** legal-suffix normalisation deliberately keeps _holdings_,
_group_ and _international_, because those distinguish corporate relatives.

### 1.3 Domain resolution — `workers/handlers/domains.py`

**Job:** `domain.verify` · **Tables:** `domains`, `raw_documents`, `evidence`

Rank candidates by evidence, probe the apex, then `www.` if the apex did not
_establish_ the domain (`_established()`, D-047), then DNS-only acceptance if
nothing was reached at all. A domain must corroborate the company name to score
0.9; an uncorroborated 200 scores 0.5 and cannot become primary.

**Stops when:** established, or all candidates exhausted → `UNRESOLVED`.

### 1.4 Crawling — `acquisition/http.py`, `acquisition/politeness.py`

SSRF-guarded: resolve → require every address publicly routable → connect to a
**pinned IP** with an explicit `Host` header and `sni_hostname`, revalidating
every redirect hop. Per-host politeness with adaptive interval, robots honoured
and cached, 403/429 cooldown, 5xx counted as failures (D-043) with the cooldown
treated as a wait rather than a death (D-045).

**Capacity:** `worker_concurrency = 4`, `crawl_timeout = 20s`,
`crawl_max_response_bytes = 5 MiB`, `db_pool_size = 5`.

### 1.5 Evidence — `core/evidence.py`, `core/evidence_store.py`

Append-only. `Source.trust_score` (slow, per source) is kept apart from
`Evidence.confidence` (per observation). Resolution is **best supporting source
× a capped logarithmic corroboration bonus**, deliberately not a sum, because
web sources copy each other. Raw bytes go to a content-addressed store with a
`raw_documents` row per fetch.

### 1.6 Enrichment — `workers/handlers/scoring.py`, `core/org_enrichment.py`

Zero-request. Country from postal address → ccTLD → (phone recorded as evidence
only, never as the value: D-043 measured it wrong 3 times in 9). City and
postcode into `locations`. Description from meta tags. Each writes
`attribute_provenance` with value, source, observed/inferred, confidence and
timestamp.

### 1.7 ICP scoring — `core/icp.py`

**Job:** `org.score_icp`. Size names a _band_ which selects a buyer strategy; it
is not an inclusion gate. Geography is a gate. Scores route priority for
everything downstream.

### 1.8 Buyer discovery — `workers/handlers/buyers.py`

**Job:** `buyer.discover` · **Tables:** `people`, `raw_documents`, `evidence`

Homepage → team pages found in navigation (≤2) → conventional team paths (≤3) →
one contact page → statutory imprint where the jurisdiction compels one → then
mines every stored version of the organization's own pages. Extraction is
**title-anchored**: a person earns a row only if their title classifies as
buying authority.

### 1.9 Person identity — `extraction/people.py`, `core/surfaces.py`

Names come from JSON-LD, DOM proximity, in-element splits and inline prose.
Third-party credits are detected by three independent signals. Public surfaces
require a **full-name phrase match** and a recorded `matched_on` (D-039).

### 1.10 Contact discovery — `core/contact_strategies.py`

**Job:** `contact.acquire` · Budget **5 requests per person**, stops at
confidence 0.75.

| Strategy         | Requests | Ceiling  |
| ---------------- | -------- | -------- |
| `stored_pages`   | 0        | 0.90     |
| `imprint`        | ≤2       | 0.90     |
| `person_page`    | ≤2       | 0.90     |
| `personal_site`  | ≤3       | 0.85     |
| `domain_pattern` | 0        | **0.50** |

### 1.11 Contact validation — `core/email_validation.py`

Syntax → domain → DNS → MX → role → disposable → cached domain profile.
**No SMTP probing anywhere.** A catch-all domain is `accept_all`, never
`deliverable`.

### 1.12 Prospect acceptance — `core/prospect.py`

Four confidence axes scored independently; six reporting states derived from
`status` × `contactability` (D-037). Acceptance requires a **person-level**
contact.

### 1.13 Export — `api/system.py`

Membership fixed once as a list of ids, then streamed in chunks with
short-lived sessions. Person and company contact points occupy separate
columns. Formula injection neutralised.

---

## 2. Five traced records

### 2.1 Accepted, person email — **Jeremy Keith, Clearleft**

```
operator_list → Clearleft → clearleft.com verified → ICP 38.25 (country GB,
size unknown) → team page → "Cofounder" → contact.acquire ran stored_pages,
person_page, personal_site → his bio linked adactio.com → jeremy@adactio.com
observed, deliverable → ACCEPTED at 0.57
```

The address is **not on the employer's domain**. The employer's page was the
_route_, not the source.

### 2.2 Accepted, person contact — **Richard Rutter, Clearleft**

Same route; no address published, but his page linked a booking URL.
`contactability = person_contact`. 5 requests spent, `imprint` skipped (GB has
no such duty).

### 2.3 Company contact only — **Chad Pytel, Thoughtbot**

```
7 distinct pages stored · contact search ran all three strategies, spent 5
requests, found nothing · blocked on contact.exists, contact.confidence,
confidence.overall · company_only
```

**Thoughtbot's extraction window saw 1 of those 7 URLs.** See §3.

### 2.4 Missing contact — **James Hawkins, PostHog**

```
2 distinct pages stored for the whole organization
```

This is not "PostHog publishes nothing". It is **we fetched two pages**.

### 2.5 Many buyers — **Redgate, 8 buyers**

All eight `company_only`. One of them is named **"Project Manager"** with the
title "CTO/CIO/C-level Executive" — a job title stored as a human being. A
real extraction defect, still open.

---

## 3. The actual bottleneck — measured

### 3.1 Failure classification of all 66 buyers

| Category                                                | N   | Share |
| ------------------------------------------------------- | --- | ----- |
| **E — company-level contact only, waterfall exhausted** | 39  | 59%   |
| **C/D — pages reached, nothing extractable**            | 15  | 22%   |
| RESOLVED                                                | 6   | 9%    |
| **B — person not named on any stored page**             | 6   | 9%    |

### 3.2 Did the internet not have it, or did we not look?

Every address-shaped string in every stored page, matched against each
unreachable buyer:

|                                                         | N   | Share |
| ------------------------------------------------------- | --- | ----- |
| addresses on the pages, **none belongs to this person** | 48  | 80%   |
| **no address of any kind** on any page we stored        | 11  | 18%   |
| our system missed a matching address                    | 1   | 1%    |

The single "miss" is `u002farkadi@150.jpg` — an escaped image filename, not an
address. **Extraction is not losing contacts on the pages we hold.**

### 3.3 But we hold far fewer pages than we think

This is the finding that reframes the rest.

```
1072 raw documents   ·   143 distinct URLs   ·   7.5 copies of each
```

Re-running discovery stores a new row per fetch. The three strategies that mine
stored pages all read `stored_documents[:12]` — and that window is consumed by
**duplicates of the same two or three pages**.

|                                                   |                      |
| ------------------------------------------------- | -------------------- |
| distinct URLs the extraction window actually sees | **2.6 average**      |
| distinct URLs we have on disk                     | 3.8 average          |
| **Thoughtbot**                                    | sees **1** of **7**  |
| **Clearleft**                                     | sees **4** of **13** |
| Getsafe                                           | sees 3 of 6          |

And the crawl itself is shallower than the document count suggests:

| distinct URLs per qualified organization | orgs    |
| ---------------------------------------- | ------- |
| 0                                        | 4       |
| 1–2                                      | 7       |
| 3–5                                      | 24      |
| more than 5                              | **3**   |
| **average**                              | **3.3** |

79 documents are stored at exactly 1 MiB — truncated at the response cap, so
the tail of the largest team pages was never parsed.

**Restated: the system fetches roughly three distinct pages per company, stores
each about seven times, and then shows the extractor two of them.**

---

## 4. Contact acquisition sources, measured

| Source             | Purpose            | Requests   | Buyers               | Person contacts | Accepted | Yield                              | Block risk |
| ------------------ | ------------------ | ---------- | -------------------- | --------------- | -------- | ---------------------------------- | ---------- |
| `operator_list`    | org discovery      | low        | 20                   | 5               | **5**    | **0.50/org**                       | low        |
| `imprint_pilot_de` | org + buyer        | 1–2/org    | 34                   | 1               | **1**    | 0.05/org                           | low        |
| `greenhouse`       | org discovery      | ~1/15 orgs | 12                   | 0               | **0**    | **0.00**                           | low        |
| company team pages | buyer discovery    | ≤5/org     | most                 | —               | —        | strong for buyers                  | low        |
| statutory imprint  | buyer + enrichment | ≤2/org     | 22 officers/10 pages | **0**           | 0        | strong buyers, zero contacts       | low        |
| person pages       | contact            | ≤2/person  | —                    | 2               | 2        | works when the page exists         | low        |
| personal sites     | contact            | ≤3/person  | —                    | 3               | 3        | **the only channel that produces** | low        |
| domain pattern     | contact            | 0          | —                    | 0               | 0        | capped 0.50, never accepted        | none       |

**116 hosts contacted · 5 banned · 0 in cooldown · 3 failing · avg latency
1000 ms · 3485 jobs succeeded, 9 dead.**

---

## 5. Not found vs not searched

| State                                     | N       | Basis                                                   |
| ----------------------------------------- | ------- | ------------------------------------------------------- |
| searched to exhaustion, nothing published | **39**  | all strategies ran, 5 requests spent                    |
| **page discovered but never mined**       | **~15** | the `[:12]` window (§3.3)                               |
| **site barely crawled**                   | **11**  | ≤2 distinct URLs stored                                 |
| contact candidate rejected                | **~0**  | §3.2 found one, and it was junk                         |
| source not implemented                    | see §7  | speaker, author, association, registry-officer surfaces |

**Answer to the question the brief poses:** for roughly 39 buyers the internet
genuinely does not contain a person-level contact on the surfaces we search. For
roughly **26**, our system did not look properly — either because the page was
on disk and outside the window, or because we only ever fetched two pages.

---

## 6. Crawl depth audit

For a typical qualified organization, today:

|                           | Current                         | What high person-contact yield needs |
| ------------------------- | ------------------------------- | ------------------------------------ |
| homepage                  | 1                               | 1                                    |
| team pages                | ≤2 from nav + ≤3 conventional   | all of them, paginated               |
| **per-person pages**      | only if the team page links one | **one per buyer**                    |
| about                     | ✓ 129 stored                    | ✓                                    |
| contact                   | ≤1                              | ✓                                    |
| imprint                   | ✓ where compelled               | ✓                                    |
| **author/blog pages**     | **17 in the entire corpus**     | one per buyer who writes             |
| **event / speaker pages** | **0**                           | where the buyer speaks               |
| external links followed   | only from a person page         | any page naming the buyer            |
| sibling domains           | not implemented                 | ✓                                    |
| **maximum depth**         | **~2**                          | 3–4                                  |
| browser rendering         | **not implemented**             | needed for JS-rendered team pages    |

Thoughtbot's team page is JS-rendered; its per-person pages exist and return
200, and we never see the links to them. That is the single clearest case where
rendering would convert a company from zero to eight.

---

## 7. Person-level discovery — implementation gap

| Surface                               | State                                           |
| ------------------------------------- | ----------------------------------------------- |
| team pages                            | **implemented**                                 |
| leadership pages                      | **implemented** (41 stored)                     |
| executive bios / per-person pages     | **partial** — only via links or path templates  |
| statutory registry officers (imprint) | **implemented**                                 |
| personal / professional websites      | **partial** — only reachable from a person page |
| public contact pages                  | **implemented**                                 |
| sibling / related domains             | **not implemented**                             |
| author / byline pages                 | **not implemented**                             |
| speaker / conference pages            | **not implemented**                             |
| association / trade-body pages        | **not implemented**                             |
| advisory / board pages                | **not implemented**                             |
| public business profiles              | **not implemented**                             |
| public documents (PDF)                | **not implemented**                             |
| Companies House officers              | **not implemented**                             |

---

## 8. Email discovery audit

Candidates come from: page text, `mailto:` hrefs, stored documents, person
pages, personal sites, imprints, and pattern inference (capped 0.50, never
accepted). Rejected: escape artefacts, machine locals, ESP subdomains,
documentation placeholders (`jane.diaz@stripe.com`), role locals.

**Are emails unavailable, or is our surface too narrow?** §3.2 answers it for
the pages we hold: of 60 unreachable buyers, **one** had a matching address in
our bytes and it was an image filename. On the pages we have, extraction is
sound.

**But the surface is narrow twice over** — 3.3 distinct pages fetched, and 2.6
of those visible to the extractor. The honest verdict: **not an extraction
problem, an acquisition-breadth problem.**

---

## 9. Phone discovery audit — why person phones are 0%

Not one of these is "the parser is broken":

- The parser is Google's libphonenumber, per element, with a context guard
  against VAT and registration numbers. It works: **45 buyers carry a company
  phone** through it.
- Attribution is deliberate. A number is a _person's_ only when found in that
  person's own block. A switchboard shared by everyone identifies nobody, and
  `prospect.phone` had a fallback to the organization's number that was removed
  precisely because it made a switchboard look like a direct line.
- **The surfaces that carry direct dials — per-person pages, email signatures,
  speaker bios — are exactly the ones §6 shows we barely fetch.**

**0% is correct given what we fetch, and should not be "fixed" by loosening
attribution.**

---

## 10. Company size and industry — why 0%

| Field        | Cause                                                                                                                                                                                                                                      |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **size**     | Measured: page-text extraction matched 7% of organizations and **every match was wrong** — "30,000+ employees" was Staffbase's customer count, "200,000 people" Redgate's user base. Deliberately not built (D-038). JSON-LD carries none. |
| **industry** | Meta tags are present on 89% and are marketing copy, not a classification. Stored as `description` (37 organizations) rather than mislabelled.                                                                                             |

**This is not free.** Size unknown scores 6 of 20 points, so the average ICP is
**35.6** and **33 of 43 organizations score below 40** — Clearleft, which
produced four of six accepted prospects, scores 38.25. The ICP is ranking on a
field it does not have, which distorts crawl priority.

---

## 11. The funnel, mathematically

```
43  organizations discovered
38  qualified or active           88%
66  buyers                        1.7 per qualified org
66  identity-confirmed            100%  ← every buyer has name + role + org + domain
31  contact candidates of any kind
 6  person-level contacts          9%  of buyers
 6  accepted prospects             9%  of buyers · 14% of organizations
```

| Transition                       | Rate                  | Verdict                          |
| -------------------------------- | --------------------- | -------------------------------- |
| organization → qualified         | **88%**               | healthy                          |
| qualified → ≥1 buyer             | 8/38 orgs hold all 66 | concentrated but working         |
| **buyer → person-level contact** | **9%**                | **the bottleneck**               |
| person contact → accepted        | **100%**              | acceptance is not the constraint |

**PRIMARY BOTTLENECK — buyer → person-level contact,** and inside it, page
_breadth_: 3.3 distinct pages fetched per company, 2.6 visible to extraction.

**SECONDARY — person-level surfaces we never visit at all:** author pages,
speaker pages, sibling domains, per-person pages behind JS.

**LOW VALUE — extraction precision** (measured near-perfect on held pages),
**acceptance thresholds** (100% of person contacts convert), **entity
resolution** (no violations), **crawler safety** (5 banned hosts out of 116).

---

## 12. Data quality after the reliability work

**1112 tests passing · 22 live invariants · 0 violations · `alembic check`
clean · TypeScript clean.**

| Check                                        | Result |
| -------------------------------------------- | ------ |
| company mailbox as person email              | none   |
| role mailbox as a person's accepted contact  | none   |
| company phone in a person's phone column     | none   |
| accepted without person-level contactability | none   |
| country without provenance                   | none   |
| provenance missing state/source/timestamp    | none   |
| surface without `matched_on`                 | none   |
| duplicate primary domains                    | none   |
| stale accepted records                       | none   |

**Remaining risks, none data-corrupting:** `"Project Manager"` is stored as a
person (§2.5); the DNS-only guard cannot see a `blocked` set the www probe
populates; `STALE_AFTER` is defined in two modules; three test files carry
duplicate TestClient setup.

---

## 13. Infrastructure and capacity

|                     |                                                          |
| ------------------- | -------------------------------------------------------- |
| worker concurrency  | 4                                                        |
| per-host politeness | adaptive, doubling to 60 s on block                      |
| HTTP timeout / cap  | 20 s / 5 MiB                                             |
| DB pool             | 5 + 5 overflow                                           |
| hosts contacted     | 116 (5 banned, 0 cooling, 3 failing)                     |
| jobs                | 3485 succeeded, 9 dead                                   |
| average latency     | ~1000 ms                                                 |
| memory              | api 120 MiB · worker 104 MiB · db 227 MiB                |
| API latency         | list 43 ms · search 23 ms · detail 26 ms · export 150 ms |

**Can this architecture support substantially more aggressive public-web
acquisition without redesign? Yes, comfortably.** Nothing here is saturated:
memory is trivial, the queue is idle, latency is a second per request, and the
politeness layer already throttles per host. The limiting factor is _what we
ask it to fetch_, not what it can fetch.

---

## 14. What "aggressive" legitimately means here

Excluded and staying excluded: CAPTCHA bypass, access-control bypass, fake
accounts, credential abuse, LinkedIn or XING automation, proxy evasion,
ignoring robots, hammering one domain.

What is available and unused:

- **mine what is already downloaded** — the `[:12]` window over 7.5× duplicates
- **deeper traversal on the company's own site** — 3.3 pages is shallow by any standard
- **one page per buyer** rather than per organization
- **selective browser rendering** for JS-only team pages
- **link extraction from any page naming the buyer**, not only from person pages
- **sibling and related domains**
- **public documents**

---

## DECISION BRIEF

### Current system verdict

The pipeline is sound from discovery through acceptance, and the recent
reliability work is holding: 1112 tests, 22 live invariants, no violations, no
company contact masquerading as a personal one. Buyer discovery works well —
every one of the 66 buyers has a name, a role, an organization and a verified
domain. What the system does not do is _look in enough places for a way to
reach those people_: it fetches about three distinct pages per company, stores
each about seven times, and then hands the contact extractor a twelve-document
window that duplicates consume before it reaches the third distinct URL.

### Biggest bottleneck

**The contact extractor reads 2.6 distinct pages per company out of the 3.3 we
fetched — the corpus is far smaller than the crawl statistics suggest, and the
window that reads it is filled with duplicates.**

### Why only ~6 accepted prospects

Of 60 buyers without a person-level contact: **39** were searched to exhaustion
and their companies genuinely publish no personal contact; **11** belong to
organizations where we stored two pages or fewer; **~15** sit at companies where
the page that would help is on disk but outside the extractor's window. Exactly
**one** had a matching address in our bytes that we missed, and it was an image
filename. The internet is not the constraint for roughly 26 of the 60 — we are.

### What we are doing too little of

- Fetching distinct pages: 3.3 per company, ~2 levels deep
- Fetching **per-person** pages: one per organization, not one per buyer
- Reading what we already downloaded: 12-document window, 7.5 duplicates per URL
- Rendering: zero JS execution, and Thoughtbot's team page needs it
- Following links from any page that names a buyer, not only from person pages
- Surfaces off the company site: author, speaker, association, sibling domains
- Observing headcount: 0%, and it costs every organization 14 ICP points

### What is already working well

- Buyer discovery and title classification — 66/66 complete records
- Extraction precision on pages we hold — one false candidate in the whole corpus
- Acceptance — 100% of person-level contacts convert, no false promotions
- Provenance — every country, surface and contact states its source and state
- Crawl safety — 116 hosts, 5 banned, 0 in cooldown
- The evidence model, entity resolution, and the queue

### What should not be touched

`core/prospect.py` acceptance, `core/evidence.py` resolution,
`core/resolution.py` vetoes, `acquisition/ssrf.py`, `acquisition/politeness.py`
and the D-043/D-045 failure accounting, `jobq/queue.py` dedup semantics,
`ops/validate.py`, and the person/company contact separation throughout. All are
covered by tests that have been shown to fail when the behaviour regresses.

### Next acquisition strategy options, ranked

| #     | Option                                                                                                                    | Yield                                                                     | Effort    | Requests  | Block risk | Quality risk                      | Implement now |
| ----- | ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | --------- | --------- | ---------- | --------------------------------- | ------------- |
| **1** | **Mine the corpus we already have** — deduplicate `raw_documents` by URL and widen the extraction window to distinct URLs | ~15 buyers become reachable-or-provably-not                               | **1 day** | **0**     | **none**   | none                              | **Yes**       |
| 2     | **Per-buyer page fetching** — one person page per buyer instead of per org, plus paginated team pages                     | Directly targets the 39 "exhausted" — most were exhausted against 2 pages | 2–3 days  | ≤2/buyer  | low        | low                               | Yes, after 1  |
| 3     | **Selective browser rendering** for team pages that yield no links                                                        | Thoughtbot alone: 0 → potentially 8                                       | 3–4 days  | +1/page   | low        | low                               | After 2       |
| 4     | **Off-site person surfaces** — author, speaker, sibling domains                                                           | Unknown; R3 measured the stored-page ceiling at ~3                        | 4–5 days  | 2–3/buyer | medium     | **medium** — identity attribution | Not yet       |
| 5     | More organizations                                                                                                        | **Measured 0.00 accepted/org from ATS**                                   | —         | high      | —          | —                                 | **No**        |

### Recommended next move

**Option 1, then Option 2 — in that order, and Option 1 first because it costs
nothing.**

Deduplicating `raw_documents` by URL and widening the extraction window to
_distinct_ URLs converts Thoughtbot from 1 visible page to 7 and Clearleft from
4 to 13, across the whole corpus, **for zero requests, zero blocking risk and
zero new sources**. It is the only change available that increases the searched
surface without touching the network at all, which makes its cost per accepted
prospect unbeatable by construction.

Option 2 follows because it attacks the largest honest category: 39 buyers
"searched to exhaustion" were exhausted against an average of 3.3 pages and one
shared person-page attempt. Fetching a page per buyer is the difference between
having looked and having looked properly.

Acquiring more organizations is explicitly rejected: the ATS surface measured
**0.00 accepted prospects per organization** across 13 companies, and adding
volume against a surface that yields no contacts produces more unreachable
buyers, which is the opposite of the objective.
