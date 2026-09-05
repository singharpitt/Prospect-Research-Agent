# SMB Selection Review

Research and design only. **No new source, no new URL fetched, no ICP change.**

The BVDW re-measurement established that the source is useful and the cohort is
not. This document asks what separates a useful organization from a useless one,
using only signals already measured.

Every number was read from the live database on 2026-09-06.

---

## HEADLINE

**BVDW's high-priority subset outperforms the source it was compared against.**

| Cohort | Orgs | Useful prospects | Useful / org |
|---|---:|---:|---:|
| imprint_pilot_de — high band | 6 | 16 | 2.67 |
| **imprint_scale_de (BVDW) — high band** | **13** | **38** | **2.92** |
| imprint_pilot_de — low band | 14 | 19 | 1.36 |
| **imprint_scale_de (BVDW) — low band** | **37** | **20** | **0.54** |

The full BVDW membership underperforms (0.420 useful/request against 0.593) for
one reason: **37 of 50 organizations fall in the low band.** Selected on signals
already available, the same source beats the hand-picked cohort.

That is the answer to the question this phase was set: **the source is useful,
the cohort selection is poor**, and selection is now measurable rather than
asserted.

---

## 1. Phase 1 — attribution gaps closed

### A. German page furniture, closed by markup

Both remaining heading classes are gone, and neither by a distance heuristic.

**`Externe Links`** sat in a `<header>` beside a real imprint block. **Headings,
nav, footers and asides are now removed before the tree is flattened** — once
the DOM is a string there is no way left to tell a section title from a name.

**`Registered Office`** was a definition-list label whose value was "Berlin".
The same markup carries *role* labels ("Managing Director & Founder-CEO") that
the extractor matches on, so removing the class wholesale deleted Framen's real
officer. Only labels naming a **registry field** are removed — `Registered
Office`, `TAX ID`, `HRB ID`, `Handelsregister`, `Sitz der Gesellschaft`.

Verified across six real imprints: Framen, Agma MMC, Studio Gong, Getsafe,
Influencersunited and Exxeta — **every real officer preserved**, including
Exxeta's three-person board and Agma's two.

### B. Multi-word employer tails, closed by the head noun

Last round I could not separate "Globex Industries" from "Talent Acquisition"
and documented the gap. The signal is the **last** word:

> A function is *about* its head noun — Acquisition, Chain, Relations, Audit.
> A company name is not — Industries, Face, McCain, Viant.

Measured: **24 of 24 real functions preserved, 9 of 9 employers detected.** A
company whose name contains function words is still caught when it carries a
legal suffix (`Data Science Ltd`, `Supply Chain GmbH`).

Three live buyers are now correctly flagged as wrong-employer: Mark Hodge ("VP
of Marketing McCain") at BrandOpus, Barbara Seidenfaden at Jimdo, and Brian Mun
("Director of Global Partnerships At Viant") at Mediatrust.

---

## 2. Phase 2 — zero-request re-run

| | |
|---|---:|
| distinct URLs before | **430** |
| distinct URLs after | **430** |
| raw document rows | 1,698 → **1,698** |
| requests | **0** |
| live invariants | **28, no violations** |

| Metric | Previous | Now |
|---|---:|---:|
| buyers | 69 | 62 |
| useful prospects | 65 | 58 |
| useful / request | 0.471 | **0.420** |
| **false attributions** | 4 | **5** |

The count fell because the fixes are stricter, and **false attributions did not
reach zero.** Two of the previous four are gone; one new one appeared
(`Facebook Messenger`, a product name on Slace's page). The remaining five are:

| Stored as | At | Actually |
|---|---|---|
| `Online Retail Brand` | Fraud0 | a case-study label |
| `Culture Lead` | Gen Up | the tail of "People & Culture Lead" |
| `Anonymous Media Publisher` | Mediatrust | a case-study label |
| `Dan Larden Infectious Media` | Mediatrust | a real person **and his employer**, run together |
| `Facebook Messenger` | Slace | a product name |
| `Mathias Döpfner` | Framen | a real person, wrong employer — an investor on an about page |

All are capitalised noun phrases in the same grammatical shape as a name, on
pages that are not imprints. **The markup approach that closed the imprint cases
does not reach them**, because there is no label, no heading and no quotation to
key on. Closing them needs person-level corroboration across a company's own
pages, which is a different mechanism.

---

## CURRENT SMB PROFILE

Measured across all 143 organizations.

| Signal | Orgs | Buyers/org | Useful | Direct contacts |
|---|---:|---:|---:|---:|
| **per-person URL + people page** | 10 | **3.30** | 33 | **5** |
| people page only | 57 | 1.39 | 71 | 5 |
| neither | 76 | 0.84 | 51 | **0** |
| **founder/owner present** | 23 | **3.57** | 67 | **6** |
| no founder title | 120 | 0.78 | 88 | 4 |
| **statutory imprint** | 43 | **2.09** | 88 | — |
| no imprint | 100 | 0.86 | 67 | — |
| **company contact published** | 99 | **1.56** | **154** | — |
| no company contact | 44 | 0.50 | **1** | — |

---

## MEASURED PEOPLE-RICH SIGNALS

Ranked by measured separation, not intuition.

| Signal | Ratio | Basis |
|---|---:|---|
| **founder/owner visible** | **4.6×** | 3.57 vs 0.78 buyers/org |
| **per-person URL** | **3.9×** | 3.30 vs 0.84 buyers/org |
| **company contact published** | **3.1×** | 1.56 vs 0.50, and 154 of 155 useful prospects |
| **statutory imprint** | **2.4×** | 2.09 vs 0.86 buyers/org |
| people page (any) | 1.7× | 1.39 vs 0.84 |

**All 10 direct person contacts came from organizations with a people page.**
None came from an organization without one.

---

## ENTERPRISE NEGATIVE SIGNALS

| Signal | Orgs | Buyers/org | **Direct contacts** |
|---|---:|---:|---:|
| more than one registered domain | 11 | 2.64 | **0** |
| single domain | 132 | 1.11 | **10** |

Multi-domain organizations produce *more buyers* and **no reachable people** —
the enterprise shape exactly: a published leadership grid behind role inboxes.
Optimising buyer count would have selected for them.

Every false attribution in the BVDW cohort came from a company of that type:
Framen, Impact, Verve, Mediatrust, Slace, Fraud0, Gen Up.

---

## PROPOSED ACQUISITION-PRIORITY SCORE

**Separate from ICP fit, contactability and completeness.** It ranks what to
crawl next. It decides nothing about acceptance.

| Signal | Weight | Measured basis |
|---|---:|---|
| per-person URL path | **+40** | 3.9× buyers/org |
| founder or owner visible | **+25** | 4.6× buyers/org |
| people/team page | +20 | 1.7× buyers/org |
| company contact published | +15 | 154 of 155 useful prospects |
| statutory imprint present | +10 | 2.4× buyers/org |
| **more than one registered domain** | **−20** | 0 direct contacts across 11 orgs |

Weights are ordered by measured separation and rounded to multiples of five.
**Deliberately not fitted**: with 10 direct contacts, anything finer would be
noise dressed as precision.

---

## BACKTEST RESULTS

All 143 organizations, scored and banded:

| Band | Orgs | Buyers | Useful | Direct | Buyers/org | **Useful/org** |
|---|---:|---:|---:|---:|---:|---:|
| **A (70+)** | 12 | 39 | 39 | **5** | 3.25 | **3.25** |
| **B (45–69)** | 19 | 47 | 44 | **5** | 2.47 | **2.32** |
| C (25–44) | 52 | 60 | 57 | 0 | 1.15 | 1.10 |
| D (<25) | 60 | 30 | 15 | 0 | 0.50 | **0.25** |

**Monotonic across every band, 13× between the extremes, and all 10 direct
contacts in A and B.**

### The limitation, stated plainly

The score is partly a proxy for **crawl depth**:

| Band | Avg URLs fetched | Useful per URL |
|---|---:|---:|
| A | 8.8 | 0.371 |
| B | 3.5 | **0.657** |
| C | 3.1 | 0.356 |
| D | 1.4 | 0.179 |

Band A has read six times more pages than band D, and per-URL efficiency is
**not** monotonic — band B beats band A. Some of what the score measures is "we
already looked here", which a pre-crawl score cannot know.

Three of the six signals are genuinely available before crawling — imprint
presence is inferable from country, company contact and people pages from a
single homepage fetch — and three are not. **The honest reading is that this
score ranks organizations already in the corpus well, and its pre-crawl value is
unproven.** The pilot below is designed to test exactly that.

---

## BVDW COHORT ANALYSIS

### Measured, on the 50 organizations already acquired

| Band | Orgs | Useful | Useful/org |
|---|---:|---:|---:|
| **A/B (high)** | **13** | **38** | **2.92** |
| C/D (low) | 37 | 20 | 0.54 |

**The high band beats the original hand-picked cohort (2.92 vs 2.67.)** Had the
pilot run only on those 13, it would have produced 38 useful prospects from
roughly 36 requests — **≈1.06 per request, against the original 0.593.**

That figure is an **ESTIMATE**, not a measurement: the requests were spent
across all 50 and cannot be cleanly reattributed.

### Estimated, on the remaining 432 domains — labelled as estimates

Classifying the full 482-domain membership using only the domain string, which
is all that is available without fetching:

| Class | Domains | Share |
|---|---:|---:|
| likely enterprise (name signal) | **27** | 6% |
| agency/studio/consultancy token in name | **74** | 15% |
| **unclassifiable by name alone** | **381** | **79%** |
| German-language TLD | 229 | 47% |

**Domain names classify only 21% of the membership.** This is the finding that
shapes the pilot: a name-only filter cannot select the cohort, so selection must
use a **cheap first fetch** — one homepage per candidate, from which people
page, company contact and imprint presence are all readable.

---

## COMPANY-SIZE OPTIONS

Size is populated on **5 of 143 organizations (3%)**, and this phase found no
zero-cost source that changes that.

**Structured data:** `numberOfEmployees` appears in JSON-LD on **3 of 93**
organizations with company-owned pages. It is the only source that meets the
"explicit employee count" bar, and it is almost never published.

**Page text: measured and rejected again.** Scanning 122 company-owned documents
for headcount phrasing produced **13 matches, of which most are not headcounts**:

```
Redgate      "200,000 people rely on Redgate"        -> users
Staffbase    "Alaska Airlines 30,000+ employees"     -> a customer
Impact       "scaled the company to 30 employees"    -> a bio, a former employer
Monzo        "the first 250 people to sign through"  -> a promotion
Mediaplus    "Rund 2.200 Mitarbeiter:innen"          -> genuine
Schoesslers  "40 Mitarbeiter:innen"                  -> genuine
```

Two or three of thirteen are real. This is the same 7%-and-all-wrong result that
rejected the extractor originally (D-038), reproduced on a larger corpus.

**Authoritative public sources**, unevaluated here and the only remaining
candidates: the German *Bundesanzeiger* publishes filed annual accounts, which
for larger companies include an average employee count. It is free to read and
would need its own bounded experiment.

> **Documented limitation: there is no zero-cost source of reliable employee
> counts for SMBs.** Size stays unknown, and the priority score above works
> without it — which is why it uses buyer density and people-richness as
> observable proxies rather than inventing a headcount.

---

## EXPECTED IMPACT

| | Measured | Estimated |
|---|---|---|
| BVDW full membership | **0.420 useful/request** | — |
| BVDW high band, already acquired | 2.92 useful/org | ≈1.06 useful/request |
| Original imprint cohort | **0.593 useful/request** | — |

If a first-fetch filter reproduces the measured banding, a 50-organization pilot
drawn from the high band should produce **materially more than 0.593** useful
prospects per request. **That is the hypothesis the pilot tests, not a claim.**

---

## NEXT 50-ORG PILOT DESIGN

> ### Fetch one page per candidate, score it, and crawl only the high band.

**Why this and not another source.** Every signal in the score except
per-person URLs is readable from a single homepage: whether a people page is
linked, whether a company contact is published, whether an imprint exists. The
expensive part of acquisition is the *second* hop, and this spends one cheap
request to decide whether to take it.

**Bounded:**

- **150 candidate domains** from the remaining BVDW membership, chosen by
  `sha256(domain)` as before — deterministic, and uncorrelated with the outcome
- **one homepage fetch each** — 150 requests, the selection cost
- score each; take the **top 50**
- run the full pipeline on those 50 only

**Total request budget: 150 + the pipeline's own cost on 50 organizations.**
The comparison denominator must include the 150, or the selection is being
scored for free.

**What it tests, precisely:** whether a score built from *post-crawl* signals
retains its power when computed from *one page*. The backtest cannot answer
that, because band A had already been crawled six times more deeply than band D.

---

## SUCCESS CRITERIA

Fixed before execution.

| Metric | Target |
|---|---:|
| **useful prospects / request** (including the 150 selection fetches) | **≥ 0.593** |
| useful prospects / qualified organization | **≥ 2.00** |
| **false attributions** | **0** |
| company-contact coverage | ≥ 90% |
| field completeness (median fields per prospect) | ≥ 7 of 13 |

The first target is the original imprint cohort's measured rate. Beating it
while paying a selection cost is the only result that justifies the machinery.

## KILL CRITERIA

Kill the selection approach if **any** of:

1. useful prospects / request **< 0.42** — no better than unselected BVDW, so
   the 150 selection fetches bought nothing;
2. the score fails to separate: high band's useful/org **within 25%** of the
   band below it;
3. **any** false employer or fabricated-person attribution reaches a shipped
   record;
4. fewer than 30 of the 50 selected organizations resolve a domain and qualify.

Do not change these after seeing the result. Volume is explicitly not a
criterion.

---

## What this phase did not do

No new source, no new directory, no scraper. No ICP weight changed. No employee
count inferred. No personal-email inference revived. BVDW full membership not
scaled — the recommendation is the opposite, that it be **filtered before it is
scaled**.
