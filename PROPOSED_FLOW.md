# Prospect Research Agent — Proposed Flow & V1 Specification

> Status: living document. Last updated 2026-08-29.

## 1. What this system is

A platform that continuously produces **qualified human prospects**: a decision
maker at a qualified organization, with a usable contact path, and evidence
behind every part of that claim.

> **The organization is context, not the product.** A company is an input —
> necessary, because it is where a buyer exists — but a system that discovers
> companies and stops has produced nothing anyone can act on. The final
> acquisition unit is a person.

The knowledge base underneath holds organizations, buyers, contacts, evidence
and provenance; the thing it exists to emit is the prospect.

It is **not** a CRM, an outreach tool, a sequencer, or an employee directory.
Downstream systems consume its output via API/export; the platform runs
independently of them.

**Primary KPI:** cost per **accepted prospect** — not companies discovered,
domains resolved or pages crawled. A source producing 100k companies and 250
prospects is worse than one producing 20k companies and 7,000 prospects, and
only the prospect funnel can say so.

**Scale target:** 50,000 new qualified, domain-resolvable organizations per
month as the *input* to that funnel, with a clean path to 500k+.

**Budget:** ₹0 recurring. No paid API, dataset, proxy or SaaS may be a
mandatory dependency.

## 2. ICP scope (locked 2026-08-29)

Global, biased toward countries where public data is **actually scrapeable**:

| Region | Discovery | Identity | Buyers |
|---|---|---|---|
| Global | ATS boards, Certificate Transparency, Common Crawl | — | company site |
| 🇺🇸 US | SAM.gov | SEC EDGAR (CIK) | EDGAR officers |
| 🇬🇧 UK | Contracts Finder | Companies House (free key) | **CH officers API** |
| 🇫🇷 FR | — | INSEE SIRENE (open data) | BODACC dirigeants |
| 🇦🇺 AU | AusTender | ABR bulk extract | partial |
| 🇨🇭 CH | simap | Zefix | Zefix |
| 🇨🇦 CA | — | Corporations Canada | partial |

**Key architectural consequence.** Government registries carry legal identity
but almost never a website, and this platform requires domain-resolvable
organizations. Registries are therefore **identity and buyer-enrichment**
sources, not primary discovery. Primary discovery is **ATS/career boards**,
which yield organization + domain + a hiring signal in a single free request,
and are global rather than per-country.

## 3. V1 boundary

### In scope
Acquisition · discovery · ICP qualification · domain resolution · website
acquisition · evidence extraction · normalization · entity resolution · buyer
discovery · free enrichment · free email validation · freshness · priority
scheduling · provenance · storage · API/export · operator UI · observability ·
security · backup/restore · testing.

### Out of scope
CRM, email sending, campaigns, sequences, sales automation, general employee
directories, billing, multi-tenancy, Kubernetes, microservices, paid providers,
browser rendering of every page.

## 4. Architecture

**Modular monolith** (EDR-008): one Python codebase, two runtime roles (`api`,
`worker`) sharing one PostgreSQL database. No message broker, no cache server,
no second datastore. See DECISIONS.md D-001…D-006.

```
                    ┌──────────────────────────────┐
                    │   sources (config rows)      │
                    │  ats · registry · ct · crawl │
                    └──────────────┬───────────────┘
                                   │
   ┌───────────────────────────────▼────────────────────────────────┐
   │                      WORKER (job handlers)                     │
   │                                                                │
   │  discover ─► resolve_domain ─► fetch ─► extract ─► normalize   │
   │      │                                              │          │
   │      │                                              ▼          │
   │      │                                    entity resolution    │
   │      │                                              │          │
   │      ▼                                              ▼          │
   │  icp_score ◄──────────────────────────────  canonical org      │
   │      │                                              │          │
   │      ▼                                              ▼          │
   │  priority ──────────────────────────────►  buyer discovery     │
   │                                                     │          │
   │                                                     ▼          │
   │                                          enrich · email check  │
   └───────────────────────────────┬────────────────────────────────┘
                                   │  (all writes produce evidence)
   ┌───────────────────────────────▼────────────────────────────────┐
   │                        PostgreSQL 17                           │
   │  organizations · domains · people · emails · evidence          │
   │  raw_documents(index) · signals · sources · jobs · host_health  │
   └───────────────────────────────┬────────────────────────────────┘
                                   │
                  ┌────────────────▼────────────────┐
                  │   API (FastAPI)  ·  UI (React)  │
                  │   prospects · orgs · evidence   │
                  │   sources · health · export     │
                  └─────────────────────────────────┘

   raw bytes ──► /data/evidence/<sha256 shard>.gz   (re-extractable, hashed)
```

### Job types (the event flow, EDR-002 / EDR-009)

| Job type | Emits |
|---|---|
| `source.discover` | a candidate per record; resolves identity inline |
| `domain.verify` | `org.score_icp` |
| `org.score_icp` | `buyer.discover` when qualified |
| `buyer.discover` | `email.infer`, `prospect.evaluate` |
| `email.infer` | `prospect.evaluate` |
| `prospect.evaluate` | **the accepted prospect** — the pipeline's output |
| `org.refresh` | re-runs the chain on a freshness schedule |
| `maintenance.*` | reaping, refresh sweeps, backup |

Buyer discovery and contact acquisition are **core acquisition stages**, not
optional enrichment. A run that stops after the organization has not finished.

### Acceptance

`prospect.evaluate` judges each person against explicit criteria — organization
status, ICP, verified domain, person identity, employment evidence, buying
authority, a contact path, and contact confidence — and produces one of four
outcomes:

| Outcome | Meaning |
|---|---|
| `accepted` | shippable: right person, reachable, defensible |
| `missing_contact` | right person, no way to reach them — a closeable gap |
| `insufficient_evidence` | plausible but not defensible yet |
| `rejected` | wrong person, or wrong organization |

Four confidence axes are kept apart — organization, identity, role, contact —
because "unsure they work here" and "unsure this address reaches them" call for
completely different follow-up.

Every handler is idempotent and enqueues via a `dedup_key`, so a crash and
replay cannot duplicate crawls or evidence.

## 5. Data model principles

* The **organization is canonical**. Domains, names, identifiers, locations
  and people resolve *to* it (EDR-001, EDR-003).
* **Evidence is append-only** (EDR-004). A changed value writes a new row; the
  old one keeps its `observed_at`. Nothing is silently overwritten.
* **Source trust ≠ evidence confidence** (EDR-010). Trust is a slow property
  of a source; confidence is a property of one observation.
* **Merges are logged and reversible.** A merge loser becomes
  `status = merged` with `merged_into_id` set — never deleted.
* **Parent ≠ subsidiary.** Corporate hierarchy is an edge
  (`organization_relationships`), never a merge.

## 6. Crawl safety (spec §16)

The operator's residential IP is the only egress. Defaults are deliberately
timid: global concurrency 8, **per-host concurrency 1**, ≥1500 ms between
requests to the same host, robots.txt respected and cached, 5 MB response cap,
20 s timeout. `host_health` tracks consecutive failures and 403/429 responses
and puts a host into exponential cooldown rather than retrying harder. A host
that repeatedly blocks is banned outright.

HTTP first, always. Browser rendering is a later, evidence-gated escalation —
never the default path.

## 7. Storage & retention

Raw responses are written to `/data/evidence/<ab>/<cd>/<sha256>.gz`, indexed by
`raw_documents`. Identical bytes refetched later bump `fetch_count` instead of
storing a second copy. Retention moves hot → compressed → archived; deletion is
the final stage and never precedes a verified backup.

## 8. Scaling path (documented, not built)

1. **Today:** one worker container, ~4 concurrent handlers, one Postgres.
2. **10×:** raise `WORKER_CONCURRENCY`, add worker replicas — the queue already
   supports multiple consumers via `SKIP LOCKED`.
3. **100×:** partition `evidence` and `raw_documents` by month; move evidence
   blobs to object storage behind the existing storage interface.
4. **Beyond:** split `discover` and `fetch` into separate deployments. The
   module boundaries already match this split; no code restructure is implied.

None of this is implemented in V1 (spec §41).

## 9. Security model

The system parses hostile internet content by definition. Controls: non-root
container user, SSRF guard on every outbound URL (scheme allowlist, DNS
resolution checked against private/link-local/loopback ranges, redirect chain
re-validated per hop), response size and timeout caps, parameterised SQL only,
bearer-token auth on all mutating and export endpoints, explicit CORS origins,
secrets only via environment, `.env` git-ignored, no shell interpolation of
crawled data.

## 10. Assumptions

* Free sources may disappear; every source sits behind a replaceable adapter
  and the platform stays useful if any one dies.
* Dev machine ceiling is 24 GB RAM; container limits are set below it.
* No GPU is available now or on the target R730.
