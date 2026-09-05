# DBA Pilot Results

A bounded 50-organization production pilot of the Design Business Association
member directory as an organization discovery source.

Every number below was read from the live database after the pipeline drained.
Nothing is projected.

---

## HEADLINE

**50 organizations → 41 qualified → 29 buyers → 0 accepted prospects.**

The pilot produced one accepted prospect during the run. It was **false**, and
correcting it is the most valuable thing this pilot did.

---

## 1. Pilot cohort

**Selection rule, fixed before any outcome was known.** Parse the directory,
keep entries with a resolvable website, deduplicate by registrable domain, order
by `sha256(domain)`, take the first 50.

Hashing rather than directory order because the directory is alphabetical:
taking the first 50 would have selected every agency whose name begins with a
symbol or digit — a cohort sharing a naming convention. The hash correlates with
nothing being measured, and **specifically not with whether the agency already
publishes a team page**, which would have manufactured the result.

- 304 member blocks parsed
- 300 with a resolvable website (4 listed none)
- 300 after deduplication by domain (**no duplicates in this directory**)
- 0 already present in the corpus (**no overlap with the existing 43 orgs**)
- **50 admitted.** The bound held exactly; the adapter yielded 50 and stopped.

| Organization | Domain | Status | ICP | Buyers |
|---|---|---|---:|---:|
| Haleon | haleon.com | qualified | 38.3 | 6 |
| BrandOpus LLP | brandopus.com | qualified | 38.3 | 4 |
| Contrast | thebrandcontrast.com | qualified | 38.3 | 3 |
| Osch | oschdesign.com | qualified | 38.3 | 3 |
| Icon Creative Design | iconcreativedesign.com | qualified | 38.3 | 2 |
| Osborne Pike Ltd | osbornepike.co.uk | qualified | 38.3 | 2 |
| WOOD&HAM Ltd. | woodandham.co.uk | qualified | 38.3 | 2 |
| Design4Retail Ltd | design4retail.co.uk | qualified | 38.3 | 1 |
| Dusted | dusted.com | qualified | 38.3 | 1 |
| FutureBrand | futurebrand.com | qualified | 38.3 | 1 |
| Numen Fort | numenfort.co.uk | qualified | 38.3 | 1 |
| The Collaborators | thecollaborators.com | qualified | 38.3 | 1 |
| Trafik Studio | trafik.studio | qualified | 38.3 | 1 |
| Waggle | waggledesign.com | qualified | 38.3 | 1 |
| Absolute Design (Cornwall) Ltd | (none) | rejected | 0.0 | 0 |
| Agenda Design | agendadesign.com | qualified | 38.3 | 0 |
| Baggi | baggi.co.uk | qualified | 38.3 | 0 |
| Bluemarlin Brand Design Limited | bluemarlinbd.com | qualified | 38.3 | 0 |
| Butterfly Cannon | butterflycannon.com | qualified | 38.3 | 0 |
| Carrefour | carrefour.com | qualified | 38.3 | 0 |
| Coffee Design | (none) | rejected | 0.0 | 0 |
| D Squared Product Development | d2productdevelopment.co.uk | qualified | 38.3 | 0 |
| David Carroll & Co | davidcarrollandco.com | qualified | 38.3 | 0 |
| Derek&Eric | derekanderic.co.uk | qualified | 38.3 | 0 |
| Designhouse | designhouse.co.uk | qualified | 38.3 | 0 |
| Dolmen Design and Innovation | (none) | rejected | 0.0 | 0 |
| FRASERS | frasers.design | qualified | 38.3 | 0 |
| Gosling Creative Ltd | (none) | rejected | 0.0 | 0 |
| High Spirit | highspirit.agency | qualified | 38.3 | 0 |
| Ladyship | weareladyship.com | qualified | 38.3 | 0 |
| Lewis Moberly | lewismoberly.com | qualified | 38.3 | 0 |
| Map Project Office | mapprojectoffice.com | qualified | 38.3 | 0 |
| McFaul Studio | (none) | rejected | 0.0 | 0 |
| ME BRAND | mebranddesign.com | qualified | 38.3 | 0 |
| Mother Design | motherdesign.com | qualified | 38.3 | 0 |
| Nestlé | nestle.com | qualified | 38.3 | 0 |
| Outbrand | outbrand.com | qualified | 38.3 | 0 |
| Pemberton & Whitefoord LLP | (none) | rejected | 0.0 | 0 |
| PIN Creative Limited | pincreative.co.uk | qualified | 38.3 | 0 |
| R Design | r-design.co.uk | qualified | 38.3 | 0 |
| SIM7 | sim7creative.co.uk | qualified | 38.3 | 0 |
| Statler & Waldorf Motion | (none) | rejected | 0.0 | 0 |
| StormBrands | stormbrands.co | qualified | 38.3 | 0 |
| Studio Charlie | studiocharlie.co | qualified | 38.3 | 0 |
| Switch Design Consultancy | (none) | rejected | 0.0 | 0 |
| The Way Design Ltd | thewaydesign.co.uk | qualified | 38.3 | 0 |
| This Way Up Design | thiswayupdesign.com | qualified | 38.3 | 0 |
| ThreeTenSeven (formerly Thompson Brand Partners) | (none) | rejected | 0.0 | 0 |
| Thursday | thursday.studio | qualified | 38.3 | 0 |
| Turner Duckworth Design | turnerduckworth.com | qualified | 38.3 | 0 |

**Exclusions.** 9 organizations were rejected by ICP, all for failing domain
resolution rather than on merit — the domain did not resolve, did not respond,
or did not corroborate the company name. They stay in the cohort denominator:
excluding failures would flatter every rate in this document.

---

## 2. Funnel

| Stage | Count | Rate |
|---|---:|---:|
| DBA organizations admitted | 50 | — |
| domain resolved | 41 | 82% |
| ICP qualified | 41 | 82% |
| **people-rich** (≥1 employer people page) | **25** | **50% of cohort, 61% of qualified** |
| organizations yielding buyers | 15 | 37% of qualified |
| buyers discovered | 29 | 0.71 / qualified org |
| identity-confirmed buyers | 29 | 100% |
| contact candidates | 21 emails | — |
| **person contacts** | **0** | **0%** |
| **accepted prospects** | **0** | **0%** |

Jobs executed: 50 domain verifications, 50 ICP scorings, 41 buyer discoveries,
30 prospect evaluations, 15 contact acquisitions, 0 failures.

---

## 3. Contacts

| Contact type | Count |
|---|---:|
| person email | **0** |
| person phone | **0** |
| professional URL | **0** |
| company email (role mailbox) | 21 |
| company phone | 28 (from the directory listing) |

| Contactability | Buyers |
|---|---:|
| `company_only` | **29** |
| `none` | 1 |
| `person_email` | **0** |

Of 21 addresses found, **19 are role mailboxes** — `hello@`, `info@`,
`enquiries@`, `careers@`. Two are named: `chris@thiswayupdesign.com` and
`cf-treasury@haleon.com`. Neither could be attached to a discovered buyer,
because neither names a person the pipeline had found on that company's pages.

**This is the same wall every previous source hit**, and it is worth being
precise about where it sits. The DBA cohort is *better* at the front of the
funnel than anything before it — more organizations, correctly typed, 61% of
qualified ones publishing a people page. It fails at exactly the same place:
the agency names its people and publishes one shared inbox.

---

## 4. Accepted prospects

**None.**

One was produced and then withdrawn:

> **Gyuri Ruisz**, Managing Director, Trafik Studio —
> `knockknock@thehealth.house`, accepted at 0.54 confidence.

His team page contains **no email address at all**. It contains a portfolio
image linking a client project. The personal-site strategy treated that
outbound link as "his own site", and the rule that makes the strategy work — an
address on a person's own domain is theirs whatever the local part — donated a
stranger's mailbox to a real person.

The correct address, `gyuri@trafik.studio`, was in the directory listing the
whole time.

A second instance of the same defect: `enquiries@dba.org.uk`, the association's
own switchboard, was attributed to **Lewis Woodham** of WOOD&HAM because his
employer's page carries a DBA membership badge.

Both are corrected. Both people are now `company_contact_only`, which is the
honest state.

---

## 5. Request economics

| | DBA pilot |
|---|---:|
| distinct URLs fetched | 116 |
| fetch rows | 135 |
| hosts contacted | 88 |
| blocked / 403 / 429 | 0 |
| retries | 0 |
| failures | 0 |
| **accepted / request** | **0.0000** |
| **accepted / qualified org** | **0.0000** |
| buyers / request | 0.250 |
| buyers / qualified org | 0.71 |

The directory itself cost **1 request for 302 organizations**. That part of the
economics is genuinely excellent and is not what failed.

---

## 6. Comparison with existing sources

| Source | Orgs | Qual | Requests | Buyers | Person contacts | Accepted | Buyers/req | **Accepted/req** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| operator_list | 10 | 7 | 57 | 19 | **5** | **5** | 0.333 | **0.0877** |
| imprint_pilot_de | 20 | 18 | 57 | 35 | 1 | 1 | 0.614 | 0.0175 |
| **dba_directory** | **50** | **41** | **116** | **29** | **0** | **0** | 0.250 | **0.0000** |
| greenhouse | 13 | 10 | 41 | 26 | 0 | 0 | 0.634 | 0.0000 |

DBA discovers organizations more cheaply than anything else available and
converts them to *people* worse than two of the three existing sources.

Note that **buyers/request does not predict accepted/request**: greenhouse has
the highest buyer density in the table and has never produced a prospect. Buyer
count is not a proxy for yield, which is why it is not the metric.

---

## 7. People-rich signals (Phase 7 — recorded, not installed)

Measured on the cohort, replicating the research finding on new data:

| Signal | Orgs | Buyers | Buyers/org |
|---|---:|---:|---:|
| per-person URL path | 4 | 6 | **1.50** |
| people page, no per-person URL | 21 | 14 | 0.67 |
| no people page | 25 | 9 | 0.36 |

The ordering holds — per-person URLs beat people pages beat nothing, at
**4.2× between the extremes**. These are recorded for acquisition prioritisation
and have **not** been installed into ICP scoring.

---

## 8. ICP interaction (Phase 11 — measurement only, no change)

| | DBA cohort |
|---|---:|
| mean ICP | 31.4 |
| range | 0.0 – **38.3** |
| scoring 70+ | **0 of 50** |
| **zero on hiring_signal** | **41 of 41 qualified** |
| function_fit ≤ 6 of 20 | **41 of 41 qualified** |

Every qualified DBA organization forfeits **39 of the 45 ATS-only points**. Not
one can reach the 70+ band that Dropbox (81.8), Monzo (79.1) and Scandit (75.8)
occupy while producing nothing.

**Are promising DBA organizations suppressed by current scoring?** Yes,
structurally — the ceiling for this entire source class is 38.3. But it did not
change this pilot's outcome: every organization was crawled regardless, and the
failure was contact acquisition, not prioritisation. **ICP did not mask this
result.** Fixing it would not have produced a single prospect here.

---

## 9. Data-quality findings

Seven defects, all found by this pilot, all fixed, each with regression tests.
Four were found in live data and three by independent review. **None was found
by a test** — which is the argument for both live invariants and independent
review, stated as evidence rather than principle.

| # | Defect | Detection | Status |
|---|---|---|---|
| 1 | Linked domain treated as the person's own site | **live pilot data** | fixed, D-053 |
| 2 | Name-match comparison was case-sensitive and **never fired** | found while fixing #1 | fixed |
| 3 | Job title stored as a person ("Social Media Designer") | live pilot data | fixed |
| 4 | Trade-body domains eligible as personal sites | live pilot data | fixed |

**Defect 2 is the one worth dwelling on.** `name_parts` was built from the
person's name unchanged while the domain label was lowercased, so the test was
`"Chris" in "chrishow"` — always False. The single signal that identifies a
personal site had never fired for any person in the project's life. Every
candidate site scored identically, which is precisely why a score threshold
could not fix defect 1: measured live, `thehealth.house`, `adactio.com`,
`clagnut.com`, `chrishow.co.uk` and `bigclient.com` **all scored 0.60**. A
false positive and three accepted prospects were indistinguishable by score.

The guard is therefore a name match, not a threshold: only a name in the domain
licenses accepting an address that does not name the person.

**False positives rejected:** 2 (both above). **Fabricated buyers removed:** 1.

### Independent review (Phase 13)

An independent Opus review of the changed files found **three further defects**,
all fixed:

| Severity | Defect |
|---|---|
| **HIGH** | The adapter stored the directory document with `flush()` only. The discovery handler rolls back on a bad candidate, which discarded that row while `document.id` still returned a UUID — so every remaining member would carry a `raw_document_id` pointing at a deleted row and fail its foreign key. **One malformed member would have cost the rest of the directory.** Now committed before the loop. |
| **MEDIUM** | `person_email_is_not_a_foreign_role_mailbox` filtered name tokens at `len >= 3`, which erases most Chinese, Korean and Vietnamese names entirely — leaving an empty token set that fell through to a violation. "Bo Ng" with `bo@` was reported as a false attribution. Apostrophes were also never stripped, so `aobrien@` could not match "Anne O'Brien". Both fixed and covered by tests. |
| **LOW** | `_NEVER_A_SURNAME` contained **Founder**, Editor, Producer, Planner and Architect — all attested surnames, and Founder is an occupational surname of exactly the Baker/Mason type the list's own docstring says must be excluded. Since an invariant enforces this list against the live table, a real person carrying one would have become an unfixable validation failure. Removed. |

The review also confirmed clean: SSRF safety (the adapter uses the guarded
fetcher), `speaks_for_company` raises on no input path tested, the
`_candidate_sites` return-type change breaks no caller, invariant runtime is
0.9s over 1360 documents, and no new false-positive prospect path was
introduced.

The HIGH finding is the one worth noting: it would not have shown up in this
pilot, because no member entry happened to be malformed. It was waiting for the
first directory that had one.

### Invariants

**1281 tests passing, 0 failing. 26 invariants, no violations.** Four
invariants are new:

- `company_metadata_comes_from_a_company_page`
- `provenance_does_not_overclaim_ownership`
- `person_email_is_not_a_foreign_role_mailbox`
- `a_person_is_not_a_job_title`

Each was mutation-tested: reintroducing the defect makes the invariant fire, and
removing the guard fails a test. A green unit suite was not treated as
sufficient — all four defects above were found in live data, not by tests.

---

## 10. Phase 0 defects (fixed before the pilot ran)

**A. Cross-entity description contamination.** Fixed at eligibility, not by
picking a different document: `distinct_documents(..., company_owned_only=True)`
restricts company attributes to pages the company published, judged by both the
requested URL and the landing host so a company's own redirect
(`getsafe.de → hellogetsafe.com`) still counts. Provenance now records the
source URL instead of asserting "the company's own meta description".

Live repair: 3 wrong descriptions cleared (Thoughtbot ← Twitch, Clearleft ←
Adactio, Sinnerschrader ← Accenture), 29 unverifiable provenance claims rewritten
to name the page that actually supports them — all 29 resolved, confirming those
values were right and only the claim was wrong. **No raw evidence was deleted.**

**B. Email welding.** Fixed at the boundary: `text(deep=True, separator=" ")`.
On the DBA sample dynamo.ie went from 10 candidates (5 fabricated) to exactly
the 5 real addresses, and `richard.taylor@brandon-consultants.com` — a real
named-person address the welding had destroyed — reappeared.

---

## KILL CRITERION: **FAIL**

Assessed against the criteria fixed before the result was known:

| # | Criterion | Measured | Verdict |
|---|---|---|---|
| 1 | ≥5 accepted prospects from 50 orgs | **0** | **FAIL** |
| 2 | no false attribution reaching accepted-prospect eligibility | **2 occurred** | **FAIL** |
| 3 | person contacts ≥ 1 in 10 buyers | **0 of 29** | **FAIL** |
| 4 | economics not materially worse than control | 0.0000 vs 0.0877 | **FAIL** |

**All four criteria fail.** The criteria are unchanged from when they were set.

---

## RECOMMENDATION: **KEEP DBA LIMITED / SECONDARY**

Not "scale", and deliberately not "kill".

**Why not scale.** Zero accepted prospects. Scaling a source that converts at
0.0000 multiplies request cost by six and yields nothing. The remaining 252
organizations would produce, on this evidence, roughly 145 more buyers stuck in
`company_contact_only` — the state 89 of the corpus's 109 buyers are already in.

**Why not kill.** The DBA directory is the best *organization* source measured:
one request for 302 correctly-typed, in-shape, non-duplicate agencies with
names, domains, regions and company contacts attached, at zero blocking risk
under an allow-all robots policy. What failed is not discovery. Discovery
worked better than any source in the project.

**What failed is the second hop**, and it failed the same way for agencies as
for ATS companies, German imprints, personal sites and speaker pages: *the
organization names its people and publishes one shared inbox.* That is now
**five sources** in which the identical wall appears. The evidence no longer
supports "we have not found the right source yet". It supports:

> **Small companies publish their people and do not publish their people's
> individual contact details.** The six accepted prospects were produced by
> individuals who chose to publish their own addresses — Jeremy Keith, Chris
> How, Jason Fried — not by companies that did it for them.

DBA should stay registered, disabled, as a proven organization supply for the
day the contact problem is solved by something other than a new source. It is
not a source of prospects today.

**Not recommended based on counts alone:** the 302 organizations and 29 buyers
are explicitly *not* the basis for this recommendation. They are the reason it
is "keep limited" rather than "kill".

---

## What this pilot actually bought

Zero prospects and **seven fixed defects** — four found in live pilot data,
three by independent review, **none by a test**.

Two of them were not about this source at all. The name match that had never
fired was silently degrading the personal-site strategy, which is responsible
for three of the project's six accepted prospects. And the foreign-mailbox
invariant, written during this pilot to catch false attributions, would itself
have reported "Bo Ng" and "Anne O'Brien" as defects — a data-quality check that
flags real people teaches its reader to ignore it.

The next question is not which source. It is whether a contact route exists at
all for a person whose employer publishes only `hello@`. Until that is answered,
another organization source is another 116 requests for another 29 unreachable
people.
