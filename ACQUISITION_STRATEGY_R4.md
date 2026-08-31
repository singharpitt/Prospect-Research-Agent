# Acquisition Strategy R4 — the whole prospect, not the email

**Date:** 2026-09-01 · **Status:** research complete, plan ranked
**Benchmark:** the 57 buyers already in the database. No new organizations.

R2 and R3 narrowed the objective to "find the person's own email address". That
was the wrong target. The product's output is a **useful human prospect**, and
email is one field of many.

---

## A. Field coverage today — measured, zero requests

Across all 57 buyers.

| Field | Have | Coverage |
|---|---|---|
| person name · role title · buyer tier · organization · org domain | 57/57 | **100%** |
| buyer relevance · confidence · role evidence · freshness | 57/57 | **100%** |
| **company email (org)** | 39/57 | **68%** |
| **org phone** | 36/57 | **63%** |
| **city / postal address** | 27/57 | **47%** |
| person email | 4/57 | 7% |
| LinkedIn URL | 3/57 | 5% |
| booking link | 1/57 | 1% |
| person phone | 0/57 | 0% |
| **professional URL** | 0/57 | **0%** — *no column exists to hold one* |
| **country** | 0/57 | **0%** |
| **company size** | 0/57 | **0%** |
| **industry** | 0/57 | **0%** |

### Two findings that change the plan

**1. `missing_contact` is overstating the emptiness.** Those 52 buyers are not
blank records. 68% carry a company email, 63% an org phone, 47% a postal
address, and 100% carry a named role with evidence behind it. The platform has
been rendering a genuinely useful record as a failure because one field is
absent.

**2. The ICP is scoring on fields it does not have.** Country, size and
industry are all at **0%**, and the ICP is explicitly geography- and
size-scoped. The scoring is running on almost nothing, which makes it far
weaker than the code suggests.

---

## B. What is recoverable at zero requests

Measured over 38 qualified/active organizations.

| Field | Recoverable | Mechanism |
|---|---|---|
| **country** | **22/38 = 57%** | 16 from the org phone's E.164 country code · 3 from a ccTLD · 3 from a stored postal address |
| company size | **0** | JSON-LD carries none |
| industry | **0** | JSON-LD carries none |

10 of 38 organizations publish a JSON-LD `Organization` block, and **not one**
includes `numberOfEmployees` or an industry field. So schema.org is not the
route for those two, and claiming otherwise without checking would have wasted
a build.

**Country is the cheapest win available anywhere in this project**: an
ICP-critical field, 0% → 57%, no network, no new source, no ToS surface.

---

## C. Source roles — every source graded five ways

A source may be excellent in one role and useless in another. Nothing is
discarded for being weak in one column.

| Source | Organization | Buyer | Identity | Contact | **Enrichment** |
|---|---|---|---|---|---|
| ATS boards | **strong** | good | — | zero *(measured)* | size hints |
| Statutory imprint (DE/AT) | — | **strong** *(22 officers/10 pages)* | — | zero *(measured)* | **address, phone, legal form** |
| Company website | — | strong | moderate | moderate | **phone, address, industry** |
| Companies House / registers | good | **strong** | — | zero | **address, size, incorporation** |
| Contracts Finder | **strong** *(100/req)* | — | — | zero | sector, contract value |
| ORCID / OpenAlex | — | — | **weak** *(1/16)* | — | affiliation history |
| Common Crawl | — | — | **verifier** | — | domain history |
| **DNS / MX** | — | — | — | **validation only** | mail infrastructure |
| Stored pages | — | strong | moderate | moderate | **everything above, free** |

The imprint is the clearest case for this table's existence. Graded only as a
contact source it scored zero and would have been deleted. Graded properly it is
the strongest **buyer** source in the system *and* a reliable **enrichment**
source — a German imprint is legally required to carry a postal address and a
phone number.

---

## D. Contact types, modelled independently

Never collapsed into "email".

| Type | Person-level? | Currently |
|---|---|---|
| `PERSON_EMAIL` | yes | 7% |
| `COMPANY_EMAIL` | **no** | 68% |
| `PHONE` (person) | yes | 0% |
| `PHONE` (organization) | **no** | 63% |
| `BOOKING_LINK` | yes | 1% |
| `PERSONAL_SITE` | yes | not stored |
| `PROFESSIONAL_PROFILE` | yes | no column |
| `OTHER_PUBLIC_CONTACT` | varies | not stored |

Each keeps its own provenance and confidence. A company mailbox is never
presented as a person's address; a booking link is never presented as an email;
and nothing is called verified when only the domain was checked — **no SMTP
probe is performed anywhere in this system.**

---

## E. Prospect outcomes — the missing distinction

Today a buyer with a company phone, a postal address, a named role and full
evidence is reported identically to a buyer about whom we know nothing:
`missing_contact`. That is the same overclaim in reverse — an *underclaim* that
throws away work already done.

The distinction to add:

| Outcome | Meaning |
|---|---|
| `accepted` (with person email) | the strongest case, unchanged |
| `accepted` (other person-level contact) | booking link, personal site, direct phone |
| **`company_contact_only`** | *new* — reachable at the organization, not the individual |
| `missing_contact` | genuinely nothing |
| `insufficient_evidence` · `rejected` | unchanged |

Export keeps the distinction explicit, so a downstream process that requires an
email can filter on it without the platform having to pretend the others do not
exist. **No acceptance threshold is loosened** — this splits an existing bucket
by what we actually hold, it does not promote anything into acceptance.

---

## F. Ranked plan

By useful fields produced per request, per unit of engineering, per unit of IP
risk.

| # | Work | Fields | Requests | Evidence |
|---|---|---|---|---|
| 1 | **Zero-request enrichment** — country from E.164/ccTLD/address | country 0→57% | **0** | §B, measured |
| 2 | **Split `missing_contact`** by what we hold | reporting truth | **0** | §A, §E |
| 3 | **Person/professional URL capture** — add the column, backfill from stored pages | professional URL, personal site | 0 | §A: nowhere to put one today |
| 4 | Sibling/related-domain expansion | identity, contact | 0–2 | R3 §C |
| 5 | Employer-site person surfaces (author pages, bylines) | contact, role evidence | 1–3 | R3 §F |
| 6 | Registry enrichment (Companies House) | address, size, incorporation | 1/org | §C |
| 7 | Candidate personal domain + Common Crawl verification | personal site | 0 + 1 | R3 §F, low recall |

**1–3 cost no network at all.** They are done first because a mechanism that
adds fields without spending a request cannot be beaten on cost per accepted
prospect, and because they make the benchmark honest before anything is measured
against it.

---

## G. Metrics

Primary KPI stays **cost per accepted prospect**. Reported alongside:

```
buyers evaluated
  → with any usable contact
  → with person email
  → with phone
  → with both
  → accepted
```

Plus field coverage per run: email, phone, location, profile, role evidence.

**A prospect is not discarded because one field is unavailable.** Missing stays
missing, never fabricated, and never upgraded: not `inferred → observed`, not
MX-valid → mailbox-verified, not company mailbox → person email.
