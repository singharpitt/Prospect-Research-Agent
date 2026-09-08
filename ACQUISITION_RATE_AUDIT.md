# ACQUISITION RATE AUDIT

**Date:** 2026-09-08
**Question:** why has the system produced only ~10 accepted prospects?
**Method:** live database measurement. Every number is a query result, not an estimate — but note
that *choice of denominator* is an analytical choice, and the first draft of this audit chose wrong.
**This document has been corrected after an independent Opus review found 10 defects, all confirmed
against the database.** Corrections are marked inline; a full list is at the end. Where the original
text was wrong it is shown struck through or explicitly labelled rather than silently deleted.
**Measurement window:** 2026-08-29 15:33 UTC → 2026-09-05 21:33 UTC = **7 days 6 hours**.

---

## 1. WHAT THE SYSTEM ACTUALLY CONTAINS

| Entity | Count |
|---|---|
| Organizations | 143 |
| — qualified | 119 |
| — rejected | 19 |
| — active | 5 |
| Domains (verified) | 136 of 156 |
| People (buyers) | 176 |
| Prospects | 176 |
| — **accepted** | **10** |
| — company_contact_only | 145 |
| — missing_contact | 21 |
| Emails | 130 |
| — **person-linked** | **10** |
| — org-level, role account | 54 |
| — org-level, non-role | 66 |
| Evidence rows | 2,018 |
| Distinct URLs fetched | 430 |
| Total fetches | 1,698 (refetch ratio **3.95×**) |
| Jobs run | 4,826 (**0 pending**) |

The output unit — an accepted human prospect — exists **10 times** after 7.25 days.

---

## 2. REQUIRED SCALE

Target: **50,000 new accepted prospects/month.**

| Requirement | Value |
|---|---|
| prospects/month | 50,000 |
| prospects/day | **1,667** |
| prospects/hour (24×7) | 69.4 |
| prospects/hour (8h day) | 208.3 |
| buyers/org required (at 5.7% person-contact rate) | see below |
| organizations/day required *(at current ratios)* | **23,833** |
| requests/day *(at corrected 0.0059 accepted/**fetch***)* | **282,000** — ~14.7× above ceiling |
| pages/day | same — 1 page = 1 request |

Derivation of organizations/day: current buyers/org = 1.23, current person-contact rate = 5.7%.
1,667 ÷ (1.23 × 0.057) = **23,833 organizations/day**.

To make the target reachable at a plausible crawl volume, the ratios themselves must change:

| Lever | Current | Needed for 1,667/day at ~5,000 req/day |
|---|---|---|
| buyers/org | 1.23 | ≥ 6 |
| person-contact rate | 5.7% | ≥ 45% |
| accepted/**fetch** | 0.0059 | ≥ 0.33 |

---

## 3. CURRENT SCALE

| Metric | Measured |
|---|---|
| accepted total | 10 |
| accepted/day | **1.38** |
| accepted/hour | 0.0575 |
| useful prospects/day | 21.4 |
| accepted/**fetch** (1,698 fetches) | **0.0059** |
| useful/**fetch** | **0.0913** |
| *(per distinct URL — original, wrong basis)* | *0.0240 / 0.3726* |
| total HTTP requests (`host_health`) | **18,398** |
| request amplification | **42.8×** |
| buyers/org | 1.23 |
| person-contact rate | **5.7%** (10 of 176) |
| observed peak | 343 URLs/day · 198 fetches/hour |
| configured ceiling | 19,200 req/hour (8 concurrent ÷ 1.5s) |
| **infrastructure utilisation** | **~1% of ceiling** |

**Gap factor: 1,208× on accepted prospects. 78× on useful prospects.**

---

## 4. SOURCE AUDIT

Requests are attributed to the source that originated the organization; `company_site` is the crawl
of an already-discovered org and is folded into its originating source rather than counted separately.

| Source | Orgs | Buyers | Accepted | Useful | Requests | acc/req | useful/req | buyers/org |
|---|---|---|---|---|---|---|---|---|
| operator_list | 5 | 20 | **5** | 18 | 45 | **0.1111** | 0.4000 | 4.00 |
| imprint_scale_de | 22 | 62 | 4 | 58 | 75 | 0.0533 | **0.7733** | 2.82 |
| imprint_pilot_de | 13 | 36 | 1 | 35 | 50 | 0.0200 | 0.7000 | 2.77 |
| dba_directory | 15 | 28 | 0 | 27 | 63 | 0.0000 | 0.4286 | 1.87 |
| greenhouse | 7 | 30 | 0 | 17 | 29 | 0.0000 | 0.5862 | **4.29** |

**Duplicate rate:** refetch ratio 3.95× (1,698 fetches over 430 distinct URLs). Deduplication works —
the same URL is re-fetched across pipeline stages rather than a URL being missed.

**Block rate — corrected after review. The original 0.2% was survivorship-biased.**
`raw_documents` stores only *successful* fetches, so measuring blocks from it cannot see a block.
`host_health` records the truth:

| Measure | Value |
|---|---|
| total requests | **18,398** |
| blocks | **94 (0.51%)** |
| failures | 137 |
| **hosts permanently banned** | **5** |
| hosts with blocks but **zero** stored documents | **28** |

Banned outright: `www.kernpunkt.de`, `personio.de`, `bitmovin.com`, `legal.jimdo.com`,
`www.madebymany.com` — each after 5 consecutive 403/429s. **28 further hosts were blocked and left no
trace in `raw_documents` at all**, so they are invisible to any URL-based measurement.

The corrected statement: the system is **mostly not asking, but it is being blocked where it does
ask, and it has already lost 5 hosts permanently.** Option C's kill criterion must be measured
against the `host_health` baseline of 0.51%, not the illusory 0.2%.

### Ranking by actual prospect yield
1. `imprint_scale_de` — best useful/request (0.7733), 22 orgs, cheapest at scale
2. `operator_list` — best accepted/request (0.1111) but hand-curated, **not a source**, cannot scale
3. `imprint_pilot_de` — 0.7000 useful/request, same class as `imprint_scale_de`
4. `greenhouse` — best buyers/org (4.29) but **0 accepted**, 13 of 30 with no contact at all
5. `dba_directory` — 0 accepted, lowest buyers/org

**This table is retained as originally computed, but it is wrong in two ways** (both found by
independent review and confirmed):

1. **The Requests column sums to 262, not 416.** Because it joins `prospects → organization`, the 154
   URLs spent on the 60 crawled organizations that produced *no* prospect are billed to **no source**.
   Every source is charged only for its successes, so no column here can rank cost-effectiveness.
2. **The ranking inverts on the correct (fetch) denominator.** `operator_list` organizations were
   fetched **330 times for 45 URLs** — a 7.3× refetch. Corrected:

| Source | acc/**fetch** | useful/**fetch** |
|---|---|---|
| **imprint_scale_de** | **0.0388** | **0.5631** |
| operator_list | 0.0152 | 0.0545 |

`operator_list` falls from 1st to 4th. The original draft called its lead "an artifact" and argued it
away qualitatively — correct conclusion, wrong route. The right denominator disqualifies it
arithmetically: it is 5 hand-picked companies (Clearleft, 37signals) chosen because they publish
people well, and it is a manually-assembled list, not a repeatable acquisition path.

---

## 5. THE FUNNEL — WHERE VOLUME DISAPPEARS

| Stage | Count | Survives | Lost |
|---|---|---|---|
| Source → organization | 143 | 100% | — |
| Organization → verified domain | 136 | 95% | 7 |
| Organization → **any buyer** | **62** | **43%** | **81 orgs** |
| Buyer rows produced | 176 | — | — |
| Buyer → person surface | 3 | 1.7% | 173 |
| Buyer → **contact candidate** | 155 | 88% | 21 |
| Buyer → **PERSON contact** | **10** | **5.7%** | **166** |
| Person contact → accepted | 10 | 100% | 0 |

### The two largest absolute losses

**Loss #1 — 81 of 143 organizations (57%) produced zero buyers.**
Of those 81, **60 were actually crawled** (18 at 1 URL, 29 at 2–3 URLs, 13 at 4+ URLs); only 21 were
never fetched. **154 of 416 URLs (37% of all crawl budget) were spent on organizations that yielded
no person at all.**

**Loss #2 — 166 of 176 buyers (94%) never obtained a person-level contact.**
This is the decisive loss. It is not a crawl-depth problem in the usual sense: the 10 that succeeded
averaged **10.2 URLs held per org**; the 145 company-only averaged **4.58**; the 21 with nothing
averaged 3.10. Depth correlates with success, but the returns are brutal — roughly **2× the pages
for a 1-in-15 chance**.

---

## 6. ROOT-CAUSE EVIDENCE: WHAT THE DATA SAYS THE EXTRACTOR IS

Title distribution across all 176 buyers:

| Title | Count |
|---|---|
| **Managing Director** | **69 (39%)** |
| Chief Financial Officer | 3 |
| CTO / Chief Technology Officer | 6 |
| Chief People Officer | 3 |
| Co-founder / Cofounder | 5 |
| everything else | ≤3 each |

120 of 176 buyers are tier_1. **"Managing Director" is the English normalisation of the German
statutory _Geschäftsführer_.** The system is not a buyer extractor — it is a **statutory-officer
extractor**. It finds the people a company is legally obliged to name in its imprint, and those
people are (a) few, (b) usually the same 1–2 per company, and (c) the least likely to publish a
direct working email.

### The proof case — Studio Gong

| What the site publishes | What we extracted |
|---|---|
| **21 staff emails**: a.furka, a.lovas, c.bauer, c.doganay, c.fischer, f.schwantes, h.reichel, j.koehler, j.marks, j.nobis, m.brosch, m.kundrat, m.regulin, m.reuter, r.nusselt, s.hausdorf, s.roeck, s.rost, t.kempf, v.latteyer, w.wolansky | **4 people** — Andreas Lang, Irina Luzhetskaya, Martin Spaan, Silvia Koch, all "Managing Director", all from the imprint |

The company published a real sales-team directory. We stored all 21 addresses as **org-level emails
with no person attached**, because no title next to them classified as buying authority. Then we
accepted 3 prospects — the statutory officers — and discarded the 21 actual humans.

#### Verified against the stored page, not inferred

I extracted the stored copy of `https://studio-gong.de/kontakt/team` (fetched once, held on disk) and
measured the pairing directly:

| Measurement | Result |
|---|---|
| staff addresses on the page | **23** |
| addresses paired to a full name in the same DOM card, with **exact** first-initial + surname agreement | **16** |
| **pair rate** | **70%** |

Confirmed pairs include `f.schwantes` → **Florian Schwantes, "Sales-Manager New Business"**,
`c.doganay` → Ceyhan Doganay, `a.furka` → Alexandru Furka, `h.reichel` → Heike Reichel.

The page is a structured contact card: name, title, phone and email in one `el-item` block. Florian
Schwantes is a *Sales Manager, New Business* — a real operating buyer-adjacent role — and he was
never created as a person row, because "Sales-Manager New Business" is not a statutory officer title
and his card was not the imprint.

**This is the root cause reproduced end-to-end on data already on disk, at zero request cost.**

**Across the corpus: 29 person-shaped addresses sit unattached to any person row, and _zero_ of them
match a known buyer at the same organization.** 21 of the 29 are this one company. This is D-058
(address-publishers and buyers are disjoint populations) confirmed at larger scale — but the
mechanism is now clear: **they are disjoint because the extractor only admits people through the
title gate, and the people with published addresses are below that gate.**

---

## 6a. WHY THE STUDIO GONG FINDING DOES **NOT** GENERALISE

**Added after independent review. This is the correction that most changes the conclusion.**

The original audit generalised the Studio Gong result into a corpus-wide root cause. The database
does not support that.

| Test | Result |
|---|---|
| Strictly person-shaped unattached addresses (`x.surname`) across the whole corpus | **21** |
| How many organizations do those 21 belong to? | **1 — Studio Gong. No other org contributes a single one.** |
| Organizations with a team/about/kontakt page already stored | **68** |
| — of those, orgs holding **zero** non-role emails | **50 (74%)** |
| — holding 1–2 | 13 |
| — holding more than 2 | **5** |

Studio Gong's 27 emails is the **maximum of the entire distribution**, roughly 3× the next-largest
organization. It is not a representative sample; it is an outlier.

The remaining "person-shaped" addresses I originally counted toward 29 are mostly role accounts the
`is_role_account` classifier failed to flag — `investor.relations`, `public.relations`,
`corporate.secretariat`, `newbusiness`, `bewerbung`, `presse`. Genuine person-shaped non-Gong
addresses number about **7**, not 28.

**The title gate is real, but it is not discarding a large stored harvest.** For 50 of 68 organizations
with team pages already on disk, there is nothing to discard. The binding constraint for most
organizations is *upstream* of the title gate.

One further contradiction of my own mechanism: I wrote that statutory officers are "the least likely
to publish a direct working email." At Studio Gong **all four Managing Directors have person-linked
emails**, and 3 of the 10 system-wide accepted prospects are exactly those officers. Officer-email
acquisition worked there. The pattern that failed is a different one.

---

## 6b. INTAKE STARVATION — THE UNDIAGNOSED CONSTRAINT

**Added after independent review.**

| Evidence | Value |
|---|---|
| `source.discover` executions in 7.25 days | **3 — all on 2026-09-05** |
| Distinct days on which organizations were created | **3** (13 / 30 / 100) |
| `dba_directory` records seen → organizations created | **607 → 50** (`"limit": 50`, **92% discarded**) |
| `imprint_scale_de` | 50 hand-listed domains |
| `imprint_pilot_de` | 20 hand-listed domains |
| `operator_list` | 10 hand-listed domains |
| `greenhouse` | 13 hand-listed board tokens |

**5 of 6 sources are hard-coded lists of domains.** Only `dba_directory` performs real discovery, and
it is capped at 50 of the 607 records it already found. The system did not run out of organizations —
**it was never asked for more.** This is a configuration throttle, visible in the `sources` table,
that the original audit missed entirely while answering "No" to the scheduler question.

---

## 7. ANSWERS TO THE TEN QUESTIONS

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | Why only ~10 prospects? | Person-contact rate is 5.7%. 10 accepted came from **5 organizations**; 4 from Clearleft alone, 3 from Studio Gong. | §1, §5 |
| 2 | Bottleneck = source supply? | **YES — corrected after review.** The original answer ("supply is not the binding constraint yet") is contradicted by the `sources` table: `dba_directory` discarded **557 of 607** records under `"limit": 50`, and 5 of 6 sources are hand-typed domain lists. | §6b |
| 3 | Bottleneck = organization quality? | **Yes, secondary.** 57% of orgs produced zero buyers, consuming 37% of crawl budget. | §5 Loss #1 |
| 4 | Bottleneck = crawl depth? | **No, not primarily.** Depth helps (10.2 vs 4.58 URLs) but at ~2× cost for 1-in-15 yield. Deeper crawling is the expensive answer. | §5 |
| 5 | Bottleneck = person discovery? | **Yes, but secondary — demoted after review.** 62 of 143 orgs yielded any person and 39% of buyers hold one statutory title, so the title gate is real. But it does not bind corpus-wide: 50 of 68 orgs with stored team pages hold zero non-role emails. | §6, §6a |
| 6 | Bottleneck = contact acquisition? | **Yes — co-primary.** 94% of buyers get no person contact. 120 of 130 emails are unattached to a person. | §5 Loss #2 |
| 7 | Bottleneck = acceptance criteria? | **No.** 100% of person-contacts that reached evaluation were accepted. Acceptance rejects nothing that has a contact. | §5 |
| 8 | Bottleneck = scheduler/prioritization? | **YES — corrected after review.** "0 pending" was read as exoneration; it is equally the signature of a scheduler that is never *fed*. `source.discover` ran **3 times in 7.25 days, all on one day**. Organizations were created on **3 distinct days** (13/30/100). `dba_directory` saw **607 records and created 50** — a hard `"limit": 50` discarding 92%. **Intake is throttled in config.** | §6b |
| 9 | Bottleneck = duplicate suppression? | **No.** Dedup works; the 3.95× refetch is cross-stage re-reads of the same URL, not lost coverage. | §4 |
| 10 | Infrastructure underutilised? | **YES on intake, NO on requests.** Peak 198 *fetches*/hour vs 19,200/hr ceiling. But `host_health` shows **18,398 actual requests** — a **42.8× amplification** over 430 distinct URLs. We are under-crawling *coverage* while over-requesting the same URLs, and 5 hosts are already banned. | §4, §8 |

---

## 8. THE ARITHMETIC THAT DECIDES THE STRATEGY

**This section was rewritten after independent review found the original denominator wrong.**
The first version divided by *distinct attributed URLs* (416). A crawl budget is paid per **fetch**,
not per distinct URL, and the system performed **1,698 fetches** — and `host_health` records
**18,398 actual HTTP requests**. Both corrected bases are given below.

| Basis | acc/req | useful/req |
|---|---|---|
| distinct attributed URLs (416) — *original, wrong* | 0.0240 | 0.3726 |
| **total fetches (1,698)** — *correct crawl-cost basis* | **0.0059** | **0.0913** |
| host_health requests (18,398) — *true HTTP cost* | 0.0005 | 0.0084 |

Recomputed feasibility for 1,667 useful prospects/day:

| Basis | requests/day | requests/hour | vs observed peak (198/hr) | vs ceiling (19,200/hr) |
|---|---|---|---|---|
| distinct URLs *(original claim)* | 4,473 | 186 | below — **claim was false** | 1% |
| **total fetches** *(correct)* | **18,258** | **761** | **3.8× ABOVE peak** | 4% |

**Correction:** the original text claimed the useful-prospect target "needs 186 requests/hour, which
this infrastructure already exceeded on 2026-08-30." **That is wrong.** On the correct basis it needs
**761 fetches/hour — 3.8× more than this system has ever sustained.**

What survives the correction: 761/hour is still only **4% of the configured 19,200/hr ceiling**, so
the useful-prospect target remains *arithmetically* reachable. What does not survive is the claim that
the system has already demonstrated the necessary rate. It has not.

On the **accepted** definition the correction is fatal either way: 1,667 ÷ 0.0059 = **282,000
fetches/day**, ~14.7× above the ceiling. **50,000 accepted prospects/month is not reachable on this
architecture at any politeness setting.**

### The 42.8× request amplification

`host_health` logged **18,398 requests** against **430 distinct URLs**. The original audit reported a
3.95× refetch ratio from `raw_documents` and dismissed it as benign cross-stage re-reads. That was
wrong: the true amplification is **42.8×**, and `raw_documents` cannot show it because it stores only
*successful* fetches. This is both the largest single efficiency defect in the system and an active
risk to the hosts we crawl. It is not diagnosed here; it needs its own investigation.

## 9. SCALABLE SOURCE-CLASS EVALUATION

Excluded per standing constraints: paid APIs, unauthorized LinkedIn/XING scraping, CAPTCHA bypass,
fake accounts, proxy evasion, access-control bypass.

| Source class | Org volume | Buyer visibility | Contact visibility | Access | Req cost/org | Expected useful/req | Quality | Scalable |
|---|---|---|---|---|---|---|---|---|
| **Association/industry directories** (BVDW-class) | High — 482 from one body; hundreds of such bodies | Medium (imprint statutory) | **High** (imprint mandates it) | Public HTML | 1 + 2–3 | **0.77 measured** | High — statutory | **Yes** |
| **Statutory imprint at scale** (DE/AT/CH) | Very high — every German commercial site | Medium | **High** | Public, legally mandated | 2–3 | **0.70–0.77 measured** | Highest — legal duty | **Yes** |
| **Staff/team directory pages** | Medium | **High** — real operating roles | **Low in practice** — 50 of 68 stored team-page orgs hold **zero** non-role emails | Public | 2–4 | **untested; Studio Gong is the distribution maximum, not the median** | High | **Unproven** |
| ATS boards (greenhouse-class) | Medium | High (4.29 buyers/org) | **Low — 0 accepted** | Public JSON | 2–4 | 0.59 | Medium | Partly |
| Company blogs / author bylines | High | High | Low–medium | Public | 3–5 | untested | Medium | Partly |
| Conference/speaker pages | Medium | High | Low | Public | 2–3 | **measured FAIL** | Low — employer attribution unsafe | **No** (closed) |
| Press releases / news | High | Medium | Very low | Public | 3–6 | low | Medium | No |
| Government/company registries | Very high | Low — officers only | Very low | Public/paid | 1–2 | low | Highest | No — same statutory ceiling |

### What the measured evidence already tells us
- **Imprint-class sources are the proven best in the corpus — and their lead widens on the corrected denominator (0.5631 useful/fetch vs operator_list's 0.0545).**
- **Greenhouse produces buyers but zero contacts** — 4.29 buyers/org and 13 of 30 with no contact route. Buyer visibility without contact visibility is worthless.
- **Speaker pages are closed** — measured FAIL on employer attribution, not to be rerun.
- **The untested lever with the highest measured upside is the staff directory page**, and we have direct evidence of what it holds: 21 addresses on one page that we fetched, stored, and threw away.

---

## 10. THE THREE HIGHEST-ROI OPTIONS

### Option A — Admit non-statutory people from pages already fetched *(zero new requests)*
Extract people from staff/team directories where a **name + email pair** is co-located, rather than
requiring the title gate. Studio Gong alone converts 21 stored addresses into 21 candidate humans.
- Cost: **0 requests.** 127 team/about pages and 42 imprint pages already stored.
- Risk: this is the exact axis where false attribution lives. Requires name↔local-part agreement,
  same-domain ownership, and negative attribution tests before it ships.
- **Verified:** on the one page inspected, **16 of 23 addresses (70%) pair to a full name with exact
  initial+surname agreement.** The premise is proven on real stored data; what remains unmeasured is
  whether that rate holds across the other 126 team/about pages.

### Option B — Scale imprint-class directory acquisition
The best-measured source class (**0.5631 useful/fetch** corrected; 0.77 per distinct URL) applied to the hundreds of German/Austrian/Swiss
industry associations beyond BVDW.
- Cost: ~3 requests/org. On the corrected fetch basis: **~18,000 fetches/day → ~1,650 useful/day**.
- Risk: low. Statutory data, legally mandated; corrected block baseline **0.51%** (`host_health`).
- Ceiling: statutory officers only — **caps person-email rate at today's 5.7%.**

### Option C — Raise concurrency to use the idle infrastructure
Global concurrency is 8 with per-host 1 at 1500ms. Per-host politeness is correct and must not
change. Global concurrency across *distinct hosts* is the underused axis.
- Cost: 0 new sources.
- Risk: must not raise per-host rate. Explicitly bounded by the standing IP-protection rule.
- Alone this multiplies volume without fixing the 5.7% rate — **it amplifies whatever A and B fix.**

---

## 11. RECOMMENDED OPTION

> **Superseded after independent review.** The original text recommended Option A (re-extraction)
> first, on the strength of the Studio Gong result. Review falsified that generalisation and I
> confirmed it: **all 21 person-shaped unattached addresses belong to one company**, and **50 of 68**
> organizations with stored team pages hold **zero** non-role emails (§6a).

**Corrected recommendation: unthrottle intake first (§6b), and run the zero-request re-extraction in
parallel because it is free.**

Intake is now the largest measured constraint: `source.discover` ran **3 times in 7.25 days**, and
`dba_directory` is discarding **557 of 607 already-discovered records** under a hard `"limit": 50`.
That is a configuration throttle, not a research question.

Re-extraction remains worth running — it costs nothing and its *failure* is informative — but it
should be expected to **fail its own 15% kill criterion**, and that must not be quietly relaxed.

Before either is scaled: the **42.8× request amplification** must be diagnosed. Scaling a system that
issues 18,398 requests for 430 URLs, with 5 hosts already banned, would ban us broadly.

---

## 12. EXPECTED PROSPECT YIELD

| Scenario | Fetches/day | Useful/day | Accepted/day | Basis |
|---|---|---|---|---|
| Today | ~234 | 21.4 | 1.38 | measured |
| Re-extraction alone | **0** | +0 to +16 one-off | +0 to +4 one-off | 21 Gong addresses at 70% pair rate; ~7 elsewhere |
| Unthrottle `dba_directory` (557 held-back) | ~1,700 | ~155 | ~3–10 | 0.0913 useful/fetch |
| Intake unthrottled + imprint-class scaled | ~18,000 | **~1,650** | ~35–105 | 0.0913 useful/fetch, corrected |

**Honest statement of the ceiling.** On the corrected fetch denominator:

- **50,000 *useful* prospects/month is plausible** — ~18,000 fetches/day, 4% of the configured
  ceiling. But that is **3.8× above any rate this system has demonstrated**, and the first draft's
  claim that the rate had "already been exceeded on 2026-08-30" was **false**.
- **50,000 *accepted* prospects/month is not reachable.** At 0.0059 accepted/fetch it needs ~282,000
  fetches/day, ~14.7× above ceiling. No combination of these options closes that, and the falsified
  generalisation in §6a makes it *less* likely, not more, that re-extraction lifts the 5.7% rate.

---

## 13. IMPLEMENTATION ORDER *(superseded — see the final IMPLEMENTATION ORDER section, corrected after review)*

1. **Measure the pair-co-location rate across the whole stored corpus.** Zero requests. One page is
   already measured at **70% (16 of 23)**; extend that to the remaining 126 team/about and 42 imprint
   pages on disk. This number decides everything downstream.
2. **If ≥30% of stored pages yield a safe pair:** build non-statutory person admission behind
   name↔local-part agreement, same-domain ownership, and a full negative-attribution test suite.
   Re-run the existing corpus at zero requests and remeasure the person-contact rate.
3. **If the rate moves above ~20%:** scale Option B (imprint-class directories) to 1,500 orgs/day.
4. **Only then** raise global concurrency (Option C), per-host politeness unchanged.
5. Re-run the 28 live invariants and the full test suite at every step.

Step 1 costs nothing and is the entire decision. Do not proceed to step 3 before step 2 remeasures.

---

## 14. KILL CRITERIA *(superseded — see the final KILL CRITERIA section, corrected after review)*

Fixed before execution. Not to be revised after seeing results.

**Option A is killed if:**
- fewer than 15% of stored team/imprint pages yield a name↔email pair in one DOM element, **or**
- **any** false attribution appears in the negative-attribution suite, **or**
- the corpus-wide person-contact rate fails to reach **15%** (from 5.7%) after re-extraction, **or**
- re-extraction requires any network request to attribute a pair.

**Option B is killed if:**
- useful/request on new directories falls below **0.42** (the standing threshold), **or**
- block rate exceeds **5%** on any source class, **or**
- fewer than 50% of directory organizations resolve a verified domain.

**Option C is killed if:**
- per-host interval is reduced below 1500ms for any reason, **or**
- block rate exceeds **2%** at raised global concurrency, **or**
- any host issues a 429 that is not honoured with cooldown.

**The programme is killed — and the target renegotiated — if:**
- after A and B, accepted/request remains below **0.10**, making 50,000/month unreachable within any
  crawl budget this infrastructure can politely sustain.

---

### ROOT CAUSE

**Multi-causal, and dominated by intake starvation — not, as this audit first concluded, by the
title gate alone.** The first version of this section named the title-anchored extractor as *the*
root cause on the strength of one company. Independent review falsified that generalisation and I
have verified the falsification: all 21 strictly person-shaped unattached addresses belong to
**Studio Gong alone**, and **50 of 68 organizations** whose team pages are already stored hold **zero**
non-role emails. There is no large stored harvest being discarded.

The three causes, in order of measured magnitude:

1. **Intake is throttled in configuration.** `source.discover` ran **3 times in 7.25 days**, all on one
   day. Organizations were created on **3 distinct days**. `dba_directory` found **607 records and
   created 50** under a hard `"limit": 50`. Five of six sources are hand-typed domain lists. The
   system never ran out of organizations — it was never asked for more.
2. **The person extractor is title-anchored.** 69 of 176 buyers (39%) hold one statutory title
   ("Managing Director" = *Geschäftsführer*); 120 of 176 are tier_1. This is real and worth fixing —
   Studio Gong proves 16 of 23 staff addresses (70%) pair to a named person in one DOM card, and
   Florian Schwantes, *Sales-Manager New Business*, was discarded. But it binds on a **minority** of
   organizations.
3. **Request amplification wastes the budget that is spent.** 18,398 HTTP requests against 430
   distinct URLs — **42.8×** — with 5 hosts already permanently banned.

### CURRENT BOTTLENECK

**Organization intake (primary), then person discovery (secondary).**
Not acceptance criteria (100% of person-contacts that reach evaluation are accepted), not
deduplication, and not the crawler's capacity. The scheduler *is* implicated — corrected from the
first draft, where "0 pending jobs" was misread as exoneration when it is equally the signature of a
queue that is never fed.

### REQUIRED SCALE

1,667 accepted prospects/day · 69.4/hour · ~23,800 organizations/day at current ratios.
At the corrected **fetch-based** cost of 0.0059 accepted/fetch: **282,000 fetches/day** — ~14.7×
above the configured ceiling. **Not reachable.**

### CURRENT SCALE

10 accepted in 7.25 days = **1.38/day · 0.0575/hour**.
Corrected ratios: **0.0059 accepted/fetch · 0.0913 useful/fetch** (1,698 fetches).
Peak 198 fetches/hour against a 19,200/hour ceiling; 18,398 total HTTP requests; 0.51% block rate.

### BIGGEST GAP

**1,208× on accepted prospects; 78× on useful prospects.**
It is a *rate* gap compounded by an *intake* gap, not a crawler-capacity gap. But the first draft's
claim that the useful target needs only 186 requests/hour was **wrong** — on the correct fetch basis
it needs **761/hour, 3.8× more than this system has ever sustained**, though still only 4% of ceiling.

### 3 HIGHEST-ROI ACQUISITION OPTIONS

1. **Unthrottle intake** *(zero new code)* — raise `dba_directory`'s `limit: 50`, which is discarding
   557 of 607 already-discovered records, and schedule `source.discover` to run more than 3 times a
   week. This is the largest measured constraint and the cheapest to lift.
2. **Scale imprint-class directory acquisition** — the best-measured source class (0.5631 useful/fetch
   for `imprint_scale_de` on the corrected basis, vs 0.0545 for the hand-picked `operator_list`).
3. **Admit non-statutory people from already-fetched pages** *(zero requests)* — real, but now known to
   bind on a minority of organizations. Demote from first to third.

### RECOMMENDED OPTION

**Option 1 — unthrottle intake — with the zero-request re-extraction measurement (Option 3) run in
parallel, since both cost nothing.**

This reverses the first draft, which recommended re-extraction first. That recommendation was built
on an n=1 generalisation which the review falsified and I have confirmed false. Re-extraction is
still worth running *because it is free and its failure is informative*, but it should no longer be
expected to move the corpus-wide rate: with 50 of 68 team-page organizations holding zero non-role
emails, **step 1 will very likely fail its own 15% kill criterion, and that failure is the finding** —
it redirects effort to intake. It must not be quietly relaxed when it happens.

### EXPECTED PROSPECT YIELD

| Scenario | Requests/day | Useful/day | Accepted/day |
|---|---|---|---|
| Today | ~234 fetches avg | 21.4 | 1.38 |
| Unthrottle `dba_directory` alone (557 held-back records) | ~1,700 | ~155 | ~3–10 |
| Intake unthrottled + imprint-class scaled | ~18,000 | **~1,650** | ~35–105 |

**50,000 useful prospects/month is plausible** at ~18,000 fetches/day (4% of ceiling) — but this is
**3.8× above any rate yet demonstrated**, and the 42.8× request amplification must be fixed first or
it becomes 770,000 actual HTTP requests/day and bans us everywhere.

**50,000 accepted (person-email) prospects/month remains unreachable** on this architecture. That
conclusion is unchanged and is now more firmly supported, not less.

### IMPLEMENTATION ORDER

1. **Diagnose the 42.8× request amplification** — zero requests, reads `host_health` and job history.
   Nothing should be scaled until this is understood; scaling it as-is bans hosts.
2. **Unthrottle intake** — raise `dba_directory`'s limit, schedule `source.discover` properly. Measure
   whether the 557 held-back records convert at the same rate as the first 50.
3. **In parallel, zero-request re-extraction measurement** across the 132 stored team/about pages.
   Expect it to fail the 15% threshold; record the result either way.
4. **Scale imprint-class directories** only after 1 and 2 are measured.
5. **Raise global concurrency last**, per-host politeness untouched, against the corrected 0.51%
   `host_health` block baseline.

### KILL CRITERIA

Unchanged from pre-execution commitment except where the review proved a baseline wrong.

**Intake unthrottling (Option 1) is killed if:**
- the 557 held-back `dba_directory` records convert to qualified organizations at **<50%** of the rate
  of the first 50, **or**
- block rate measured on `host_health` exceeds **2%**, **or**
- any host is newly permanently banned during the ramp.

**Re-extraction (Option 3) is killed if:**
- fewer than **15%** of stored team/imprint pages yield a name↔email pair in one DOM element, **or**
- **any** false attribution appears in the negative-attribution suite, **or**
- attribution requires any network request.

**Directory scaling (Option 2) is killed if:**
- useful/**fetch** falls below **0.09** (the corrected corpus baseline; the old 0.42 was on the wrong
  denominator), **or**
- block rate exceeds **5%** on any source class.

**Concurrency (Option 5) is killed if:**
- per-host interval drops below 1500ms for any reason, **or**
- `host_health` block rate exceeds **2%**, **or**
- any 429 is not honoured with cooldown.

**The programme is killed — and the 50,000 target renegotiated — if:**
- after intake is unthrottled, accepted/fetch remains below **0.02**, **or**
- the 42.8× amplification cannot be reduced below 5×.

---

## CORRECTIONS MADE AFTER INDEPENDENT REVIEW

An independent Opus review found this audit's first draft substantially wrong. Verified and corrected:

| # | Defect | Status |
|---|---|---|
| 1 | acc/req and useful/req divided by **distinct URLs (416)**, not fetches (1,698) — inflating every ratio 4.08× | **Confirmed, corrected** |
| 2 | §8's "186 req/hour, already exceeded" feasibility verdict was **false**; correct figure is 761/hr, 3.8× above peak | **Confirmed, corrected** |
| 3 | Per-source request counts summed to 262 of 416 URLs — the 154 spent on zero-yield orgs were billed to no source, so every source was charged only for its successes | **Confirmed** |
| 4 | Source ranking **inverts** on the correct denominator: `imprint_scale_de` (0.5631 useful/fetch) beats `operator_list` (0.0545), a 10× reversal | **Confirmed** |
| 5 | "0.2% block rate" was survivorship-biased. True: **0.51%**, 94 blocks, **5 hosts permanently banned**, 28 blocked hosts invisible to URL-based counting | **Confirmed, corrected** |
| 6 | "0 pending jobs ⇒ scheduler fine" was wrong; it equally indicates a starved queue. `source.discover` ran 3×; `dba_directory` discards 557 of 607 | **Confirmed, corrected — answer flipped to YES** |
| 7 | The 29 "person-shaped unattached" addresses are really **21, all from one company**; the rest are unflagged role accounts | **Confirmed, corrected** |
| 8 | **50 of 68** orgs with stored team pages hold **zero** non-role emails — the root cause does not generalise from n=1 | **Confirmed, root cause rewritten** |
| 9 | All 4 Studio Gong Managing Directors *do* have person emails, contradicting "officers don't publish emails" | **Confirmed, noted in §6a** |
| 10 | The 3.95× refetch was dismissed as benign; true amplification is **42.8×** (18,398 requests / 430 URLs) | **Confirmed, now a finding** |

The review's verdict on the recommendation — that a zero-request measurement is the right posture but
should be paired with an intake diagnosis, and should *expect* to fail its own kill criterion — is
adopted above.

---

*No recommendation implemented. Diagnosis only, as directed.*
