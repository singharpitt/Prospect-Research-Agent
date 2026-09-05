# Person-First Acquisition — Design and Benchmark

**Date:** 2026-09-05 · **Status:** design only, no production behaviour changed
**Every figure below was measured. Where an earlier claim of mine turned out to
be wrong, it is corrected here rather than carried forward.**

---

## 0. A correction that changes the whole premise

The brief opens with the benchmark I reported:

> company-first contact yield ≈ 9% · person-first channel ≈ 50%

**That comparison was invalid, and it was mine.** The two numbers do not share a
denominator:

| | Denominator | Numerator | Rate |
|---|---|---|---|
| company-first | 80 buyers **whose employer is known** | 6 reachable as a person | **7.5%** |
| person-first | 12 personal sites that **exist** | 6 publish *some* contact | 50% |

The first measures *employer known → person reachable*. The second measures
*site exists → some contact on it, employer unknown*. Person-first was never
measured on the thing that makes a prospect.

**So this design begins by measuring the missing half.**

---

## 1. The benchmark that decides the question

On the same twelve personal sites, with deliberately generous patterns —
"works at X", "founder of X", "CTO at X", "at X, where…" — and 24 requests:

| | Result |
|---|---|
| reachable | **12 / 12** (the NAT64 fix restored these) |
| publish a contact | **6 / 12 (50%)** |
| **state an employer** | **1 / 12 — and that one is a false positive** |

The single "hit" was `tosbourn.com` → **"Toby"**, which is the site owner's
given name, not a company.

**Corrected person-first yield: 0 of 12 personal sites produce a prospect,
because a prospect requires an employer and these pages do not state one.**

### Why this is not a surprise in hindsight

A personal site is written for people who already know who you are. It carries a
name, a voice, opinions and a way to reach you. It does not introduce you,
because its readers arrived already knowing. The employer is exactly the fact a
personal site has least reason to publish.

The company page has the opposite property: it exists *to* say who works there
and in what role, and it says so under its own domain, which resolves the
organization for free.

---

## 2. What actually made the six accepted prospects work

Reconstructed from the evidence graph, not from theory.

| Person | Employer established by | Contact found on |
|---|---|---|
| Jeremy Keith | `clearleft.com/about/team` | `adactio.com` — **his own domain** |
| Richard Rutter | `clearleft.com/about` | booking link — **his own** |
| Chris How | `clearleft.com/about/team` | free provider, via `chrishow.co.uk` |
| Louise Ash | `clearleft.com/about/team` | `clearleft.com` — employer domain |
| Jason Fried | `basecamp.com/about` | `basecamp.com` — sibling domain |
| André Hellmann | `netzstrategen.com/en/imprint` | `netzstrategen.com` |

**Six of six had their employer established by the employer's own page. Not one
was discovered person-first.**

Three of six then found the *contact* off the employer's domain. That is the
real pattern, and it is not person-first at all:

```
EMPLOYER PAGE  →  person + role + organization + domain   (all four, free)
      ↓
   the link the employer publishes to the person's own site
      ↓
PERSONAL SITE  →  the contact
```

The personal site is the **second** hop, reached by a link the employer
published. It is a contact surface, never a discovery surface. The Phase 3 probe
inverted that and lost the only thing the first hop was providing.

> **What made the 50% work was the employer page that preceded it.**

### André Hellmann — the newest, and the cheapest

He became accepted during Phase 1's window fix, with **zero new requests**: the
imprint page carrying `andre@netzstrategen.com` was already on disk and had been
outside the twelve-row extraction window. Employer, role, domain and contact all
came from one statutory page the company is legally obliged to publish.

---

## 3. Source classes, graded in all seven roles

A source can be excellent in one role and useless in another; nothing is
rejected for being weak in one column. Grades marked **M** are measured on this
corpus, **P** are projected and say so.

| Source class | Org discovery | Person discovery | **Employer attribution** | Identity expansion | Contact discovery | Enrichment | Notes |
|---|---|---|---|---|---|---|---|
| Company team / leadership page | — | **strong M** | **strong M** | moderate | moderate M | strong | 6/6 accepted came through here |
| Statutory imprint (DE/AT/FR) | — | **strong M** | **strong M** | — | weak M | **strong M** | 22 officers/10 pages; legally compelled |
| Company registers (Companies House) | good | **strong P** | **strong P** | — | zero P | strong P | free API, needs a key |
| Conference / speaker pages | weak | **strong P** | **strong P** | good P | weak P | — | bio states "X, CTO at Y" by convention |
| Podcast guest pages | weak | strong P | **strong P** | good P | weak P | — | same convention, more prose |
| Author / byline pages | weak | good P | moderate P | good P | weak P | — | employer stated inconsistently |
| Association / trade directories | good P | strong P | **strong P** | — | moderate P | good P | membership *is* the attribution |
| Advisory / board pages | — | good P | **strong P** | — | zero P | — | names the organization by definition |
| Personal / professional sites | — | weak M | **zero M (0/12)** | — | **strong M (6/12)** | — | contact surface, not discovery |
| ATS boards | strong M | weak M | strong M | — | **zero M (0/13 orgs)** | size hints | measured dead for contacts |
| Public procurement (OCDS) | **strong M** (100/req) | — | — | — | zero M | sector | supplier names in bulk |

**The column that matters is employer attribution, and personal sites score zero
on it — measured, not projected.**

---

## 4. Employer attribution — the evidence policy

A person is attached to an organization only on evidence of these kinds. Reusing
the existing conservative resolution rather than building a second one.

### Sufficient on its own

| Evidence | Confidence | Why |
|---|---|---|
| Person appears on a page **under the employer's verified domain** | 0.85 | The organization is asserting it about its own staff, and the domain resolves the organization for free |
| Statutory register names them as an officer | 0.90 | A legally compelled disclosure |

### Sufficient in combination (two required)

- A third-party bio naming **both** company and role, **and** the named company
  resolving to a domain that independently names the person
- Two independent third-party sources agreeing on company **and** role
- A company page linking the person's own site, **and** that site naming the
  same company

### Never sufficient, individually or in aggregate

- name match alone · role match alone · surname match
- a company name merely appearing on the person's page
- textual proximity without a stated relationship
- a shared domain in an email address (a Gmail address proves nothing, and
  `jeremy@adactio.com` would wrongly resolve to "Adactio Ltd")

**Vetoes** (absolute, regardless of score), reusing `core/resolution.py`
semantics: the person's stated employer resolves to a different verified domain;
geography incompatible with the organization's; role incompatible with the
organization's size band; the source is a testimonial or credit rather than a
staff listing.

**Minimum to create an organization: 0.70 with at least one domain-backed
signal.** Below that the person is parked, never dropped and never guessed.

---

## 5. The pipeline, stage by stage

Network requests marked ⚡.

```
PERSON SOURCE (speaker page, register, directory)      ⚡ 1 per page, many people
   ↓  extract name + role + stated employer            0
ROLE CLASSIFICATION  (existing core/buyer.py)          0
   ↓  reject non-buyers before spending anything
EMPLOYER CANDIDATE   normalise, strip legal suffixes   0
   ↓  (keeping holdings/group/international — D-002)
ORGANIZATION RESOLUTION  block → score → veto          0
   ↓  existing core/resolution.py, unchanged
DOMAIN RESOLUTION     rank candidates, verify          ⚡ 1–3 per new org
   ↓  must corroborate the name (D-012)
CORROBORATION         does that domain name the person? ⚡ 1–2
   ↓  ← this is the gate person-first must pass
ICP GATING            geography, size band             0
   ↓  a person does not create an organization
CONTACT EXPANSION     the existing waterfall           ⚡ ≤5 per person
   ↓
CONTACT VALIDATION    syntax → DNS → MX → role         ⚡ DNS only
   ↓  no SMTP probe, ever
PROSPECT ACCEPTANCE   four axes, unchanged             0
```

**The corroboration step is the whole design.** It converts a claim on someone
else's page into the same evidence the six accepted prospects already have: the
employer's own domain naming the person.

---

## 6. Contact expansion, once employer attribution holds

Ordered by evidence strength, which is also roughly cheapest-first:

1. the source page itself (0 requests — already fetched)
2. employer's person page
3. employer's team / leadership page
4. **the personal site the employer links** ← where 3 of 6 contacts came from
5. employer's contact page
6. statutory imprint, where the jurisdiction compels one
7. author / speaker pages naming the person
8. sibling and related domains
9. public documents

Person and company contacts stay in separate fields throughout. No inferred
address is accepted because a domain has MX — that rule is unchanged and is
covered by live invariants.

---

## 7. Ranked source table

ROI is per request, for **accepted prospects** — not people, organizations or
raw addresses.

| Source | Person yield | Employer attribution | Contact yield | ICP signal | Req cost | Block risk | Quality risk | Effort | ROI |
|---|---|---|---|---|---|---|---|---|---|
| **Conference / speaker pages** | high P | **high P** — "X, CTO at Y" is the format | low P | high P | 1 page → many people | low | **medium** (identity) | 3–4 d | **best P** |
| **Companies House officers** | high P | **highest P** — statutory | zero P | medium | 1/org, free key | none | low | 2–3 d | high P |
| Association / trade directories | high P | high P — membership is the claim | medium P | **high P** | 1 page → many | low | low | 3 d | high P |
| Statutory imprint (already built) | **high M** | **high M** | **zero M** | medium | ≤2/org | low | low | done | buyers only |
| Podcast guest pages | medium P | high P | low P | medium | 1/episode | low | medium | 4 d | medium P |
| Personal sites | **low M** | **zero M** | **high M** | low | 2/site | low | low | done | **contact surface only** |
| ATS boards | low M | high M | **zero M** | low | low | low | low | done | **rejected** |

---

## 8. Benchmark required before any production rollout

Two cohorts of comparable size, run through the same acceptance criteria.

**A — company-first control:** 20 new organizations, current pipeline.
**B — person-first:** one speaker-page source yielding ≈20 people with stated
employer and role, then employer resolution → domain → ICP → contact.

Report for each: person candidates · valid buyers · **employer-resolved** ·
ICP-qualified organizations · contact surfaces · person emails · person phones ·
professional URLs · **accepted prospects** · requests · blocked hosts ·
**false employer associations** (target: 0).

**Person-first is justified only if it beats company-first on accepted prospects
per request.** Person count, organization count and raw addresses do not count.

**Kill criterion, fixed now:** if false employer associations exceed zero, or
accepted-per-request is below the control, person-first discovery is not
adopted — the personal-site *contact* hop is kept regardless, because it is
already producing.

---

## DECISION BRIEF

### Recommended acquisition architecture

**Employer-first discovery, person-first contact expansion.** Discover people on
sources that state their employer as a matter of convention — speaker bios,
statutory registers, association directories — resolve that employer to a
verified domain, corroborate the person against that domain, and only then run
the existing contact waterfall, whose most productive hop is the personal site
the employer links. This is what the six accepted prospects already did; the
design generalises the source of the first hop rather than inverting it.

### Top 3 source classes to implement first

1. **Conference and event speaker pages** — one page yields many people, and the
   bio format "Name, Role at Company" supplies all three fields at once
2. **Companies House officers** — statutory attribution, free, UK
3. **Association and trade directories** — membership is itself the employer
   claim, and it carries an ICP signal

### Expected yield hypothesis

Speaker pages: ~20 people per page, ~70% with a stated employer, ~50% resolving
to a verifiable domain, and contact yield thereafter matching the current
employer-page channel (~8%) plus the personal-site hop where the employer links
one. **Roughly 1 accepted prospect per speaker page.** Explicitly a hypothesis;
the benchmark exists to falsify it.

### Expected request cost

1 per speaker page + 1–3 domain verification per new organization + 1–2
corroboration + ≤5 contact acquisition per buyer. **≈8–11 requests per accepted
prospect** if the hypothesis holds, against ~24 today.

### Employer attribution strategy

Domain-backed or statutory evidence, or two independent agreeing sources.
Vetoes absolute. Minimum 0.70 with at least one domain-backed signal. Ambiguity
parks the person for review; it never guesses and never drops.

### Contact expansion strategy

The existing waterfall, unchanged, with the personal-site hop kept as the
highest-value step — it produced 3 of the 6 accepted contacts. Person and
company contacts stay separate.

### Main data-quality risks

**False employer association is the one that matters**, and it is worse than
every failure this project has had, because the record would look complete and
export cleanly. Mitigated by requiring domain-backed corroboration, and caught
by a new live invariant asserting every person-first organization link carries
its evidence.

Secondary: speaker bios go stale — a role from 2019 is not a role today, so
observation dates must gate acceptance the way staleness already does.

### Main crawler risks

Low. Event sites are small and static, registers are APIs. Existing politeness,
cooldowns, SSRF and robots handling are unchanged. **The NAT64 fix is a
precondition** — 73 of 122 hosts were unreachable, and speaker sites are exactly
the long tail that was affected.

### Benchmark required before production rollout

Section 8, run in full, with the kill criterion applied honestly.

### Exact implementation order

1. Employer-attribution evidence policy and its live invariant *(no crawling)*
2. Person → employer resolution reusing `core/resolution.py`
3. One speaker-page adapter, one site, ~20 people
4. Run the benchmark, both cohorts
5. Decide from the measurement; only then generalise the adapter

### The one recommendation

> **Build the employer-attribution layer first, and prove it against a single
> conference speaker page before writing a second adapter.**

Attribution is the only thing standing between this system and a much larger
supply of buyers: sources that name people are abundant and cheap, and the six
prospects we have all rest on employer evidence the company itself published.
Personal sites are a proven contact surface and a measured non-starter for
discovery — 0 of 12 state an employer — so they stay where they already work, at
the second hop.

Building the adapter first would produce people we cannot attach to companies,
which is the same mistake as fetching more pages for buyers we cannot reach.
