# SMB Prospect Strategy

Research only. **No production behaviour was changed.**

The objective has moved from *direct personal email* to **maximum useful human
prospect data per unit of crawl cost**. This document measures the live corpus
against that new definition, and it changes the answer to almost every question
the project has been asking.

Every number was read from the live database or measured live on 2026-09-05.

---

## 1. The headline the old metric was hiding

| Metric | Old view | New view |
|---|---:|---:|
| accepted prospects | **6** | 6 (now: *direct-contact* prospects) |
| buyers "stuck" in `company_contact_only` | 89 — a failure | **useful prospects** |
| **usable human prospect records** | 6 | **92** |

**92 of 109 buyers already carry a real person, a credible buyer role, a
resolved organization, a verified domain, an ICP score, evidence — and a working
contact route.** Under the new definition the platform's output is not 6
records. It is **92**, and they have been sitting in the database being reported
as failures.

Nothing needs to be acquired to get them. They exist now.

---

## 2. Current-state measurement (§11)

### Discovery

| | Count |
|---|---:|
| organizations | 93 |
| qualified organizations | 77 |
| buyers (human prospect records) | 109 |
| organizations yielding ≥1 buyer | 35 of 77 (45%) |

### Contactability

| State | Buyers | Share |
|---|---:|---:|
| **DIRECT_PERSON_CONTACT** | **6** | 5.5% |
| **COMPANY_CONTACT** | **87** | 79.8% |
| **NO_CONTACT** | **16** | 14.7% |

Recomputed from the underlying fields rather than read from the stored
`contactability` column, because the two disagree on four records and the
recomputation is the honest one:

- **3 Airbnb buyers** are stored `company_only` while Airbnb has **no**
  `contact_email` and **no** `phone`. They are `NO_CONTACT`, and the stored
  label overstates them. A live invariant should assert this; none currently
  does.
- **Richard Rutter** is stored `person_contact` on a non-email personal surface
  (`clagnut.com`) while his employer also publishes a company contact. The
  stored label is right and the naive recomputation would demote him — which is
  why the six direct-contact records are counted from the stored column.

### Field coverage across all 109 buyers

| Field | Coverage | |
|---|---:|---|
| person name | **109 / 109** | 100% |
| buyer role/title | **109 / 109** | 100% |
| company name | **109 / 109** | 100% |
| domain | **109 / 109** | 100% |
| ICP score | **109 / 109** | 100% |
| country | 82 / 109 | 75% |
| company email | 71 / 109 | 65% |
| company phone | 63 / 109 | 58% |
| city | 37 / 109 | 34% |
| person email | 5 / 109 | 4.6% |
| **industry** | **0 / 109** | **0%** |
| **company size** | **0 / 109** | **0%** |
| **person phone** | **0 / 109** | **0%** |
| **professional URL** | **0 / 109** | **0%** |

### Completeness distribution (of 13 fields)

| Fields present | Buyers |
|---:|---:|
| 9 | 5 |
| 8 | 18 |
| 7 | 29 |
| 6 | 25 |
| 5 | 25 |
| 4 | 7 |

Median **6–7 of 13**. The floor is 4, not 0 — every record has the identity core.

---

## 3. What is already useful but currently undervalued (§16)

1. **The 87 company-contact buyers.** Named decision-makers at qualified
   companies with a working company mailbox or phone. The single largest
   undervalued asset in the system, and it costs nothing to start valuing it.
2. **Company phone on 63 buyers.** Never surfaced as a prospect field, because
   `prospect.phone` is deliberately person-only. Correct — but the company
   number should appear in its own column rather than not at all.
3. **`headquarters_address` on 23 organizations.** City is derived on only 37
   buyers; the raw address exists for more.
4. **Evidence and provenance on every field.** Competitors ship a CSV. This
   ships a record where every value can be traced to the page it came from.

---

## 4. The three fields at absolute zero, and whether they are recoverable

### Industry — 0%, and the old decision should be revisited

D-038 measured meta-tag industry extraction and rejected it: the tags contain
marketing copy, not a classification. That was correct **for that method**.

Under the new objective the field matters more, and a different method now
measures viable: **50 of 74 organizations with company-owned pages publish
`Organization` or `LocalBusiness` JSON-LD** — the company's own structured,
self-declared description of itself, already on disk, **zero requests**.

### Company size — 0%, partially recoverable

`numberOfEmployees` appears in JSON-LD on **3 organizations** (Sipgate declares
300). Thin, but observed and self-declared rather than guessed — which is
exactly the standard D-038 demanded and meta tags failed.

### Professional URL — 0%, and it is **not** what it looks like

JSON-LD `sameAs` yields **273 links across 28 organizations**. They are almost
entirely **company** profiles: Instagram 44, LinkedIn 43, Facebook 34, YouTube
32. These are **company presence data, not a person's professional URL**, and
conflating them would be exactly the ownership lie §2 forbids. Recorded as a
company field; the person-level field stays at 0.

### What JSON-LD actually offers, measured

| Field | Organizations |
|---|---:|
| url / name | 41 |
| logo | 31 |
| **sameAs** (company profiles) | 28 |
| **address** | 17 |
| description | 16 |
| **foundingDate** | 14 |
| **telephone** | 9 |
| knowsAbout | 7 |
| **email** | 5 |
| **numberOfEmployees** | 3 |

**Zero requests for all of it.** This is the single cheapest field-coverage win
available and the pipeline has never read a line of it.

---

## 5. The biggest funnel loss is not contact — it is buyers

**42 of 77 qualified organizations (55%) produced zero buyers.** Diagnosed:

| Cause | Orgs | Recoverable? |
|---|---:|---|
| nothing fetched | 7 | yes — cheap |
| no people page found | 13 | maybe — needs path probing |
| **people page read, no buyer extracted** | **22** | **investigated below** |

I re-ran the production extractor over all 22. **It recovered zero.** The
extractor is not silently broken. Reading the pages shows three distinct causes:

- **Mother Design** served a 404 body under HTTP 200 ("Oh no! Go Home")
- **Thursday Studio** `/about` is a services page — the company has no people page
- **R Design** genuinely names its founder and loses him (below)

### One confirmed extraction defect, with a precise cause

`r-design.co.uk/people/` contains, in plain text:

> **Dave Richmond: Owner & Creative Director**

`Owner & Creative Director` classifies as **tier_1**. The name/title pair parses
correctly in isolation. On the real page it is lost, and the cause is the
surrounding markup:

```html
<blockquote>
  <p class="people__quote-text">I've always had a deep belief that…</p>
  <footer class="people__quote-author">Dave Richmond: Owner & Creative Director</footer>
</blockquote>
```

A `<footer>` inside a `<blockquote>` is a **quote attribution**, and
`_is_third_party_credit` suppresses it — correctly, in general, because
testimonial credits name *other* companies' people. Here the person being quoted
is the company's own founder, on his own company's site.

**Measured scope before proposing anything:** 10 of the 42 zero-buyer
organizations contain a suppressed quote-credit (26 in total). I then tested
whether relaxing the rule would recover buyers, and **it recovers zero** —
another guard also applies in every case, and R Design is the only page where a
real buyer is demonstrably lost. **This is a one-organization defect, not a
systemic one**, and it does not justify weakening a rule that protects
attribution. Recorded, not fixed.

---

## 6. Source ROI, recomputed under the new metric (§13)

This is where the new objective changes the answer most sharply.

| Source | Orgs | Requests | Buyers | **Useful prospects** | Direct contacts | **Useful/request** |
|---|---:|---:|---:|---:|---:|---:|
| **imprint_pilot_de** | 20 | 57 | 35 | **34** | 1 | **0.596** |
| greenhouse | 13 | 41 | 26 | 13 | 0 | 0.317 |
| operator_list | 10 | 57 | 19 | 16 | **5** | 0.281 |
| dba_directory | 50 | 120 | 29 | 28 | 0 | 0.233 |

**The ranking inverts.** Under `accepted/request` the German imprint pilot
scored 0.0175 and was written off. Under `useful/request` it is **the best
source the project has**, by a factor of two.

That is not a scoring trick. A statutory imprint is *legally required* to name
the natural persons who represent the company **and** to publish a company
contact. It produces exactly the record the new objective wants: a named,
role-bearing, evidenced decision-maker with a working company contact — and it
produces one for **34 of 35 buyers**, at 0.6 per request.

Its failure was never the source. It was the metric.

**Greenhouse remains poor** even here: 13 useful of 26 buyers, and its
organizations are enterprises the new ICP explicitly deprioritises.

---

## 7. Geography and size shape

| | Qualified orgs |
|---|---:|
| GB | 44 |
| unknown | 17 |
| DE | 10 |
| US | 5 |
| AT | 1 |

Buyers per organization — the only size proxy available, since `employee_count`
is 0% populated:

| Buyers | Orgs |
|---|---:|
| 0 | 42 |
| 1–2 | 18 |
| 3–5 | 13 |
| 6+ | 4 |

The corpus is overwhelmingly small agencies and studios — the target shape —
but the system cannot *state* their size, which is a real gap for an SMB-scoped
ICP.

---

# DECISIONS (§16)

## What should count as a useful prospect?

> **A real person, with a credible buyer-tier role, at a resolved organization
> with a verified domain, supported by evidence — plus at least one working
> contact route, whether person-level or company-level.**

Measured on the corpus today: **92 of 109**. `NO_CONTACT` (16) stays excluded:
a buyer with no route to reach them is not sellable, and calling it useful would
be the same self-deception the old metric practised in reverse.

## What fields matter most for sales?

Ranked by *what a salesperson cannot proceed without*:

1. **person + role + company + domain** — 100% covered; without these there is nothing
2. **a working contact route** — 92 covered (company-level for 87 of them)
3. **country** — 75%; decides territory and language
4. **company size + industry** — **0%**; decides whether the deal is worth pursuing
5. city — 34%
6. person email/phone — 4.6% / 0%; valuable, and now correctly not required

**The highest-value missing fields are size and industry**, not personal email.
They are the two that decide *whether to call at all*, and they are the two the
system cannot currently state.

## Which SMB categories should be prioritised?

Agencies, studios, consultancies and small software firms at **1–50 employees**,
founder- or owner-led, in GB/DE/AT/US. This is what the corpus already holds and
what produces buyers at 2–3 per organization. Enterprises stay in scope only
where ICP explicitly justifies them — the 13 Greenhouse enterprises produced 26
buyers and 13 useful prospects, at the worst quality in the corpus.

## Which existing fields are undervalued?

The 87 company-contact buyers; company phone on 63; the raw
`headquarters_address` on 23; and the JSON-LD block on 50 organizations that has
never been parsed.

## Which source classes produce SMB volume cheaply?

Association and member directories: **1 request → 302 organizations**, measured.
Volume is solved. It was never the constraint.

## Which produce buyer data cheaply?

**Statutory imprints** — 0.596 useful prospects per request, the best measured,
because disclosure is legally compelled rather than voluntary. Then company team
pages at ~2–3 buyers per organization.

## Which produce company contacts cheaply?

Imprints again (legally required), and directory listings — DBA printed 289
emails and 282 phones in one request.

## How should useful-prospect scoring work?

Two independent axes, never collapsed:

- **ICP fit** — is this company worth selling to?
- **Record completeness** — how much do we know? (0–13 fields, reported as a
  score, not a pass/fail)

with **contactability as a third, separate dimension**. A high-ICP, high-
completeness, company-contact-only prospect is a good prospect. The current
single binary flag cannot say that, which is why 89 records look like failures.

## How should ICP be separated from contactability?

They already are, in the schema. The failure is in *presentation and metric*:
`accepted` currently requires a person contact, so ICP quality is invisible
whenever contactability is low. Acceptance should require **a real human buyer
with strong employer and identity evidence**; contactability should be reported
beside it, never inside it.

The Airbnb discrepancy above is what happens when a derived label is stored
without an invariant asserting it still matches its inputs. Any change here must
ship with one.

---

# THE ONE NEXT EXPERIMENT (§17)

> ## Re-run the statutory imprint source at scale, with JSON-LD company enrichment, and measure useful prospects per request.

**Why this one.** It is the only proposal supported by a measured win rather
than a hypothesis. The imprint source already produces **0.596 useful prospects
per request — double the next best** — and it was abandoned for failing a metric
the product no longer uses. Adding JSON-LD parsing costs **zero requests** and
targets the two highest-value empty fields.

**Scope, bounded:**

- 50 new DE/AT organizations from statutory imprints
- JSON-LD `Organization`/`LocalBusiness` parsing over **stored pages only**, no new fetches
- company size, founding date, address, company email/phone, company profiles
- **no change** to acceptance, attribution, contact ownership or provenance rules

**Success criteria, fixed now:**

| Metric | Target |
|---|---:|
| useful prospects / request | **≥ 0.50** |
| useful prospects from 50 orgs | **≥ 60** |
| company-contact coverage | **≥ 85%** of buyers |
| **industry or size populated** | **≥ 25%** of organizations |
| false attributions | **0** |

**KILL CRITERION:**

Kill if useful prospects/request falls **below 0.30** (worse than the current
imprint measurement and below Greenhouse), **or** if JSON-LD enrichment
populates size/industry on **fewer than 15%** of organizations, **or** if **any**
false employer or contact attribution reaches a shipped record.

Kill regardless of how many organizations or buyers it produces. Volume is not
the metric and has not been the constraint since the first pilot.

---

## What must not happen

`hello@company.com` must never be written into a person's email field. The two
stay separate columns with separate provenance. The 92 useful prospects are
useful **because** the record honestly says the contact is company-level — a
record that lied about it would be worth less than the 6 direct contacts, not
more.

This document changes what the platform *ships*. It changes nothing about what
it *believes*.
