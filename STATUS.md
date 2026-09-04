# System Status — Prospect Research Agent

**Last updated:** 2026-09-04 · measured live
**Verdict: Production V1 is NOT complete.** See §11 for the open gates.

---

## Contents

| § | | § | |
|---|---|---|---|
| [1](#1-what-this-is) | What this is | [8](#8-architecture) | Architecture |
| [2](#2-running-it) | Running it | [9](#9-crawl-safety) | Crawl safety |
| [3](#3-the-funnel) | The funnel | [10](#10-cost) | Cost |
| [4](#4-why-27-buyers-are-unreachable) | Why 27 are unreachable | [11](#11-gates) | Gates |
| [5](#5-the-contact-waterfall) | The contact waterfall | [12](#12-defects-worth-naming) | Defects worth naming |
| [6](#6-source-yield) | Source yield | [13](#13-known-data-quality-gaps) | Data-quality gaps |
| [7](#7-whats-being-built-next) | What's next | [14](#14-roadmap) | Roadmap · [15](#15-git) Git |

---

## 1. What this is

A platform that produces **qualified human prospects**. The unit of output is a
person, not a company:

```
QUALIFIED ORGANIZATION + RELEVANT DECISION-MAKER + USABLE CONTACT INFO
+ EVIDENCE + CONFIDENCE = ACCEPTED PROSPECT
```

A company is an **input**. Discovering a company and stopping there is not a
result — it is the first of six things that have to be true.

The system discovers organizations from free public sources, scores them
against a configurable ICP, verifies their websites, finds the people inside
who can authorise a purchase, acquires contact details, and records **why** it
believes each claim. Every value in the UI traces back to a URL, a source, a
trust score and a collector version.

Two rules shape everything downstream:

- **Buyers, not employees.** A person earns a row only if their title implies
  they can authorise, block or champion a purchase. The workforce is never
  enumerated.
- **Nothing is claimed that was not observed.** An inferred address is labelled
  an inference. **No SMTP probing is performed and none is claimed.** A
  catch-all domain is reported `accept_all`, never `deliverable`.

---

## 2. Running it

| Service | State | Where |
|---|---|---|
| Operator UI | Up | **http://localhost:5173** |
| API | Up · healthy | http://localhost:8000/docs |
| Worker | Up · healthy | — |
| PostgreSQL 17 | Up · healthy | localhost:5434 |

```bash
docker compose up -d                                        # start everything
docker compose run --rm api python -m app.cli stats         # funnel summary
docker compose run --rm api python -m app.cli contact-gaps  # why buyers are unreachable
docker compose run --rm api python -m app.cli validate       # 22 data invariants
docker compose run --rm api python -m app.cli coverage       # field-level coverage
docker compose run --rm api python -m app.cli backup --verify   # backup + restore-test
docker compose run --rm api python -m pytest -q             # 903 tests
```

**To see the data:** UI → *Prospects*, one row per person. The table
distinguishes a **person email** from a **company mailbox**, and an
**observed** address from an **inferred** one, on the row itself — a shared
mailbox is not a way to reach a person and must not read like one.

UI → *Contact queue* is the work list: every buyer we have identified and
cannot reach, with the gap, the strategies already attempted, the requests
spent, and what would change it. Gaps that no further crawling can close are
styled as finished rather than pending. Click any row for the
full chain — person → role → organization → contact → evidence → confidence →
source — plus the four acceptance criteria and the four confidence axes scored
independently. Export with the CSV button or `GET /api/export/prospects.csv`
(33 columns).

Ports are 5434/8000/5173 because 5432 and 5433 are taken by other projects on
this machine.

---

## 3. The funnel

Measured live from the database.

```
 43  organizations discovered      (23 baseline + 20 imprint pilot)
 56  domains verified
 36  organizations qualified       (5 rejected · 2 unscored)
 57  buyers identified
 23  email addresses               (5 usable · the rest role mailboxes)
─────────────────────────────────────
  5  ACCEPTED PROSPECTS
 52  missing contact
  0  insufficient evidence
```

| Conversion | Rate |
|---|---|
| organization → qualified | 84% |
| qualified → ≥1 buyer | 61% |
| **buyer → usable contact** | **8.8%** |
| **buyer → accepted prospect** | **8.8%** |

**The ratio got worse, and that is the honest reading.** The imprint pilot (§7)
added 20 organizations and 25 real Tier-1 buyers and produced **zero** contacts,
so `missing_contact` grew from 27 to 52. The buyers are real; the ratio is the
truth about them, and it is left visible rather than hidden by removing them.

### The five that work, end to end

| Person | Organization | Contact | How it was obtained |
|---|---|---|---|
| Jason Fried | 37Signals | `jason@basecamp.com` | observed on a sibling domain |
| Jeremy Keith | Clearleft | `jeremy@adactio.com` | company page → personal site |
| Chris How | Clearleft | `chrishow101@gmail.com` | personal site |
| Louise Ash | Clearleft | `louise.ash@clearleft.com` | observed on the company site |
| Richard Rutter | Clearleft | booking link | `calendar.app.google/…` |

**All five addresses were observed.** Every address in the database is
`acquisition_method = observed`; no inferred address has ever been strong
enough to accept.

## 4. Why 52 buyers are unreachable

`contact-gaps` runs a diagnosis over every buyer without a usable contact and
answers one question: *would more work help?*

| Gap | N | Share | More work? |
|---|---|---|---|
| `no_public_contact` | 35 | 67% | **No.** Every free strategy ran and found nothing |
| `pattern_undetermined` | 12 | 23% | Yes — one more observed address at that domain |
| `site_barely_crawled` | 5 | 10% | Yes — crawl more of the company's own site |

**17 of the 52 are still actionable.** The operator can see which, per person,
in the contact queue (§2).

**This is the finding, and it is uncomfortable.** thoughtbot, PostHog, Plausible,
Dropbox, Stripe, Redgate and Scandit publish **no personal contact details
anywhere on their own sites** — not on team, about, author or contact pages.
Crawling harder is not the answer. It was tested, and it is not the answer.

### The claim was audited, not trusted

96% terminal is convenient enough to be suspicious. A weak waterfall wearing an
honest-sounding label looks identical to a strong one from the outside, so the
claim was checked **against the stored bytes**: every fetched page of every
qualified organization re-scanned for anything address-shaped that never
reached the `emails` table.

Nine candidates surfaced. All nine were correctly excluded:

| Found in the bytes | What it actually is |
|---|---|
| `bocoup@fosstodon.org` | a Mastodon handle |
| `construction-hero@2x.jpg`, `half-carrot@3x-…png` | retina image filenames |
| `jane.diaz@stripe.com`, `name@company.com`, `jennyforrest@gmail.com` | documentation placeholders |
| `partnerprogram@`, `northerneuropesales@red-gate.com` | role mailboxes |

**No real personal address had been dropped.** The 96% is a measurement, not a
label. (D-034)

### Diagnosis vocabulary

The full set, so a gap is never a shrug: `RESOLVED`,
`PATTERN_KNOWN_NOT_APPLIED`, `PATTERN_UNDETERMINED`, `COMPANY_MAILBOX_ONLY`,
`NO_ADDRESS_ON_FETCHED_PAGES`, `PERSON_PAGE_NOT_FETCHED`, `SITE_BARELY_CRAWLED`,
`ADDRESS_REJECTED`, `DOMAIN_ACCEPTS_NO_MAIL`, `NOT_ATTEMPTED`,
`NO_PUBLIC_CONTACT`. Each carries a remedy string. Only `NO_PUBLIC_CONTACT` is
terminal, and it is gated on the waterfall having actually run to exhaustion.

---

## 5. The contact waterfall

Ordered by **evidence strength**, not by convenience. Stops as soon as it is
confident enough (0.75). Budget: **5 requests per person**.

| Strategy | Requests | Max confidence | What it does |
|---|---|---|---|
| `stored_pages` | 0 | 0.90 | Mines pages already fetched — free, no network, no block risk |
| `person_page` | ≤2 | 0.90 | The company's own per-person page, via links or path templates |
| `personal_site` | ≤3 | 0.85 | The site that page links to |
| `domain_pattern` | 0 | **0.50** | Inference from ≥2 observed addresses at the domain |

The pattern strategy is capped at 0.50 deliberately: an inferred address is an
inference, and on a catch-all domain neither the address nor its acceptance was
ever observed. It is too weak to ship on its own — which is exactly why it has
never produced an accepted prospect here.

**What actually works is the third row.** A company's per-person page links the
person's own site, and people publish an address there because they *want* to be
reached:

```
clearleft.com/about/team/jeremy-keith  →  adactio.com  →  jeremy@adactio.com
```

Acquisition and validation are kept as **separate axes**. `acquisition_method`
(observed / structured / pattern_inferred / provided) says where an address came
from; `status` (deliverable / accept_all / role_account / undeliverable) says
whether it can be delivered. Collapsing the two is the overclaim that makes
bought lists worthless.

**Email validation is DNS-only by design.** Syntax → domain → DNS → MX → role →
disposable → cached domain profile. No SMTP probing: connecting to a stranger's
mail server is how a residential IP lands on a blocklist, port 25 is filtered on
most consumer connections, and many providers accept everything anyway.

---

## 6. Source yield

The metric that decides where effort goes. Attributed to the source that
**discovered** each organization.

| Source | Kind | Orgs | Qualified | Buyers | **Accepted** |
|---|---|---|---|---|---|
| `operator_list` | manual, smaller companies | 10 | 7 | 20 | **5** |
| `greenhouse` | ATS boards | 13 | 10 | 12 | **0** |

**The finding this table exists to show:** Greenhouse discovers companies and
finds buyers, then produces **zero** contacts and therefore zero prospects.

This is a **sourcing** conclusion, not a scoring one. Famous ATS boards are
large companies, and the pipeline is not failing on them — it is correctly
reporting that they publish nothing to find.

---

## 7. What's being built next

Two hypotheses have now been tested and written up in full in
`ACQUISITION_STRATEGY_R2.md`. Both failed, and the second failed usefully.

### Tested: "agencies publish their people" — **refuted**

Four of five accepted prospects came from Clearleft, a design agency. Our own
corpus refutes the generalisation: five agencies, and only Clearleft produces
contacts. **Thoughtbot is the counter-example** — 76 pages crawled, 4 buyers,
**0** personal contacts. Being an agency does not predict reachability.

### Tested: "legal compulsion beats voluntary disclosure" — **refuted, usefully**

Germany and Austria compel a commercial website to name the natural persons
authorised to represent the company. 20 DE/AT companies were seeded and run
end to end against criteria fixed in advance.

| Metric | Baseline | Target | Measured | |
|---|---|---|---|---|
| buyer → usable contact | 16% | ≥ 25% | **0%** | ✗ |
| accepted prospects | 5 | ≥ 8 | **5** | ✗ |
| false person names | 0 | 0 | 0 | ✓ |

**It is an excellent buyer source and a useless contact source.** Every imprint
we could fetch produced at least one named Tier-1 officer — 22 across 10 pages,
with statutory provenance, for one request. And **0 of 10 published a personal
address** for any officer they name; every compelled email is `info@`, `hallo@`
or `hello@`.

**The generalisable finding: legal compulsion produces named people, not
reachable people.** The statute requires that the *company* be contactable and
is satisfied by a shared mailbox. It says nothing about the individual. That
rules out the whole class at once — Handelsregister, Companies House, FCA, SEC
officer filings — so those are downgraded rather than built.

Chefkoch is the instructive case: its imprint *does* carry a person-level
address, and the strategy correctly declined to attach it, because that person
is the §18 MStV content officer and not one of the five managing directors
listed above him.

### What survives — corrected

The earlier write-up concluded "the individual publishes a way to be reached on
their own web presence". **That is too narrow, and our own data says so.** The
five accepted prospects arrived through five *different* surfaces, and two are
not the person's property at all:

| Person | Surface | Whose property? |
|---|---|---|
| Jeremy Keith | personal domain `adactio.com` | his |
| Chris How | free provider, reached from a personal site | his |
| Richard Rutter | booking link | his |
| Jason Fried | sibling company domain `basecamp.com` | a company's |
| Louise Ash | employer domain `clearleft.com` | her employer's |

Three of five are self-published, which is exactly what made the narrower
theory look supported. Building on it would have excluded two of the five cases
the system has already solved.

**The supported statement is weaker and more useful:** *some decision-makers
have a public, person-level contact surface somewhere on the web.* Where it
lives is not predictable from the company, and not predictable from the person
either. It has to be searched for.

### The next problem, stated properly

Not "find more company sources". It is:

> Given a known buyer identity — person, role, organization, domain, country,
> aliases, existing evidence — discover public web surfaces belonging to **that
> exact person**, and extract legitimate contact evidence from them.

This adds a stage to the acquisition graph (D-036):

```
organization → buyer → PUBLIC IDENTITY SURFACE → contact → prospect
```

with provenance and confidence on **every edge**, because the source that finds
the company, the source that names the buyer, the source that finds their
public surface and the source that yields the contact are four different things
and were never required to be the same (D-035).

A buyer may have zero, one or many surfaces. They are ranked, tried cheapest
first, and the search stops when the evidence suffices — the same shape as the
existing contact waterfall, one level up.

**The critical funnel from here:**
`buyers attempted → identity surfaces found → contact candidates → usable
contacts → accepted prospects`, against a 16% buyer→contact baseline and 5
accepted, without touching the acceptance criteria.

## 8. Architecture

```
sources ──▶ discovery ──▶ entity resolution ──▶ domain verification
                                                       │
                                                       ▼
                                            ICP scoring (band, not gate)
                                                       │
                                                       ▼
                            buyer discovery ──▶ contact acquisition
                                                       │
                                                       ▼
                                       prospect evaluation ──▶ API · UI · CSV
```

**Stack.** Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 17 ·
React 18 · Vite · TypeScript. Everything in Docker Compose. 23 tables.

**Queue.** PostgreSQL `SELECT … FOR UPDATE SKIP LOCKED` — priority-ordered,
leases with a reaper for dead workers, and a partial unique index on
`dedup_key` so enqueueing is idempotent. No Redis, no Celery, no extra moving
part to operate. 10 job types: `source.discover`, `domain.verify`,
`org.score_icp`, `buyer.discover`, `contact.acquire`, `email.infer`,
`prospect.evaluate`, `maintenance.{reap,schedule_refresh,backup}`.

**Evidence is append-only.** `Source.trust_score` (slow-moving, per source) is
kept separate from `Evidence.confidence` (per observation), because "this
registry is usually right" and "this particular page said so clearly" are
different claims. Resolution is **best supporting source × a capped logarithmic
corroboration bonus** — deliberately not a sum, because web sources copy each
other and five copied directories must never outvote a registry. (D-004, D-010)

**Entity resolution** is block → score → **veto** → decide, and a veto is
absolute regardless of score. Outcomes are merge, reject, or **park for human
review**; merges are soft and reversible, and merging is never transitive.
Legal-suffix normalisation deliberately keeps *holdings*, *group* and
*international*, because those words distinguish corporate relatives — folding
them is a direct path to merging a parent with its subsidiary.

**Prospect acceptance** produces four outcomes, not two: `accepted`,
`missing_contact`, `insufficient_evidence`, `rejected`. "Right person, cannot
reach them" is closeable work; "wrong person" is not. Reporting both as
`rejected` throws that distinction away. Four confidence axes — organization,
identity, role, contact — stay separate for the same reason.

**ICP.** Size names a band (1–10, 11–50, 51–200, 201–1000, 1000+) which selects
a **buyer collection strategy**; it is not an inclusion ceiling. In a
ten-person company the founder is the entire decision unit, so eight department
heads would be wasted crawl budget. Geography is global — US, UK, France,
Australia, Switzerland and anywhere else there is scraping capacity.

---

## 9. Crawl safety

Being a good citizen is also self-defence: the IP is the asset.

- **SSRF:** resolve → require *every* returned address to be publicly routable →
  connect to a **pinned IP** with an explicit `Host` header and an
  `sni_hostname` extension, so TLS still verifies the true hostname. Redirects
  are followed manually and **revalidated at every hop** — a public URL that
  redirects inward is a real attack shape and is logged loudly.
- **Politeness:** low concurrency, per-domain rate limiting, adaptive
  throttling, `robots.txt` honoured and cached, connection reuse.
- **Backoff:** 403/429 puts the host in cooldown; a permanent failure is not
  retried, because retrying a 403 only wastes budget and antagonises the host.
- **Budgets:** per-source and per-person request budgets. No blind crawling, no
  aggressive retry loops.
- **Redirect cycles** raise on the hop that closes them (D-033), so a loop costs
  one request rather than the whole allowance.
- **No paid proxies.** None are used and none are required.

---

## 10. Cost

**₹0 recurring.** No paid API, dataset, proxy, verifier, enrichment service or
commercial database is a dependency — not Apollo, ZoomInfo, Lusha, Cognism,
Hunter, Dropcontact, or Clay. Everything runs on self-hosted open-source
components and public pages.

Commercial adapters may exist architecturally in future, but **V1 must never
require one**, and the current implementation does not.

---

## 11. Gates

| Gate | State | Detail |
|---|---|---|
| Security | ✅ | 3 vulnerabilities found and fixed · 44 regression tests |
| Performance | ✅ | 200k prospects: list 132 ms, search 0.19 ms, 567 MiB idle |
| Backup — database | ✅ | restore **proven** into a scratch DB with row-count comparison |
| Backup — evidence archive | ⚠️ | created and hashed, **never restore-tested** |
| Data-quality review | ✅ | **22 executable invariants** (`app.cli validate`), each proved by a test that breaks it on purpose |
| API contract | ✅ | every UI endpoint's status, content type and schema; frontend fetch paths matched against published routes |
| **Independent review** | 🔶 | two passes; 11 defects fixed in the first, second pass under way |

903 passing tests are **not** a substitute for the independent review. Tests
encode what was already thought of; a review is for what was not.

### The three security findings, fixed

1. **Stored `javascript:` URL reaching the operator's browser.** LinkedIn URLs
   were validated with a substring test. The severity came from an interaction
   with our own design: the UI proxy attaches the operator token to every
   request, so any script running on that origin is authenticated **without ever
   seeing the token**. URLs are now validated by scheme and host, and the
   frontend has `safeHref` / `safeMailto` / `safeTel` helpers.
2. **CSV formula injection.** A job title of `=WEBSERVICE(…)` executed when the
   operator opened the export — outside anything server-side hardening could
   reach. Every exported cell is now neutralised.
3. **Authentication failed open.** An empty `API_TOKEN` served everything,
   because `development` is the default environment. Auth now **fails closed**;
   `ALLOW_UNAUTHENTICATED` is the single explicit opt-out. **A default
   deployment configuration must be secure, and an empty variable is not
   permission.**

---

## 12. Defects worth naming

Kept because each one was invisible from the inside, and the class of mistake
matters more than the instance.

**The canonicaliser made entire hosts unreachable.** (D-032) `canonical_url`
stripped trailing slashes, which deduplicates well — `/company` and `/company/`
are usually one page. `scandit.com` answers `/company` with a 308 back to
`/company/`; we re-stripped the slash every hop, the two never converged, and
the fetch died on "exceeded 5 redirects" — looking exactly like the site
blocking us. **It was answering us correctly.** The path is the server's
namespace, so the canonicaliser stopped rewriting it. Re-running discovery
recovered **37 pages and 5 buyers** that had never been reachable at all.

**A `tel:` href crashed a function required to be total.** Concatenating
`tel:+18779762687` onto a base URL produced `https://thoughtbot.comtel:+1877…`,
whose authority does not parse, and `canonical_url` raised — in a function whose
stated invariant is that it never does. It killed the person-page strategy for
every Thoughtbot buyer, recorded as a bare `(failed)`. The hostile-input corpus
had never contained the shape; it does now.

**Off-site pages were stored under the wrong organization.** `twitch.tv` pages
fetched while following a personal-site link were saved against Thoughtbot,
where buyer mining would have filed Twitch staff as Thoughtbot employees.
Stored documents are now filtered to the organization's own registrable domains.

**A blanket `except Exception` hid a typo.** `phonenumbers.PhoneNumberMatcher`
was called with a mis-named constant, raising `AttributeError`, which the
handler swallowed — so every page-text phone number was silently lost with no
error anywhere. The handler is narrow now.

**Autogenerate deleted three indexes and froze a timestamp.** A migration
adding four columns also dropped all three pg_trgm indexes, because they were
created in raw SQL and Alembic could not see them in the metadata. The same
migration rewrote `evidence.created_at`'s default into a **literal** timestamp,
so every row would have received the same fabricated one. Both repaired, both
now declared on the models, and `test_schema_drift.py` fails on any drift.
Alembic also does not compare CHECK constraints, which is how a second drift
survived a clean `alembic check`. (D-016, D-030)

**The worker reported "Up" while crash-looping.** watchfiles kept restarting a
process that died immediately on a missing dependency, so Docker showed a
healthy service while 10 jobs were killed as "unknown job type". It now touches
a liveness file the healthcheck reads, and an unknown job type is **retried**
rather than killed — the usual cause is a worker running older code than
whatever enqueued the job.

**Testimonial authors were stored as buyers.** Clem Delangue of Hugging Face was
filed under Plausible, Peer Richelsen of Cal.com under Metabase. Three
independent signals now detect third-party credits, and 45 false people were
dropped.

**Two backups in the same second overwrote each other,** leaving two catalogue
rows pointing at one file. Filenames now carry a collision-proof suffix.

---

## 13. Known data-quality gaps

Recorded rather than quietly tolerated.

| Gap | Detail |
|---|---|
| **Country is mostly unknown** | Only 2 of 23 organizations have a `country_code`, yet the ICP is geography-scoped. Geography is currently contributing almost nothing to scoring, and the ICP is weaker than it appears |
| **Headcount is inferred, not observed** | The ICP's own size criterion is a proxy. An unverified headcount already costs score, but a proxy that costs score is still a proxy |
| 2 organizations stuck `active` | Neither qualified nor rejected — they need re-scoring |
| Evidence archive never restored | §11. An untested backup is not a verified backup |

---

## 14. Roadmap

Ordered by measured impact. Reordered by §7's results.

| | Work | Why now |
|---|---|---|
| 1 | **A person-keyed contact source** | §7: the only supported predictor is the individual's own web presence. Every accepted prospect came from it |
| 2 | Close the 17 actionable gaps (§4) | 12 need one more observed address; 5 need more of the company's own site. Cheapest accepted prospects available |
| 3 | Observed headcount | Removes the last inferred ICP criterion |
| 4 | Country coverage (§13) | Only 2 of 43 organizations have one, and the ICP is geography-scoped |
| 5 | Evidence archive restore test | Closes the backup gate |
| 6 | **Independent review → fix → retest** | Mandatory before V1 |

**Reclassified, not discarded (D-035).** Every source is now graded in four
roles independently — organization, buyer, identity-expansion, contact — because
grading a source as one thing lost real value twice. ATS boards are a working
organization source that is useless for contacts. The statutory imprint is the
strongest **buyer** source we have (22 named Tier-1 officers from 10 pages, one
request each, legal provenance) and measured zero as a contact source. Both are
kept, each in the role it earned. Companies House and Contracts Finder are
queued as buyer/organization sources, not as contact sources.

## 15. Git

**31 commits, none pushed** to
`git@github.com:singharpitt/Prospect-Research-Agent.git`.

Held deliberately. The independent review has not run, and **git history is not
evidence that an implementation is complete**. Nothing will be pushed merely
because commits exist.

`.env` is not tracked and no secret is committed.

### Build

| | |
|---|---|
| Backend | 68 files · ~19,200 lines |
| Tests | 31 files · ~7,200 lines · **1103 passing, 0 failing** |
| Frontend | 15 files · ~4,000 lines |
| Database | 24 tables · locations and person_surfaces now populated |
| Decisions documented | 34 (D-001…D-034) |

---

## Reading this file

Sections 2–6 and 13 are measured from the live database and container state
each time a status refresh is requested. Sections 7–12, 14 and 15 are
judgements kept alongside them.

If a number here disagrees with the running system, **the system is right and
this file is stale** — ask for a status refresh.
