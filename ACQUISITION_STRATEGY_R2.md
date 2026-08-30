# Acquisition Strategy R2 — which discovery surfaces produce *reachable* buyers

**Date:** 2026-08-31 · **Status:** research complete, pilot selected
**Constraint:** ₹0 recurring. No paid API, dataset, proxy, verifier or database.

Every number in §A, §B and §E was measured, not estimated. Claims that were
**not** measured are marked **UNTESTED** and are not used for ranking.

---

## A. Current measured funnel

```
 23  organizations discovered
 17  qualified          (4 rejected · 2 unscored)
 36  domains verified
 32  buyers             (T1 12 · T2 15 · T3 5)
  7  email addresses    (5 deliverable · 2 role accounts)
─────────────────────────────
  5  ACCEPTED PROSPECTS
 27  missing contact
```

Conversion, measured:

| Stage | Rate |
|---|---|
| organization → qualified | 17/23 = **74%** |
| qualified → ≥1 buyer | 8/17 = **47%** |
| buyer → usable contact | 5/32 = **16%** |
| buyer → accepted prospect | 5/32 = **16%** |
| **organization → accepted prospect** | 5/23 = **22%**, but concentrated in 2 companies |

By discovery source:

| Source | Orgs | Qualified | Buyers | **Accepted** | Accepted/org |
|---|---|---|---|---|---|
| `operator_list` | 10 | 7 | 20 | **5** | 0.50 |
| `greenhouse` (ATS) | 13 | 10 | 12 | **0** | **0.00** |

---

## B. Current failure analysis

26 of 27 unreachable buyers are `NO_PUBLIC_CONTACT` — every implemented free
strategy ran to exhaustion and found nothing.

**That classification was audited rather than trusted.** Every stored page of
every qualified organization was re-scanned for anything address-shaped absent
from the `emails` table. Nine candidates surfaced; all nine were correctly
excluded — a Mastodon handle, retina image filenames (`construction-hero@2x.jpg`),
documentation placeholders (`jane.diaz@stripe.com`), and two role mailboxes. No
real personal address had been dropped.

**The bottleneck is therefore not extraction and not crawl depth.** It is that
these companies publish nothing to extract. Thoughtbot is the proof: 76 pages
fetched, 4 buyers identified, **0** personal contacts.

---

## C. Contact-yield hypothesis

### C.1 The agency hypothesis — tested and **NOT SUPPORTED**

4 of 5 accepted prospects come from Clearleft, a design agency. The tempting
conclusion is "agencies publish their people". Our own data refutes it:

| Agency | Pages crawled | Buyers | Personal emails |
|---|---|---|---|
| Clearleft | 31 | 5 | **3** |
| **Thoughtbot** | **76** | 4 | **0** |
| Bocoup | 4 | 0 | 0 |
| Made by Many | 0 | 0 | 0 |
| 8th Light | 1 | 0 | 0 |

Five agencies. One produces contacts. **Being an agency does not predict
reachability**, and n=1 is not a source strategy. Discarded.

### C.2 What the accepted contacts actually have in common — **SUPPORTED**

| Person | Contact | Whose property is it? |
|---|---|---|
| Jeremy Keith | `jeremy@adactio.com` | **his own domain** |
| Chris How | `chrishow101@gmail.com` | **his own, free provider** |
| Richard Rutter | `calendar.app.google/…` | **his own booking link** |
| Jason Fried | `jason@basecamp.com` | sibling company domain |
| Louise Ash | `louise.ash@clearleft.com` | employer domain |

**Three of five contacts are not on the employer's domain at all.** The
predictor is not a property of the company. It is that **the individual
maintains a public professional identity of their own** — and publishes a way to
be reached on it, because being reached is the point.

**Consequence for architecture:** the organization source and the contact source
must be modelled separately, with provenance preserved per stage. This is
already true of the pipeline and does not require an architectural change:

```
organization source → organization → buyer source → contact source → prospect
```

### C.3 The competing hypothesis worth testing — **legal compulsion**

Where reachability is *voluntary*, most companies decline. So the strongest
remaining lever is where it is **not voluntary**: jurisdictions that legally
require a website to publish a named responsible person and contact details.

- **Germany / Austria — DDG §5 (formerly TMG §5), "Impressum".** A commercial
  website must publish the provider's name, the **named natural person(s)
  authorised to represent it** (Geschäftsführer / Vorstand), postal address,
  email and phone.
- **France — LCEN art. 6.III.** "Mentions légales" must name the *directeur de
  la publication* and give contact details.
- **Switzerland — UWG art. 3(1)(s)** requires contact details for e-commerce;
  weaker than DE/AT and does not compel naming an individual.

This makes the contact a **compliance artefact on the company's own property**,
not a marketing choice — so it does not depend on whether the company wants to
be reached.

---

## D. Candidate source classes

| # | Class | Gives org? | Gives person? | Gives role? | Gives contact? |
|---|---|---|---|---|---|
| 1 | Statutory web imprint (DE/AT/FR) | ✓ | ✓ | ✓ | ✓ |
| 2 | Company registers (Companies House, Handelsregister) | ✓ | ✓ | ✓ | ✗ |
| 3 | Public procurement (Contracts Finder, TED, SAM.gov) | ✓ | partial | partial | role mailbox |
| 4 | Regulator registers (FCA, SRA, ICAEW) | ✓ | ✓ | ✓ | firm-level |
| 5 | Developer platforms (GitHub) | ✓ | ✓ | weak | ✗ (and see §F) |
| 6 | Professional visibility (speakers, podcasts, authors) | ✓ | ✓ | ✓ | via own site |
| 7 | ATS job boards (Greenhouse, Lever) | ✓ | ✗ | ✗ | ✗ |
| 8 | Agency directories (Clutch, Sortlist) | ✓ | partial | partial | ✗ |

---

## E. Person/contact availability — measured

All figures below come from live probes run for this document.

### E.1 Statutory imprint (DE/AT) — **8 domains probed**

| Domain | Imprint reachable | Named person found | Email found |
|---|---|---|---|
| sipgate.de | ✓ | ✓ | `info@sipgate.de` (role) |
| exxeta.com | ✓ | ✓ **`Vorstand: Achim Kirch`** | `info@exxeta.com` (role) |
| chefkoch.de | ✓ | (probe regex missed) | ✓ **`david.breul@chefkoch.de` (person)** |
| bearingpoint.com | ✓ | ✓ | `germany@bearingpoint.com` (role) |
| sinnerschrader.com | ✓ | ✗ | ✗ |
| jimdo.com | ✗ 403 | — | — |
| personio.de | ✗ 429 | — | — |
| scandit.com | ✗ no such path | — | — |

**Reachable: 5/8. Yielding a named person: 3/5. Yielding a person-level email:
1/5.** Two hosts blocked us outright.

**Honest reading.** Availability of the *named decision-maker* is high and
legally underwritten — `Vorstand: Achim Kirch` is a Tier-1 buyer obtained from a
page the company is compelled to publish. Availability of a *person-level email*
is much lower; the compelled contact is usually a role mailbox. The probe's name
extraction was also crude (it returned a street name as a person), so the person
figure is a **floor, not a ceiling**.

**Therefore: strong buyer source, moderate contact source.** Those are graded
separately and must not be conflated.

### E.2 GitHub public API — **5 profiles sampled, no key**

| Field | Present |
|---|---|
| `name` | 5/5 |
| `company` (deterministic org join, e.g. `@thoughtbot`) | 4/5 |
| `blog` (independent personal site) | 5/5 |
| `email` | **0/5** |

Technically excellent for §C.2's mechanism — and **rejected on ToS**, see §F.

### E.3 UK Contracts Finder (OCDS) — **no API key required**

One unauthenticated request returned **100 award releases**. Each carries the
buying authority, the awarded **supplier organisation name**, and a
`contactPoint` — but the contact is the *authority's* role mailbox
(`ETENDER@TRINITYHOUSE.CO.UK`), with **no person name**.

**Strong bulk organization discovery** (real companies with proven trading
activity, under the Open Government Licence). **Near-zero contact yield alone.**

### E.4 France — **UNTESTED**

All three probed domains returned 403. That is evidence that large French
consumer brands block us, **not** evidence about LCEN coverage. Untested.

### E.5 Professional visibility (conferences) — **NOT SUPPORTED by this probe**

Four conference sites probed. Off-site links were overwhelmingly **sponsors**
(storyblok, lexware, typo3, asus), not speaker personal sites. The probe used
landing pages rather than per-speaker pages, so this is **inconclusive rather
than refuted** — but it does not currently justify a pilot slot.

---

## F. Legal / ToS risk classification

| Source | Basis | Risk |
|---|---|---|
| Statutory imprint | The company's own website, published under legal compulsion. Read politely, robots honoured | **Low** |
| Companies House | Free official API, open data licence | **Low** |
| Contracts Finder / TED | Open Government Licence / EU open data | **Low** |
| Regulator registers | Public statutory registers | **Low–medium** (some restrict bulk reuse) |
| **GitHub** | See below | **Rejected** |
| LinkedIn | ToS prohibits scraping | **Rejected** |

**GitHub, verbatim from its Terms of Service:**

> "You may not use the API to download data or Content from GitHub for spamming
> purposes, including for the purposes of selling GitHub users' personal
> information, such as to recruiters, headhunters, and job boards."

Building an outreach list is squarely within what that clause exists to
prevent. GitHub is therefore **rejected as a contact source despite being
technically capable** — §E.2 shows it would work, and it is still out.

**GDPR note.** Every candidate here processes business-context personal data of
people acting in a professional capacity. The imprint case is the cleanest: the
data subject published it themselves under a statutory duty, on their employer's
site, for the express purpose of being contacted. Even so, the system must
retain provenance for every field (it does) so any erasure request can be
honoured against a specific source.

---

## G. Engineering complexity

| Source | Work | Maintenance | Fragility |
|---|---|---|---|
| Statutory imprint | New `ContactStrategy` + imprint parser (DE/FR vocab); reuses fetch, extraction, evidence | Low | Low — statutory shape, not a layout |
| Contracts Finder | New OCDS source adapter, paginated JSON | Low | Low — stable schema |
| Companies House | New adapter + **free API key registration (human step)** | Low | Low |
| Regulator registers | One adapter per regulator, varied formats | Medium | Medium |
| Conference/speaker | Bespoke per site, no standard | **High** | **High** |

---

## H. Expected yield

Measured where marked; otherwise projected from §E and explicitly flagged.

| Source | Orgs / request | Buyers / org | Contacts / buyer | Basis |
|---|---|---|---|---|
| Statutory imprint | — (enriches existing) | ~0.6 named officers | ~0.2 person-level | **measured, n=8** |
| Contracts Finder | **~100 / request** | 0 | 0 | **measured** |
| Companies House | ~1 / request | 2–5 officers | 0 | documented API shape |
| ATS boards | ~15 / request | 0.9 | **0.00** | **measured, n=13** |

## I. Expected buyer → contact conversion

Current baseline: **16%** (5/32).

| Source | Projected | Confidence |
|---|---|---|
| Imprint (DE/AT) | 20–60% for the *named officer specifically* | Low — n=8 |
| Companies House officers | ~0% without a contact source attached | High |
| Contracts Finder suppliers | Unknown | None |

No source is claimed to beat baseline. **That is what the pilot decides.**

---

## J. Recommended priority

Ranked by accepted prospects per request, per unit of engineering, per unit of
maintenance and per unit of IP risk — **not** by record volume.

1. **Statutory imprint strategy (DE/AT, then FR).** The only measured candidate
   that yields org + person + role + contact from **one page**, at **one
   request**, on the company's own property, with no ToS exposure and no API
   key. It also enriches organizations we already hold rather than requiring new
   discovery.
2. **UK Contracts Finder (OCDS).** The cheapest organization discovery measured
   anywhere here — 100 real trading companies per unauthenticated request under
   an open licence. Contributes zero contacts alone, so it is only worth
   building **paired** with a contact strategy.
3. **Companies House officers.** Deterministic named directors for every UK
   company, joinable to #2 by company number. Blocked on a free API key
   registration, which is a human step, not a cost.

## K. Sources explicitly rejected

| Source | Why |
|---|---|
| **ATS job boards as an org source** | **Measured**: 13 orgs → 12 buyers → **0 accepted**. High volume, zero reachability. Retained only for enrichment |
| **GitHub** | ToS prohibits API data for spamming/selling personal information (§F, verbatim) |
| **LinkedIn** | ToS prohibits scraping |
| **Apollo · ZoomInfo · Lusha · Cognism · Hunter · Dropcontact · Clay** | Paid. Violates the ₹0 constraint |
| **Conference/speaker directories** | High engineering cost, high fragility, and §E.5 did not support the yield claim |
| **Agency directories (Clutch etc.)** | The agency hypothesis they depend on is refuted by §C.1 |
| **WHOIS** | Redacted post-GDPR |

## L. Pilot design

**One source class first, not three.** #2 and #3 contribute organizations but no
contacts, so piloting them before a contact strategy exists would grow
`missing_contact` and prove nothing. #1 is self-contained and testable today
without an API key.

**Pilot 1 — `imprint` contact strategy (DE/AT).**

- Add `ImprintStrategy` to the existing waterfall. Path templates
  `/impressum`, `/de/impressum`, `/legal-notice`, `/mentions-legales`, plus
  imprint links discovered in stored pages. Budget **≤2 requests**.
- Parse the statutory block: role keyword (`Geschäftsführer`, `Vorstand`,
  `Inhaber`, `Vertretungsberechtigt`, `directeur de la publication`) → named
  natural person → email/phone in the same block.
- A person named as an officer is a **Tier-1 buyer** with statutory provenance.
- A role mailbox stays a role mailbox. **The company's imprint email must never
  be attached to the named officer as their personal address** — that is exactly
  the `company mailbox → person email` promotion the directive forbids.
- Sample: **20 DE/AT organizations** discovered fresh, plus a re-run over the
  existing corpus.

**Pilot 2 (only if Pilot 1 succeeds):** Contracts Finder as an org source,
measured through the same contact strategies.

## M. Success / failure criteria

Declared **before** the pilot runs.

| Metric | Baseline | Pilot 1 succeeds if | Fails if |
|---|---|---|---|
| buyer → usable contact | 16% | **≥ 25%** on pilot orgs | < 16% |
| accepted prospects | 5 | **≥ 8** | ≤ 5 |
| requests per accepted prospect | ~35 | **≤ 20** | > 50 |
| blocked-host rate | — | < 20% | ≥ 40% |
| false person names | 0 | 0 | any |

**Non-negotiable, regardless of the numbers:**

- Never relabel `inferred` as `observed`.
- Never relabel MX-valid as mailbox-verified.
- Never present a company mailbox as a person's address.
- Never fabricate a missing contact.

**A failed pilot is a result, not a setback.** It gets documented here and the
search moves to §J.2. The objective is more *accepted prospects* — not more
companies, pages, employees or raw contacts.

---

## N. Pilot 1 result — **FAILED on its stated criterion**

20 German and Austrian companies seeded, full pipeline run, measured against
the criteria fixed in §M before the pilot started.

| Metric | Baseline | Target | **Measured** | |
|---|---|---|---|---|
| buyer → usable contact | 16% | ≥ 25% | **0%** | ✗ |
| accepted prospects | 5 | ≥ 8 | **5** (unchanged) | ✗ |
| requests per accepted prospect | ~35 | ≤ 20 | **∞** | ✗ |
| blocked-host rate | — | < 20% | 3/20 = 15% | ✓ |
| false person names | 0 | 0 | **0** | ✓ |

```
PILOT     20 orgs → 19 qualified → 25 buyers →  0 contacts → 0 accepted
BASELINE  23 orgs → 17 qualified → 32 buyers →  4 contacts → 5 accepted
```

### What it did achieve

The imprint is an **excellent buyer source**. Pilot buyers went from 9 to 25
once officer mining worked: 22 named Tier-1 representatives extracted from 10
imprints — **every imprint we could fetch produced at least one**. Statutory
provenance, one request, no ToS exposure, and it works on companies that
publish nothing else about their people.

### Why it produced no contacts

Verified against the stored bytes rather than assumed, the same way §B was:

| Company | Officers | Emails published |
|---|---|---|
| netzstrategen.com | 1 | `info@` |
| sipgate.de | 2 | `info@` |
| dpunkt.de | 2 | `hallo@` |
| mindmatters.de | 1 | `hallo@` |
| diva-e.com | 3 | `info@` |
| chefkoch.de | 5 | `david.breul@`, `dsa@funkemedien.de` |
| exxeta.com | 3 | `info@` |
| tourlane.de | 1 | `hello@`, `press@` |
| wunderflats.com | 2 | `info@`, `support@` |
| hellogetsafe.com | 2 | — |

**0 of 10 imprints publish a personal address for any officer they name.**

Chefkoch is the instructive exception: `david.breul@chefkoch.de` *is* a
person-level address, and it was correctly **not** attached, because David
Breul is not one of the five Geschäftsführung members listed — he is the
§18 MStV content-responsible person. Attaching it would have been precisely
the `company mailbox → person email` promotion the directive forbids.

### The generalisable finding

**Legal compulsion produces named people, not reachable people.**

The statute requires that *the company* be contactable — it is satisfied by
`info@`. It says nothing about the individual. The hypothesis in §C.3 assumed
that compelling disclosure of a person and compelling a contact route to that
person were the same duty. They are not, and that is why the pilot failed.

This is worth more than the pilot cost. It rules out the entire class:
Handelsregister, FCA, Companies House, SEC officer filings and every other
statutory register will name decision-makers and give no personal contact, for
exactly the same reason.

### Disposition

**The imprint strategy is kept, reclassified.** It is retained as a *buyer*
source, where it is measurably strong, and dropped as a *contact* source, where
it measured zero. `ImprintStrategy` remains in the waterfall because it costs
one request on companies that are in scope for it anyway and would capture a
personal address if one were ever published — but it is not counted on.

**Cost of the pilot:** `missing_contact` grew from 36 to 52. More buyers, none
reachable. That is an honest worsening of the headline ratio and is left
visible rather than hidden, because the buyers are real and the ratio is the
truth about them.

### What this changes about §J

§J.2 (Contracts Finder) and §J.3 (Companies House) are **downgraded**. Both are
organization/buyer sources whose contact leg was always assumed rather than
demonstrated, and §N now shows why that assumption fails for statutory sources
generally. Building either before a working contact channel exists would repeat
this pilot at larger scale.

**The next question is therefore not "which source lists more companies" but
"where does a person publish their own contact details".** §C.2 remains the only
supported answer — the individual's own web presence — and every accepted
prospect the system has still comes from it.
