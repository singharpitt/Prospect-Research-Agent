# Imprint at Scale — BVDW Pilot Results

A bounded 50-organization production pilot: statutory-imprint discovery scaled
through the BVDW member list, with zero-request JSON-LD company enrichment.

Measured on the live database after the cohort drained. Criteria are exactly as
pre-registered in `SMB_PROSPECT_STRATEGY.md`, unchanged after seeing the result.

---

## HEADLINE

**50 organizations → 42 qualified → 46 buyers → 42 useful prospects → 2 direct
person contacts.**

**Then: 10 of those 46 buyers (21.7%) are false.** After removing them, **36
buyers and 33 useful prospects — 0.239 per request.**

**The pilot FAILS all three kill criteria.** The headline failure is
attribution, not yield: a false record is the one thing this project treats as
worse than a missing one, and this cohort produced them at better than one in
five.

---

## 1. Cohort

**Source.** `https://www.bvdw.org/ueber-uns/mitglieder/` — the German digital
industry association's member list. One request, HTTP 200, 233,747 bytes,
robots.txt `Disallow:` (allow-all). **482 distinct member domains** extracted
from server-rendered HTML.

> A correction worth recording: I first measured this page as JavaScript-rendered
> with only 4 external hosts, and was wrong — I had not followed the 301 from
> `/mitglieder/`. The full membership is in the raw HTML.

**Selection rule, fixed before execution.** From the 482, exclude non-companies
(universities, federal agencies, platform domains) and any domain already in the
corpus → 462 eligible. Order by `sha256(domain)`, take the first 50. Hashing
rather than list order, for the same reason as the DBA pilot: the list is not
random, and the hash correlates with nothing being measured.

| Organization | Domain | Status | Buyers |
|---|---|---|---:|
| Framen | framen.com | active | 6 |
| Impact | impact.com | qualified | 6 |
| Verve | verve.com | qualified | 4 |
| Agma Mmc | agma-mmc.de | qualified | 3 |
| Osdatasolutions | osdatasolutions.de | qualified | 3 |
| Studio Gong | studio-gong.de | active | 3 |
| Consentmanager | consentmanager.de | qualified | 2 |
| Cynapsis | cynapsis.de | qualified | 2 |
| Factor Eleven | factor-eleven.de | qualified | 2 |
| Gen Up | gen-up.de | qualified | 2 |
| Influencersunited | influencersunited.de | qualified | 2 |
| Mediacoders | mediacoders.de | qualified | 2 |
| Quartermedia | quartermedia.de | qualified | 2 |
| Schoesslers | schoesslers.com | qualified | 2 |
| Agentical | agentical.de | qualified | 1 |
| Hightext | hightext.de | qualified | 1 |
| Mediaplus | mediaplus.com | qualified | 1 |
| Mediatrust | mediatrust.com | qualified | 1 |
| Valtech | valtech.de | qualified | 1 |
| Acxiom | acxiom.de | qualified | 0 |
| Adrule | (none) | rejected | 0 |
| Audienzz | audienzz.com | qualified | 0 |
| B2Bmg | b2bmg.com | qualified | 0 |
| Commandersact | commandersact.com | qualified | 0 |
| Daisycon | daisycon.com | qualified | 0 |
| Deutschlandcard | deutschlandcard.de | qualified | 0 |
| Diemediafabrik | diemediafabrik.de | qualified | 0 |
| Esome | esome.com | qualified | 0 |
| Flaschenpost | flaschenpost.de | qualified | 0 |
| Fraud0 | fraud0.com | qualified | 0 |
| Futuremarketing Network | (none) | rejected | 0 |
| Gearup Performance | (none) | rejected | 0 |
| Hallsof | hallsof.com | qualified | 0 |
| Highfivve | highfivve.com | qualified | 0 |
| Hshl | hshl.de | qualified | 0 |
| Lass Machen | lass-machen.me | qualified | 0 |
| Obi | (none) | rejected | 0 |
| Ogury | ogury.com | qualified | 0 |
| Paistry | paistry.tech | qualified | 0 |
| Pushfiremedia | pushfiremedia.de | qualified | 0 |
| Rtbhouse | rtbhouse.com | qualified | 0 |
| Seo Vergleich | (none) | rejected | 0 |
| Slace | slace.com | qualified | 0 |
| Socialbee | socialbee.org | qualified | 0 |
| Tiktok | (none) | rejected | 0 |
| Tradetracker | tradetracker.de | qualified | 0 |
| Ux3D | ux3d.io | qualified | 0 |
| Weleda | weleda.de | qualified | 0 |
| Wetter | wetter.com | qualified | 0 |
| Whyzer | whyzer.io | qualified | 0 |

---

## 2. Funnel

| Stage | Count | Rate |
|---|---:|---:|
| organizations admitted | 50 | — |
| domains resolved | 43 | 86% |
| ICP qualified | 42 | 84% |
| organizations yielding buyers | 21 | 50% of qualified |
| buyers discovered | 46 | 1.10 / qualified org |
| **useful human prospects** | **42** | **91% of buyers** |
| direct person contacts | **2** | 4.3% |
| company contacts | 40 | 87% |
| no-contact buyers | 4 | 8.7% |
| distinct URLs fetched | 138 | — |
| **useful prospects / request** | **0.304** | — |

Crawl health: no host blocked the crawler, no 429, no cooldown attributable to
this cohort.

---

## 3. Field coverage gained

Across the 50 new organizations:

| Field | Populated | Share |
|---|---:|---:|
| description | 32 | 64% |
| phone | 29 | 58% |
| company email | 25 | 50% |
| country | 21 | 42% |
| address | 17 | 34% |
| founded year | 4 | 8% |
| **company size** | **2** | **4%** |
| **industry** | **0** | **0%** |

JSON-LD enrichment also ran across the whole pre-existing corpus at zero
requests: `founded_year` 0→15, `headquarters_address` 23→40, `contact_email`
46→49, `phone` 42→46, `employee_count` 0→3.

---

## 4. Direct person contacts — both real, both verified

| Person | Title | Company | Email | Found on |
|---|---|---|---|---|
| Dimitri Gärtner | Managing Director & CEO | Framen | `dimitri@framen.com` | `framen.com/team/dimitri-gartner` |
| Andreas Lang | Managing Director | Studio Gong | `a.lang@studio-gong.de` | `studio-gong.de/kontakt/team` |

Both are `origin=observed`, both traced to the employer's own team page, both
with a local part naming the person. **Neither is inferred.** These are the
first direct contacts any German-imprint source has produced.

---

## 5. False attributions — 10 of 46 (21.7%)

### A. Page furniture stored as a person (7)

| Stored as | At | Actually |
|---|---|---|
| `Externe Links` | Agma MMC | "external links" — a nav heading |
| `Sitz der Gesellschaft` | Influencersunited | "registered office" — an imprint label |
| `Geschäftsführer der Studio Gong` | Studio Gong | "managing director of…" — a sentence |
| `der Studio Gong` | Studio Gong | an article fragment |
| `New Business Development` | Hightext | a department |
| `Power BI` | Mediacoders | a Microsoft product |
| `Omnichannel Zielgruppenansprache` | Osdatasolutions | a marketing slogan |

**All seven pass `looks_like_person_name`.** They are correctly-shaped
capitalised multi-word strings, and in German that shape is far more common in
page furniture than in English: every noun is capitalised, so "Sitz der
Gesellschaft" and "Externe Links" are structurally identical to "Andreas Lang".

The English-corpus guards do not transfer. `_NEVER_A_SURNAME` holds English role
nouns; `_ROLE_LEADING_WORDS` holds English title words. Neither contains
*Geschäftsführer*, *Sitz*, *Externe* or *Zielgruppenansprache*.

### B. Real person, wrong employer (3)

| Person | Actually works at | Stored at |
|---|---|---|
| Alex Johnson | Aligent (title says so) | Framen |
| Mathias Döpfner | Axel Springer | Framen |
| Brian Mun | Viant (title says so) | Mediatrust |

Two of the three **carry the real employer in their own title** — "CEO of
Aligent", "Director of Global Partnerships At Viant" — and the guard missed
both. `names_a_different_employer` only inspects a **comma-separated trailing
segment**: "Chief Operating Officer, Globex" is caught; "CEO of Aligent" and
"… At Viant" are not.

This is a genuine defect with a clear fix, and it is the more serious of the two
classes: a fabricated name is obviously wrong to any human reading the export,
while "Alex Johnson, CEO, Framen" looks perfectly correct and is not.

---

## 6. Pre-registered criteria — measured

| # | Success criterion | Target | Measured | |
|---|---|---:|---:|---|
| 1 | useful prospects / request | ≥ 0.50 | **0.304** | ✗ |
| 2 | useful prospects from 50 orgs | ≥ 60 | **42** | ✗ |
| 3 | company-contact coverage | ≥ 85% | **91.3%** | ✓ |
| 4 | size **or** industry populated | ≥ 25% | **4%** | ✗ |
| 5 | false attributions | 0 | **10** | ✗ |

| # | Kill criterion | Threshold | Measured | |
|---|---|---:|---:|---|
| 1 | useful/request below | 0.30 | **0.239** after cleanup | **KILL** |
| 2 | size/industry enrichment below | 15% | **4%** | **KILL** |
| 3 | any false attribution ships | 0 | **10** | **KILL** |

**All three kill criteria fire.** The thresholds are unchanged from
`SMB_PROSPECT_STRATEGY.md`, written before this ran.

Criterion 1 needs care, because the number moved when the data was corrected.
Counting every buyer the pilot produced, useful/request is **0.304** — clearing
0.30 by 0.004, which is a single buyer. Counting only the buyers that survive
attribution review, it is **0.239**.

The second number is the real one. A false record is not a prospect that needs
improving; it is not a prospect. Reporting 0.304 would mean scoring the source
on output it did not legitimately produce, and the 0.004 margin exists entirely
inside the error bar the false attributions create.

---

## 7. Comparison

All sources measured after the same attribution cleanup, so the comparison is
like-for-like.

| Source | Orgs | Qual | Requests | Buyers | Useful | Direct | Useful/req |
|---|---:|---:|---:|---:|---:|---:|---:|
| **imprint_pilot_de** (original 20) | 20 | 18 | 59 | 36 | 35 | 1 | **0.593** |
| greenhouse | 13 | 10 | 41 | 30 | 17 | 0 | 0.415 |
| operator_list | 10 | 7 | 57 | 20 | 18 | 5 | 0.316 |
| **imprint_scale_de** (this pilot) | 50 | 42 | 138 | 36 | 33 | **2** | **0.239** |
| dba_directory | 50 | 42 | 121 | 28 | 27 | 0 | 0.223 |

The original imprint figure moved from 0.627 to **0.593** during this review:
three of its rows carried page-furniture titles written before the prose cap
existed, and two of those named a different employer inside the title. Removing
them lowered the number this pilot is being compared against, which is the
honest direction to move it.

### Did it outperform the original German imprint source? **No — it halved it.**

0.239 against 0.593, on the same country, the same statute and the same
pipeline. The difference is which companies were selected.

The original 20 were **hand-picked SMB agencies and product companies** —
sipgate, netzstrategen, elbdudler, mindmatters. The BVDW cohort is a trade
association's full membership, which mixes the target shape with adtech
platforms, media groups and large corporates: Verve, Impact, Valtech, Mediaplus.
Those publish executive teams without imprints naming reachable individuals, and
they are where every wrong-employer attribution came from.

**The statute did not stop working. The company selection got worse.** Buyers
per qualified organization fell from 2.11 to 0.86.

---

# VERDICT

## 1. Should BVDW be scaled? **No.**

Two kill criteria fire, and the attribution failure alone is disqualifying. The
association list is a genuinely excellent *organization* source — 482 domains
for one request, allow-all robots, no blocking — and a poor *cohort* for this
ICP, because a trade body's membership is not size-filtered.

## 2. What exact fields did it add?

Per organization: description 32, phone 29, company email 25, country 21,
address 17, founded year 4, size 2, industry 0. Plus, corpus-wide at zero
requests: founded 0→15, address 23→40, email 46→49, phone 42→46, size 0→3.

## 3. What was the useful-prospect yield?

**42 useful prospects from 138 requests = 0.304 per request** as produced.
After removing the 10 false attributions and re-measuring: **33 useful
prospects = 0.239 per request** — barely above the DBA directory (0.223) and
well under the original imprint pilot (0.593).

## 4. Did it outperform German imprint discovery? **No.** 0.239 vs 0.593.

## 5. The single biggest remaining data gap

**Company size — 2 of 50 (4%), and 5 of 93 corpus-wide.**

Not industry, and not personal email. Size decides whether an SMB is worth
selling to at all, and the ICP is size-scoped, so every score is computed
against an unknown. It is the field that would change which organizations get
crawled, which makes it worth more than any field that merely decorates a record
already crawled.

JSON-LD cannot close it: `numberOfEmployees` appears on 3 of 93 organizations,
and the honest conclusion is that companies do not publish their headcount in
markup.

## 6. What should the next experiment be?

**Not a source. Fix attribution, then re-run this exact cohort.**

The pilot has already bought the organizations — 50 resolved, 42 qualified, on
disk, no further crawl needed. What it has not bought is a corpus anyone can
trust. Two defects, both narrow and both measured:

1. **`names_a_different_employer` must handle prepositional employers** — "of X",
   "at X", "bei X" — not only comma-separated ones. Three of the ten failures.
2. **The name validator has no German vocabulary.** Seven of the ten failures
   are German page furniture that is structurally indistinguishable from a name
   in a language where all nouns are capitalised. This needs a contextual rule
   (imprint labels, nav headings), not a word list — the same approach that
   fixed "VAT ID No" (D-063).

Re-running the cohort after both fixes costs **zero new requests** and yields a
directly comparable number. If false attributions reach zero and useful/request
recovers toward the original 0.593, the source is worth reconsidering **with an
SMB size filter**.
If they do not, the conclusion is that German-language extraction is not ready
and no German source should be scaled until it is.

---

## Independent review

An independent Opus review of the changed files found **ten defects, three
critical**, none of which the 543 lines of new tests had caught. All were
verified against live code before fixing.

| Severity | Defect | Status |
|---|---|---|
| **CRITICAL** | The own-owner exemption tested only for a comma, so testimonials separated by a dash, a pipe or a colon produced wrong-employer prospects | fixed, D-068 |
| **CRITICAL** | The field-label rule dropped every person on a `<strong>Name</strong>: Title` team card | fixed, D-069 |
| **CRITICAL** | `numberOfEmployees` accepted `{"value": 300000, "unitText": "customers"}` | fixed, D-070 |
| HIGH | JSON-LD regex was quadratic — 47s on one 547 KB page | fixed, D-071 |
| HIGH | An early `break` skipped the contact page's phone and email | fixed, D-072 |
| HIGH | `OrganizationRole` matched as a company and leaked a job title as the company name | fixed, D-072 |
| HIGH | "Sr. Director of Engineering" trimmed to "Sr" and dropped | fixed, D-072 |
| MEDIUM | `useful_prospects` ignored status and evidence, contradicting its own label | fixed |
| MEDIUM | Unbounded `@graph` walk | fixed, bounded |
| LOW | Nested `WebPage.publisher` organizations were missed | fixed |

Two of the three criticals were **introduced by my own fixes earlier in this
same round** — the exemption for a company quoting its own owner (D-062) and the
imprint label rule (D-063). Both were narrow fixes for real defects that opened
wider holes than they closed, and neither showed up in a test I wrote for them.

The label fix is worth its own line: correcting it recovered **organizations
yielding people 32 → 40 and distinct people 117 → 163** on the existing corpus.
Those were being silently dropped by a guard added to catch one string.

None of this changes the pilot's verdict. The false attributions counted above
were measured before the review and are not affected by these fixes; what the
review changes is whether the *next* run can be trusted.

---

## KILL CRITERION: **FAIL — 3 of 3 fired**

**Recommendation: do not scale BVDW. Fix attribution and re-measure the cohort
already acquired.**
