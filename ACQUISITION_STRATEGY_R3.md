# Acquisition Strategy R3 — person-identity expansion

**Date:** 2026-09-01 · **Status:** research complete, pilot defined
**Constraint:** ₹0 recurring. No LinkedIn. No XING. No paid index.

Follows `ACQUISITION_STRATEGY_R2.md`. Everything below was measured against the
**real 52 unreachable buyers** in the live database, not against examples.

---

## A. The problem, restated

Not "find more company sources". Given a known buyer — person, role,
organization, domain, country, aliases, existing evidence — **discover public
web surfaces belonging to that exact person** and extract legitimate contact
evidence.

```
organization → buyer → PUBLIC IDENTITY SURFACE → contact → prospect
```

Provenance and confidence on every edge. A buyer may have zero, one or many
surfaces; they are ranked, tried cheapest first, and the search stops when the
evidence suffices (D-035, D-036).

---

## B. The discipline that governs every result here

**A name match is not an identity match.** OpenAlex returns 24 people called
"Jeff Foster"; none is Redgate's. Attaching a contact on a name alone would put
a real person's address against a different real person — the worst failure
this product can produce, and one that would look like success in every count.

So every source below is scored twice: **any name hit**, and **employer-confirmed
hit** — the source independently naming the organization we already knew. Only
the second counts.

---

## C. Mechanism 1 — surfaces already in stored pages (0 requests)

Before asking the web, ask the pages on disk.

**17 of 52** unreachable buyers have an off-site domain near their name. After
removing the company's own infrastructure and social networks, the real signal
is much smaller:

| Domain found | What it actually is | Useful? |
|---|---|---|
| `chefkoch-cdn.de` | the company's own CDN | ✗ |
| `hellogetsafe.com` | the company's own alternate domain | ✗ |
| `europa.eu` | the ODR link every German imprint carries by law | ✗ |
| `xing.com` | social network — same exclusion as LinkedIn | ✗ |
| **`rheinwerk-verlag.de`** | dpunkt's parent publisher — **sibling company** | **✓** |
| **`leadingdesign.com`** | Clearleft's conference brand — **sibling domain** | **✓** |
| **`passdatacommunitysummit.com`** | Redgate CEO's **speaker page** | **✓** |

**Real yield: ~3–5 surfaces from 52 buyers, at zero requests.** Small, free,
and worth wiring — but not the answer. The ceiling is low for a structural
reason: we have only ever stored the company's *own* pages, and identity
expansion is by definition about surfaces elsewhere.

---

## D. Mechanism 2 — person-keyed public registries (free, no key)

Probed against 16 real unreachable buyers.

| Source | Any name hit | **Employer-confirmed** | Verdict |
|---|---|---|---|
| ORCID | 4/16 | **1/16** (Ali Dasdan, Dropbox) | Works only for genuine researchers |
| OpenAlex | 10/16 | **0/16** | Every hit was a different person |
| Wikidata | 7/16 | **0** — not confirmable at all | Unusable as-is |

**~6% confirmed yield, and only for the research-adjacent.** Worth keeping as a
cheap late-stage check for deep-tech founders — Scandit's co-founders are ETH
PhDs — and worthless as a general mechanism.

---

## E. Mechanism 3 — a web-wide content index

This is what identity expansion actually wants: search the web for a person's
name and get pages that mention them alongside their employer. **No free,
ToS-clean option exists.**

| Index | Status | Why |
|---|---|---|
| **Marginalia** | **Excluded — licence** | Free key is non-commercial only (CC-BY-NC-SA 4.0); this is a commercial product. Commercial keys are metered and paid |
| **Common Crawl** | **Usable, but URL-keyed** | Free, no key, 127 crawls. Enumerates *what a domain published*; cannot search *for a person* |
| LinkedIn / XING | **Excluded** | Directive and ToS. No scraping, no fake accounts, no cookie extraction, no CAPTCHA bypass, no proxy evasion |
| GitHub | **Excluded — ToS** | "may not use the API … for spamming purposes" (R2 §F) |
| Brave / Mojeek / SerpAPI | Excluded | Paid, or a free tier that is a subscription |
| SearXNG (self-hosted) | Excluded | Proxies engines that forbid it; moves the ToS problem rather than solving it |

**This is the central finding of R3.** Identity expansion cannot be solved by
"search the web for the person" under a zero-budget, ToS-clean constraint. Any
design that assumes a search index is not buildable here, and should not be
started.

### What Common Crawl *is* good for

It answers "does this domain exist and what did it publish?" **without sending a
single request to that domain.** That makes it a free verifier for candidate
domains — protecting the development IP, which is exactly the constraint we are
under. It cannot generate candidates, only test them.

---

## F. What the measured evidence leaves

Ranked by measured yield per request, per unit of engineering, per unit of IP
risk. All three are shapes the system has **already solved at least once**.

| # | Mechanism | Shape it recovers | Requests | Evidence |
|---|---|---|---|---|
| 1 | **Sibling / related-domain expansion** | Jason Fried (`basecamp.com` for a 37signals person) | 0–2 | §C: rheinwerk, leadingdesign, hellogetsafe |
| 2 | **Employer-site person surfaces** — author pages, bylines, event and podcast pages the company runs | Louise Ash (`clearleft.com`, but not on the team page) | 1–3 | §C, and 5 of 52 are `site_barely_crawled` |
| 3 | **Candidate personal domain + Common Crawl verification** | Jeremy Keith (`adactio.com`) — partially | 0 to CC, 1 to target | §E; low recall by construction |

**Honest limit on #3.** `adactio.com` is not derivable from "Jeremy Keith", so
name-based generation would not have found the one case that motivates it.
It is included because it is nearly free and its failures cost the target
nothing, not because it is expected to work often.

---

## G. Sources reclassified, not discarded (D-035)

A source is graded in four roles independently.

| Source | Organization | Buyer | Identity expansion | Contact |
|---|---|---|---|---|
| ATS boards (Greenhouse) | **strong** | good | — | **zero** (measured) |
| Statutory imprint (DE/AT) | — | **strong** (22 officers / 10 pages) | — | **zero** (measured) |
| Companies House / registers | good | **strong** (projected) | — | zero (R2 §N) |
| Contracts Finder | **strong** (100/request) | — | — | zero |
| ORCID / OpenAlex | — | — | **weak** (1/16) | — |
| Common Crawl | — | — | **verifier only** | — |
| Company's own site | — | strong | **moderate** | moderate |

Nothing here is deleted. Each is kept in the role it earned.

---

## H. Pilot design

**Population:** the 52 unreachable buyers already in the database. No new
organizations are acquired — R2 demonstrated what that produces.

**Build:** an `IdentitySurface` stage between buyer and contact, with its own
provenance and confidence, carrying mechanisms 1 and 2 from §F. Mechanism 3 is
deferred until 1 and 2 are measured, because it is the weakest and the most
likely to waste requests.

**Budget:** ≤3 requests per person, reusing the existing per-host politeness,
cooldown and cache. No web-wide crawling.

## I. Success / failure criteria — fixed before the run

| Metric | Baseline | Succeeds if | Fails if |
|---|---|---|---|
| buyer → identity surface | — | **≥ 20%** of the 52 | < 10% |
| identity surface → contact candidate | — | ≥ 30% | < 10% |
| **buyer → usable contact** | **16%** (5/32) | **≥ 20%** overall | ≤ 16% |
| **accepted prospects** | **5** | **≥ 8** | ≤ 5 |
| requests per accepted prospect | ~35 | ≤ 25 | > 60 |
| blocked-host rate | 15% | < 20% | ≥ 40% |
| **contacts attached to the wrong person** | 0 | **0** | **any** |

The last row overrides every other row. A surface that cannot be tied to this
person by independent confirmation of the employer is discarded, however
promising it looks.

**Unchanged regardless of outcome:** never `inferred → observed`, never
MX-valid → mailbox-verified, never company mailbox → person email, never
fabricate. Acceptance criteria are not touched to improve a number.
