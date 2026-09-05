# People-Rich Organization Sources

Research phase. **No production behaviour was changed while writing this.**

The question this document answers is not "where do we find people?" — four
experiments have now falsified that framing. It is:

> **Which organization discovery sources disproportionately lead to companies
> that publish their own decision-makers?**

Every number below was read from the live database on 2026-09-05, or fetched
live during this research. Anything not measured is labelled **HYPOTHESIS**.

---

## 1. The corpus this is measured against

| | |
|---|---:|
| organizations (unmerged) | 43 |
| buyers (person rows) | 80 |
| **accepted prospects** | **6** |
| distinct URLs fetched | 168 |
| fetch rows | 1204 |
| evidence rows | 822 |

Three discovery sources have ever run. `company_site` is enrichment, not
discovery, and is excluded from source accounting.

---

## 2. The six accepted prospects

| Person | Title | Company | Source | Contact | Email origin |
|---|---|---|---|---|---|
| Jeremy Keith | Cofounder | Clearleft | operator_list | jeremy@adactio.com | **own site** |
| Richard Rutter | Cofounder | Clearleft | operator_list | *(no email)* | clagnut.com surface |
| Chris How | Head of Experience Design | Clearleft | operator_list | chrishow101@gmail.com | **own site** |
| Louise Ash | Head of Events | Clearleft | operator_list | louise.ash@clearleft.com | **employer person page** |
| Jason Fried | Co-founder & CEO | 37Signals | operator_list | jason@basecamp.com | employer about page |
| André Hellmann | Managing Director | Netzstrategen | imprint_pilot_de | andre@netzstrategen.com | employer page |

**Four of six come from a single organization.** Five of six from
`operator_list`, which is a hand-supplied domain list — not an automated
discovery source at all. The best-performing source in this project has never
been automated.

### The shared shape

Every accepted prospect came from a company that is:

- **small and independent** — an agency or studio, not a funded scale-up
- **practitioner-led** — the buyer is a founder or a named craft lead
- **individually branded** — the people have their own public identities
- ICP-scored **23–38**, and organization status `active`, never `qualified`

---

## 3. The ICP inversion — the most important finding

| Organization status | ICP band | orgs | **accepted** |
|---|---|---:|---:|
| active | mid 30–70 | 2 | **5** |
| active | low <30 | 1 | **1** |
| qualified | **high 70+** | 10 | **0** |
| qualified | mid 30–70 | 11 | 0 |
| qualified | low <30 | 14 | 0 |
| rejected | low <30 | 5 | 0 |

**All 35 `qualified` organizations produced zero accepted prospects. All six
came from the three `active` ones scoring 23–38.**

The cause is in the scorer, not in luck. From `icp.py`:

```
weight_country        25.0
weight_hiring_signal  25.0   <- only obtainable from ATS job postings
weight_function_fit   20.0   <- only obtainable from ATS job postings
weight_size           20.0
weight_completeness   10.0
```

**45 of the 100 ICP points are only reachable by a company with an open ATS
board.** Measured breakdown:

| Company | ICP | hiring_signal | function_fit | accepted |
|---|---:|---:|---:|---:|
| Dropbox | 81.8 | 24.06 | 20.0 | 0 |
| Reddit | 75.2 | 24.19 | 20.0 | 0 |
| Clearleft | 38.3 | **0.0** | **6.0** | **4** |
| Netzstrategen | 30.8 | **0.0** | **6.0** | **1** |
| 37Signals | 23.3 | **0.0** | **6.0** | **1** |

The ICP score is currently **an ATS-participation score**. It ranks highest
exactly the companies that never yield a person, and ranks lowest the three
that produced the entire output of the platform.

This is a scoring defect, not a sourcing one — and it will silently suppress
any good new source that does not come with job postings attached.

---

## 4. Source funnel, measured

| Source | Orgs | Qualified | Buyers | **Accepted** | Distinct URLs | **Accepted/URL** | Buyers/org |
|---|---:|---:|---:|---:|---:|---:|---:|
| operator_list | 10 | 7 | 19 | **5** | 57 | **0.0877** | 1.90 |
| imprint_pilot_de | 20 | 18 | 35 | **1** | 57 | 0.0175 | 1.75 |
| greenhouse | 13 | 10 | 26 | **0** | 41 | **0.0000** | 2.00 |

Note that **buyers/org is flat across all three** (1.75–2.00). Buyer discovery
works everywhere. What differs by 5× is whether those buyers are ever
*reachable*. Buyer count is not a proxy for yield, and optimising it would have
told us nothing.

---

## 5. Why ATS is poor (§9)

ATS is not intrinsically low-value — it is **structurally mis-targeted**.

Every Greenhouse-discovered organization: Reddit, Dropbox, Airbnb, Stripe,
Figma, Asana, Monzo, Instacart, Databricks, GitLab, Robinhood, Doctolib,
Scandit. Thirteen for thirteen are late-stage or public tech companies.

The mechanism is selection, not coincidence: **a company large enough to run a
public Greenhouse board is large enough to have replaced named people with role
inboxes.** Its "about" page shows a leadership grid of 6 executives behind
`press@`, and its staff have no public individual presence.

Measured: Greenhouse orgs produced 26 buyers, 444 fetch rows, 41 distinct URLs,
**0 person contacts, 0 accepted prospects**.

ATS remains a legitimate *signal* source (a hiring company has budget). It is
a poor *people* source. Those are different roles and it should not be deleted —
it should stop being scored as if it were the ideal.

---

## 6. People-surface signals, measured against the corpus

Signals were not assumed to be equal; each was tested against real yield.

### Does the org have any people-shaped page?

| Has people page | orgs | buyers | accepted | buyers/org |
|---|---:|---:|---:|---:|
| **yes** | 25 | 59 | **6** | **2.36** |
| no | 18 | 21 | 0 | 1.17 |

**All six accepted prospects came from orgs with a people page.** Zero came
from orgs without one.

### Does the org have a URL *per person*?

Pattern: `/(team|people|about|staff|leadership|management|founders|crew)/<first>-<last>`

| Per-person URL | orgs | buyers | accepted | **accept rate** |
|---|---:|---:|---:|---:|
| **yes** | 4 | 14 | **4** | **28.6%** |
| no | 39 | 66 | 2 | 3.0% |

**A per-person URL is worth 9.5× on acceptance rate.** This is the single
strongest measured pre-crawl signal in the corpus.

### Proposed PEOPLE-SURFACE SCORE

Deterministic, cheap, and ordered by *measured* yield rather than intuition:

| Signal | Weight | Basis |
|---|---:|---|
| per-person URL path exists | **+50** | 28.6% vs 3.0% accept rate, measured |
| `/team` or `/people` page exists | +20 | 2.36 vs 1.17 buyers/org, measured |
| person page links an external personal domain | +15 | 3 of 6 accepted came this way |
| `/about` or `/company` only | +5 | weak; most orgs have one |
| Person JSON-LD present | +10 | **HYPOTHESIS** — not present anywhere in corpus |
| role-inbox-only contact page | **−15** | every company_contact_only org has one |

Threshold and calibration are deliberately left open: with 6 positives, any
fitted cut-off would be noise.

**Cost note:** the top two signals are readable from a **sitemap.xml alone** —
one request, no crawl. The codebase has no sitemap support at all today
(`grep -rn sitemap backend/app` returns nothing), and no sitemap has ever been
fetched. This is the cheapest unexploited signal available.

---

## 7. The people-rich metric (§7)

> **PEOPLE-RICH ORGANIZATION** = an ICP-qualified organization with at least one
> employer-owned person surface exposing at least one relevant buyer.

Measured on the current corpus:

- people-rich organizations / qualified organizations = **25 / 43 = 58%**
- accepted prospects / people-rich organization = **6 / 25 = 0.24**
- accepted prospects / org **without** a people surface = **0 / 18 = 0.00**

The second number is the one to move. Raw organization discovery is not.

---

## 8. New source classes researched

Robots and accessibility were checked live. **Robots.txt governs crawling, not
reuse** — terms of service were not reviewed and must be before any scale
collection.

| Source | Public? | Robots | Enumerable? | Verdict |
|---|---|---|---|---|
| **DBA (Design Business Assoc., UK)** | **yes, no login** | `Disallow:` empty = **allow all** | **one page, 302 domains** | **SELECTED** |
| Sortlist | **HTTP 403 to our UA** | permissive on paper | — | **rejected — blocked in practice** |
| Clutch.co | Cloudflare JS challenge on `/robots.txt` | undeterminable | — | rejected — would require evasion |
| Y Combinator | profiles 200, index `Disallow: /companies?*`, **no sitemap** | partial | **no clean way to enumerate slugs** | rejected as index |
| HubSpot ecosystem | JS gateway, no names in HTML | `Allow: /` | not without JS | deferred |
| Webflow / Shopify partners | permissive, JSON endpoints exist | permissive | **HYPOTHESIS** — not verified | deferred |
| Techstars / BIMA | permissive | permissive | startups, wrong shape (Techstars) | deferred |
| DesignRush | `*` blocks only `/cdn-cgi/` | permissive | listings *are* its product — ToS risk | deferred |
| Awwwards | `/directory/` allowed, query surfaces blocked | partial | sitemap only | deferred |

Two candidates that looked strongest on paper failed on contact:
**Sortlist 403s our user agent**, and **DBA's `members-sitemap.xml` is 12
near-empty person stubs** — not the directory. The real directory is a
different, unlisted path. Neither would have been caught without fetching.

---

## 9. Benchmark: DBA directory (measured, live)

**One request** to `https://www.dba.org.uk/dba-directory/` (HTTP 200, 652 KB):

| | measured |
|---|---:|
| distinct agency domains | **302** |
| `mailto:` addresses | 289 |
| `tel:` numbers | 282 |
| requests spent | **1** |

That is **7× the entire current corpus of 43 organizations, from a single
fetch**, with company name, website, region, phone and email already attached.

### Second hop — 12 randomly sampled agencies (seed 7)

Probed conventional paths in order, stopping at the first HTTP 200, 1s apart:

| Result | count |
|---|---:|
| exposed a people page | **10 / 12 (83%)** |
| no people page found | 2 / 12 |

### Third hop — production extractor on those 10 pages

Run through `app.extraction.people.extract_people`, the real production code,
not a bespoke heuristic:

| Agency | buyers | emails on same page |
|---|---:|---|
| pearlfisher.com | 12 | 0 |
| chaosdesign.com | 8 | role only |
| brandon-consultants.com | 6 | **anna.stanford@** + role |
| dynamo.ie | 4 | **roisin@ jamie@ rory@ siobhan@** |
| bloom-london.com | 3 | role only |
| beach-design.co.uk | 2 | **heather@ jane@** |
| truth-creative.co.uk | 1 | role only |
| wardour.co.uk | 1 | **emma.fisher@** |
| greatergood-brands.com | 0 | — |
| xfacta.com | 0 | — |
| **total** | **37** | **4 agencies with named-person email** |

Titles are overwhelmingly Tier 1: *Founder & CEO*, *Founding Partner*,
*Managing Director*, *Creative Founder*, *Head of Growth*, *Finance Director*.

### Measured funnel comparison

| | DBA (this benchmark) | greenhouse (live) | operator_list (live) |
|---|---:|---:|---:|
| requests | **23** | 41 | 57 |
| orgs reached | 12 | 13 | 10 |
| buyers | **37** | 26 | 19 |
| buyers/request | **1.61** | 0.63 | 0.33 |
| named-person emails on page | **≥8** | 0 | 4 |

**Accepted prospects: not yet measurable.** Acceptance requires domain
verification, ICP, identity resolution and contact validation to actually run.
Claiming an accepted-prospect rate from this benchmark would be exactly the
overclaim this project forbids. What is measured is that the two stages that
killed every previous source — *does a person surface exist* and *is a named
person's contact on it* — both pass here at 83% and 4-of-8.

---

## 10. Defects found while benchmarking

Recorded, **not fixed** — §8 forbids production changes in this phase.

1. **Cross-entity description contamination (real, live).** Thoughtbot's
   description is Twitch's; Clearleft's is Adactio's. `scoring.py` selects the
   3 *largest* `RawDocument` rows by `organization_id`, but second-hop personal
   and third-party pages are attached to the same org, so the biggest foreign
   page wins. Provenance then asserts `"the company's own meta description"` —
   a false statement stored as fact. 2 of 43 orgs affected; 7 orgs have foreign
   hosts attached. **The 22 live invariants do not catch this.**

2. **Email extraction welds adjacent words onto addresses.** Measured on
   dynamo.ie: `directorroisin@dynamo.iesiobhan`, `founderjamie@dynamo.ierory`;
   bloom-london: `4533hello@bloom-london.comstay`. The correct addresses are
   *also* extracted and the malformed ones fail validation, so nothing invalid
   ships today — but a source whose value is per-person emails should not rely
   on that. Needs a negative test before DBA ships.

3. **No sitemap capability exists.** `grep -rn sitemap backend/app` → nothing.
   The strongest people-surface signal (per-person URLs) is readable from a
   sitemap for one request, and the system cannot do it.

---

## 11. Source ranking against §10 criteria

| Criterion | DBA | Sortlist | YC | HubSpot | ATS (current) |
|---|---|---|---|---|---|
| ICP relevance | **high** — UK design agencies | high | low — startups | med | **low** — enterprise |
| domain resolution | **given directly** | given | given | JS | inferred |
| P(people pages) | **83% measured** | HYP | low | HYP | **0/13 measured** |
| buyer density | **3.1/org measured** | HYP | HYP | HYP | 2.0/org |
| duplication | low | HYP | low | HYP | low |
| request cost | **1 req → 302 orgs** | HYP | high | high | 1 req → 13 |
| blocking risk | **low, 200 to our UA** | **403 now** | med | med | low |
| accessibility | **allow-all robots** | permissive/blocked | index disallowed | JS gate | public API |

---

# FINAL DECISION BRIEF

## EXISTING WINNING COMPANY PROFILE

A **small, independent, practitioner-led agency or studio** — typically 10–200
people, founder- or craft-lead-run, where the leadership *are* the practitioners
and have public individual identities. Its site has a `/team` or `/about` page,
ideally a URL per person, and those pages carry either a named-person email or a
link to the person's own site. ICP currently scores this shape **23–38**.

The anti-profile is the late-stage tech company: high ICP, open ATS board,
leadership grid behind `press@`, zero reachable individuals.

## PEOPLE-RICH SIGNALS

Ranked by measured yield: **per-person URL path (+50, 9.5× accept rate)** >
`/team` or `/people` page (+20, 2× buyer density) > person page linking an
external personal domain (+15, 3 of 6 accepted) > `/about` only (+5).
Negative: role-inbox-only contact page (−15). Person JSON-LD is a
**HYPOTHESIS** — it appears nowhere in the corpus.

## BEST NEW SOURCE CLASSES

**Industry association member directories** — measured winner. Then
**vendor/partner ecosystem directories** (Webflow, Shopify — unverified), then
**curated agency directories** (ToS risk, listings are the product).
**Rejected: startup/accelerator portfolios** — they produce the ATS shape that
has already failed 13 times.

## BENCHMARK RESULTS

1 request → 302 agency domains. 12 sampled → 10 people pages (83%) → **37
named buyers**, 1.61 buyers/request vs 0.63 for ATS, with named-person emails
on 4 of 8 productive pages.

## SOURCE RANKING

1. **DBA / association directories** — only candidate with measured yield
2. Webflow & Shopify partner APIs — HYPOTHESIS, JSON endpoints exist
3. DesignRush / Awwwards — accessible, ToS risk
4. ATS — keep as a *signal* source, retire as a *people* source
5. Sortlist, Clutch, YC-as-index — rejected on access

## RECOMMENDED NEXT SOURCE

**A generic association/member-directory adapter, piloted on the DBA
directory.** One page, allow-all robots, 302 in-shape organizations, and every
downstream stage already exists. The adapter asserts only *"this organization
was listed here"* — a lead, not a fact — exactly like `domain_list`.

## EXPECTED ACQUISITION FUNNEL

Projections below are **HYPOTHESIS**, extrapolated from the 12-agency sample:

```
1 directory request      → 302 organizations   (MEASURED)
→ ~250 resolve a domain                        (HYPOTHESIS, 83%)
→ ~208 expose a people page                    (MEASURED rate 83%, on 12)
→ ~640 buyers                                  (MEASURED rate 3.1/org)
→ ~100 named-person emails                     (HYPOTHESIS, 4/8 productive)
→ accepted prospects: NOT PROJECTED
```

The last line is deliberately blank. Acceptance has never been measured for
this source and will not be claimed before it runs.

## PRIMARY RISK

**That agency people pages name the person but publish only `hello@`.** Four of
eight productive pages in the sample had role-inbox-only contact — the exact
`company_contact_only` state that 61 of 80 current buyers are stuck in. DBA
would then deliver buyers at 2.5× the rate and still convert at Thoughtbot's
rate of zero.

Secondary: single-source geographic concentration (UK-only), and ICP scoring
these companies 23–38 while ranking useless ATS companies 75+.

## KILL CRITERION

Measured over the first **50 DBA organizations**, kill the source if **fewer
than 5 accepted prospects** result — i.e. accepted/qualified-org < 0.10, below
the 0.24 the current people-rich orgs already achieve. Additionally kill on any
**false employer attribution**, or if named-person contacts fall below **1 in
10 buyers**.

---

## THE ONE NEXT PRODUCTION EXPERIMENT

> **Build an association-directory adapter and run it against the DBA
> directory, bounded to 50 organizations, with negative attribution tests.**

Scope, per §14: bounded benchmark; explicit acceptance metrics; false-positive
organization tests (a sponsor, an award body or the association itself must not
become an organization); duplicate tests against the 43 existing orgs; evidence
and provenance on every value; source attribution; request accounting; accepted
-prospect accounting. No broad rollout before those numbers exist.

**Not in scope:** the ICP re-weighting. It is a real and serious defect — 45 of
100 points are ATS-only, and it will rank every DBA agency below every useless
enterprise — but changing scoring *and* adding a source in one step would make
the result unattributable. Fix it as its own change, measured separately.
