# SOURCE EXPANSION PLAN

**Date:** 2026-09-08
**Trigger:** `dba_directory` exhausted at 299/299. Organization supply is now the only
binding constraint on accepted prospects.
**Status:** plan only — one source class chosen, not yet implemented.

---

## 1. CURRENT BASELINE

Measured live after the execution phase. This is the number a new source must beat.

| | |
|---|---:|
| organizations | 392 (317 qualified) |
| buyers | 361 |
| **accepted prospects** | **28** |
| useful prospects | 331 |
| HTTP requests across the three DBA ramps | 2,820 |
| **ACCEPTED / REQUEST** | **0.00638** ← primary KPI |
| **USEFUL / REQUEST** | **0.07199** ← secondary |
| requests per organization created | 11.3 |
| recent-window amplification | within the 5.0× limit |

Denominators are real HTTP requests from `host_health`, never distinct URLs or stored
documents (D-086).

### Source-class comparison, on productive organizations

| Source | Orgs | Buyers | Accepted | Useful | buyers/org | accepted/org | useful/org |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dba_directory` (UK association) | 98 | 213 | **18** | 203 | 2.17 | **0.184** | 2.07 |
| imprint DE (hand-fed, BVDW-derived) | 35 | 98 | 5 | 93 | **2.80** | 0.143 | **2.66** |
| `greenhouse` (ATS) | 7 | 30 | **0** | 17 | 4.29 | 0.000 | 2.43 |
| `operator_list` (hand-picked) | 5 | 20 | 5 | 18 | 4.00 | 1.000 | 3.60 |

`operator_list`'s 1.00 accepted/org is not a source result — it is five companies chosen
*because* they publish people well. It cannot be scaled and is excluded from comparison.

**What the data says:** association-class directories and German imprint-class sources are
the two working classes. German organizations are denser in buyers per organization (2.80 vs
2.17); UK association members convert marginally better to accepted (0.184 vs 0.143). ATS
boards produce buyers and **zero** contacts — confirmed twice, excluded.

---

## 2. EXHAUSTED AND EXCLUDED

| Source | State | Why |
|---|---|---|
| `dba_directory` | **Exhausted** 299/299 | Correctly yields nothing on re-run |
| `operator_list` | Not a source | 10 hand-typed domains |
| `imprint_pilot_de` / `imprint_scale_de` | Not sources | Hand-typed domain lists (20 + 50), no discovery |
| `greenhouse` | **Excluded** | 4.29 buyers/org but **0 accepted**; 13 of 30 with no contact route |
| speaker/conference pages | **Closed** | Measured FAIL on employer attribution; not to be rerun |
| personal-site-first discovery | **Closed** | D-058, D-089 |

---

## 3. CANDIDATE SOURCE CLASSES — VERIFIED, NOT ASSUMED

Every candidate below was checked by fetching the directory and `robots.txt` directly.
Candidates that failed are listed too, because a short verified list beats a long speculative one.

### Verified usable

| # | Source | Country | Members | Links to member site | Rendering | robots.txt | Hops to site |
|---|---|---|---:|---|---|---|---|
| **1** | **BVDW** — Bundesverband Digitale Wirtschaft | DE | **562 verified** | **direct** | server-rendered | `Disallow:` (blank — permitted) | **1** |
| 2 | IPA — Institute of Practitioners in Advertising | UK | ~237 | via profile page | server-rendered | permitted | 2 |
| 3 | Verband der Agenturen | DE | ~40 | via profile page | server-rendered | `Disallow:` blank | 2 |
| 4 | eco — Verband der Internetwirtschaft | DE | ~948 | via profile page | server-rendered | permitted | 2 |
| 5 | ASW — Allianz Schweizer Werbeagenturen | CH | ~28 | via profile page | server-rendered | permitted | 2 |

### Verified UNUSABLE — recorded so they are not retried

| Source | Reason |
|---|---|
| GWA (DE) | **JS/AJAX only.** Looked server-rendered under an AI fetch tool; plain `curl` returns an Alpine.js/Solr shell with no member list |
| DDV (DE) | Search-form only, no browsable list. `robots.txt` **disallows ClaudeBot by name** |
| DMA (UK) | Cloudflare-gated; directory returns **403**; robots blocks ClaudeBot/GPTBot |
| PRCA (UK) | Both domains return **403** |
| techUK | JS-only; raw HTML has no member links despite "945 results" |
| ADC Deutschland, Creativ Club Austria, BDÜ | **Individuals, not companies** — fails the member-company requirement |
| Bitkom, Architektenkammern | Poor ICP skew (large tech / individually licensed architects) |

The GWA case is the one worth remembering: **an AI fetch tool rendered content that plain
HTTP does not return.** Any future candidate must be verified with the same fetch the crawler
actually makes.

---

## 4. THE CHOICE — BVDW, AND WHY

**One source class is piloted: BVDW (German association directory, direct member links).**

| Reason | Evidence |
|---|---|
| **Largest verified new supply** | **512 domains not in the corpus**, from 562 members, verified by diffing against all 337 held domains |
| **Cheapest discovery in the candidate set** | **One fetch** returns all 562. Every other candidate needs a profile-page hop per member — 237–948 extra requests before crawling begins |
| **Already measured, not assumed** | The 50-member BVDW pilot is `imprint_scale_de`: 2.80 buyers/org, 2.66 useful/org — the densest measured class |
| **Statutory imprint** | §5 TMG obliges German commercial sites to name their Geschäftsführer with contact details. This is *why* German sources measure best |
| **Access is clean** | robots.txt `Disallow:` blank, HTTP 200, server-rendered, no Cloudflare, no login |
| **Adapter already fits** | Selector-driven parser (D-099); BVDW needs configuration, not new code |

**Honest caveat, stated before the pilot:** BVDW's *full* membership previously measured
**0.42 useful/request against the high band's 0.77** — 37 of 50 fell in a low band at 0.54
useful/org. The source is good; unfiltered selection was not. The acquisition-priority score
(D-084) exists for exactly this and is applied in the pilot.

**Not chosen, and why:** IPA is the strongest non-German option but costs a profile hop per
member (~237 extra requests) for 237 members. eco has the largest raw count but skews to
telcos and hosting providers — poor ICP fit — and also needs a hop. Both are the natural
second pilot **if** BVDW passes.

---

## 5. EXPECTED ECONOMICS

At the measured German rate (2.80 buyers/org, 0.143 accepted/org, 11.3 requests/org):

| Pilot size | Requests | Expected buyers | Expected accepted | Expected useful |
|---:|---:|---:|---:|---:|
| **100 orgs** | ~1,130 | ~280 | **~14** | ~266 |
| 512 (full, later) | ~5,800 | ~1,430 | ~73 | ~1,360 |

Against the baseline of **0.00638 accepted/request**, 100 organizations at the German rate
would yield **0.0124 accepted/request — roughly 1.9× baseline.** That is the hypothesis the
pilot tests, not a promise.

**Do not project the 512-organization row.** It assumes the marginal member converts like the
measured one, which is exactly what D-089 warned against. Milestone 2 (28 → 100 accepted) is
plausible from this source alone *if* the pilot holds; it is not assumed.

---

## 6. PILOT DESIGN

| Parameter | Value |
|---|---|
| Cohort | **100 new BVDW members**, deterministic by `sha256(domain)`, deduplicated against all 337 held domains |
| Discovery cost | **1 fetch** for the member page |
| Crawl | The existing pipeline, unchanged. No new crawl behaviour, no extra hops |
| Ramp | 50, then 50 — measured between, so a bad first half stops the second |
| Selection | Acquisition-priority score (D-084) applied, since unfiltered BVDW is the known weakness |
| Budget | ~1,130 HTTP requests |

### Measured at each ramp

organizations discovered → created → verified domain → qualified → buyers → person contacts
→ accepted; plus requests, actual HTTP requests, amplification, blocks, bans,
accepted/request, accepted/org, useful/request.

---

## 7. KILL CRITERIA — fixed before execution, not revisable after

**The pilot is killed if any of these is true:**

1. **accepted/request < 0.00638** — the current baseline. A new source that does not beat what
   we already have is not worth scaling.
2. **Any false employer attribution or fabricated person ships.** Not a threshold — one is a kill.
3. **Any critical or high live-invariant violation** appears and is attributable to the cohort.
4. **Fewer than 50 of 100** resolve a verified domain and qualify.
5. **Block rate above 5%** on `host_health`, or **any** new permanent ban.
6. **Recent-window amplification above 5.0×.**

**Strong pass** — scale to the remaining ~412 members:
- accepted/request **≥ 0.0096** (1.5× baseline), **or**
- useful/request ≥ baseline **and** ≥ 2.5 useful/org, giving materially larger supply at no
  quality cost.

**Weak pass** — hold, do not scale, pilot IPA next: between baseline and 1.5× baseline.

---

## 8. IMPLEMENTATION SEQUENCE

1. **Configure BVDW as an `association_directory` source.** Selector-driven parsing already
   exists (D-099); this is configuration plus a selector set for BVDW's markup.
2. **Negative attribution tests first** — the association itself, its sponsors, its platform
   vendor and social links must never become member organizations. Standing rule for every
   new source.
3. **Verify the parser against captured markup**, no network, as `parse_directory` allows.
4. **Ramp 1: 50 organizations.** Measure everything in §6. Check kill criteria.
5. **Ramp 2: 50 more**, only if ramp 1 passes.
6. **Run live invariants after each ramp.** A single false attribution stops the pilot.
7. **Record before/after in `ACQUISITION_PROGRESS.md`.**
8. Scale to the remaining ~412 only on a strong pass, through the existing cursor and 2-hourly
   sweep — no new scaling machinery.

---

## 9. WHAT THIS PLAN DOES NOT DO

- **No second source class in parallel.** IPA, eco, Verband der Agenturen and ASW are
  documented and ranked, and stay unimplemented until BVDW is measured.
- **No new crawl behaviour.** Same pipeline, same politeness, same budgets.
- **No acceptance-criteria change**, no weakening of identity, provenance or contact
  attribution. The Anna Ball defect is why: contact quality is not traded for volume.
- **No projection of the current 28/392 rate.** Every source is measured independently.
